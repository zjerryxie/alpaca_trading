"""Alpaca execution adapter: limit orders only, idempotent, journalled.

Safety properties enforced *inside* this adapter (not only in ``config``):

* Paper/live gate: refuses to trade unless the account is paper or live has been
  explicitly unlocked with the phrase.
* Limit orders only: no market-order path exists; callers get a marketable-limit
  helper instead.
* Per-order and per-position dollar caps, failing closed.
* Every order is journalled under ``client_order_id`` for idempotency, and the
  journal can be reconciled against Alpaca's order state (incl. partial fills).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from alpaca.common.exceptions import APIError
from alpaca.data.enums import DataFeed
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockLatestTradeRequest
from alpaca.trading.client import TradingClient
from alpaca.trading.enums import OrderSide, QueryOrderStatus, TimeInForce
from alpaca.trading.models import Order
from alpaca.trading.requests import GetOrdersRequest, LimitOrderRequest, ReplaceOrderRequest

from core.config import LIVE_PHRASE, settings
from paper_trading.execution.journal import JournalEntry, OrderJournal


def marketable_limit_price(price: float, side: OrderSide, offset_bps: float) -> float:
    """Return a limit price slightly through the last trade to stay fillable.

    BUY pays up to ``price * (1 + offset)``; SELL accepts down to
    ``price * (1 - offset)``. Rounded to two decimals (Alpaca's stock
    requirement above $1).
    """
    if price <= 0:
        raise ValueError("price must be positive.")
    if offset_bps < 0:
        raise ValueError("offset_bps must be non-negative.")
    frac = offset_bps / 10_000.0
    if side == OrderSide.BUY:
        return round(price * (1.0 + frac), 2)
    return round(price * (1.0 - frac), 2)


def _as_float(value: object, default: float = 0.0) -> float:
    if value is None:
        return default
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


@dataclass
class OrderResult:
    order_id: str
    client_order_id: str
    symbol: str
    side: str
    qty: float
    limit_price: float
    status: str
    estimated_notional: float
    filled_qty: float = 0.0
    filled_avg_price: float | None = None
    idempotent_replay: bool = False


class AlpacaBroker:
    """Paper-first Alpaca execution wrapper with limit-only, capped orders."""

    def __init__(self, journal: OrderJournal | None = None) -> None:
        settings.validate()
        self._assert_paper_gate()
        self.trading_client = TradingClient(
            api_key=settings.api_key,
            secret_key=settings.secret_key,
            paper=settings.paper,
        )
        self.data_client = StockHistoricalDataClient(
            api_key=settings.api_key,
            secret_key=settings.secret_key,
        )
        self.journal = journal or OrderJournal(settings.journal_path)

    def _assert_paper_gate(self) -> None:
        """Adapter-level safety gate, independent of ``config.validate``.

        Refuses to construct or submit anything unless the account is paper or
        live has been explicitly unlocked. This is the last line of defence so a
        mis-set config can never silently route real money.
        """
        if not settings.paper and settings.allow_live != LIVE_PHRASE:
            raise RuntimeError(
                "Adapter safety gate: refusing to trade. Keep ALPACA_PAPER=true for "
                f"paper, or set ALPACA_ALLOW_LIVE={LIVE_PHRASE} deliberately to enable live."
            )

    def get_account_summary(self) -> dict[str, str | float]:
        """Return key account balances and trading status."""
        try:
            acct = self.trading_client.get_account()
            return {
                "status": str(acct.status),
                "cash": float(acct.cash),
                "buying_power": float(acct.buying_power),
                "equity": float(acct.equity),
            }
        except APIError as exc:
            raise RuntimeError(f"Failed to fetch Alpaca account: {exc}") from exc

    def is_market_open(self) -> bool:
        """Check whether the US stock market is currently open."""
        try:
            clock = self.trading_client.get_clock()
            return bool(clock.is_open)
        except APIError as exc:
            raise RuntimeError(f"Failed to fetch market clock: {exc}") from exc

    def get_latest_price(self, symbol: str) -> float:
        """Fetch latest trade price from IEX feed to estimate order dollar value."""
        try:
            req = StockLatestTradeRequest(symbol_or_symbols=symbol, feed=DataFeed.IEX)
            trade = self.data_client.get_stock_latest_trade(req)[symbol]
            return float(trade.price)
        except APIError as exc:
            raise RuntimeError(f"Failed to fetch latest price for {symbol}: {exc}") from exc

    def marketable_limit_for(
        self, symbol: str, side: OrderSide, offset_bps: float | None = None
    ) -> float:
        """Fetch the latest price and build a marketable limit price."""
        price = self.get_latest_price(symbol)
        offset = settings.limit_offset_bps if offset_bps is None else offset_bps
        return marketable_limit_price(price, side, offset)

    def get_current_position_value(self, symbol: str) -> float:
        """Return the market value of an open position (0.0 if none)."""
        try:
            pos = self.trading_client.get_open_position(symbol)
            return abs(float(pos.market_value))
        except APIError as exc:
            # A 404 means "no position" -> zero. Any other failure must fail
            # closed so the position cap can never be bypassed.
            if getattr(exc, "status_code", None) == 404:
                return 0.0
            raise RuntimeError(f"Could not read position for {symbol}: {exc}") from exc

    def get_all_positions_map(self) -> dict[str, dict[str, float]]:
        """Return ``{symbol: {qty, market_value}}`` for all open positions."""
        try:
            positions = self.trading_client.get_all_positions()
        except APIError as exc:
            raise RuntimeError(f"Failed to list positions: {exc}") from exc
        out: dict[str, dict[str, float]] = {}
        for pos in positions:
            out[str(pos.symbol)] = {
                "qty": _as_float(pos.qty),
                "market_value": _as_float(pos.market_value),
            }
        return out

    def _new_client_order_id(self, symbol: str, side: OrderSide) -> str:
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        return f"{settings.client_order_id_prefix}-{symbol}-{side.value}-{ts}-{uuid.uuid4().hex[:8]}"

    def _lookup_by_client_order_id(self, client_order_id: str) -> Order | None:
        try:
            return self.trading_client.get_order_by_client_id(client_order_id)
        except APIError:
            return None

    def _to_result(self, order: Order, idempotent_replay: bool = False) -> OrderResult:
        qty = _as_float(order.qty)
        limit_price = _as_float(order.limit_price)
        side = order.side.value if isinstance(order.side, OrderSide) else str(order.side)
        status = order.status.value if hasattr(order.status, "value") else str(order.status)
        filled_avg = _as_float(order.filled_avg_price) if order.filled_avg_price is not None else None
        return OrderResult(
            order_id=str(order.id),
            client_order_id=str(order.client_order_id),
            symbol=str(order.symbol),
            side=side,
            qty=qty,
            limit_price=limit_price,
            status=status,
            estimated_notional=round(limit_price * qty, 2),
            filled_qty=_as_float(order.filled_qty),
            filled_avg_price=filled_avg,
            idempotent_replay=idempotent_replay,
        )

    def submit_limit_order(
        self,
        symbol: str,
        qty: float,
        side: OrderSide,
        limit_price: float | None = None,
        client_order_id: str | None = None,
        time_in_force: TimeInForce = TimeInForce.DAY,
    ) -> OrderResult:
        """Validate risk caps and submit a limit order (marketable by default)."""
        self._assert_paper_gate()

        clean_symbol = symbol.strip().upper()
        if qty <= 0:
            raise ValueError("Order quantity must be greater than zero.")

        if limit_price is None:
            limit_price = self.marketable_limit_for(clean_symbol, side)
        limit_price = round(float(limit_price), 2)
        if limit_price <= 0:
            raise ValueError("Limit price must be positive.")

        estimated_notional = limit_price * qty

        # Guardrail 1: single-order dollar cap
        if estimated_notional > settings.max_order_dollar_value:
            raise ValueError(
                f"Risk Block: ${estimated_notional:,.2f} exceeds MAX_ORDER_DOLLAR_VALUE "
                f"(${settings.max_order_dollar_value:,.2f})."
            )

        # Guardrail 2: total position dollar cap on buys
        if side == OrderSide.BUY:
            existing_val = self.get_current_position_value(clean_symbol)
            if existing_val + estimated_notional > settings.max_position_dollar_value:
                raise ValueError(
                    f"Risk Block: Projected position ${existing_val + estimated_notional:,.2f} "
                    f"exceeds MAX_POSITION_DOLLAR_VALUE (${settings.max_position_dollar_value:,.2f})."
                )

        cid = client_order_id or self._new_client_order_id(clean_symbol, side)

        # Idempotency: replay an existing order when the caller reuses an id.
        if client_order_id is not None:
            existing = self._lookup_by_client_order_id(cid)
            if existing is not None:
                return self._to_result(existing, idempotent_replay=True)

        self.journal.record(
            JournalEntry(
                client_order_id=cid,
                symbol=clean_symbol,
                side=side.value,
                qty=float(qty),
                limit_price=limit_price,
                time_in_force=str(getattr(time_in_force, "value", time_in_force)),
                note="pending_submit",
            )
        )

        order_req = LimitOrderRequest(
            symbol=clean_symbol,
            qty=qty,
            side=side,
            time_in_force=time_in_force,
            limit_price=limit_price,
            client_order_id=cid,
        )
        try:
            order = self.trading_client.submit_order(order_data=order_req)
        except APIError as exc:
            self.journal.append_update(cid, status="submit_failed", note=str(exc))
            raise RuntimeError(f"Order submission failed for {clean_symbol}: {exc}") from exc

        self.journal.append_update(
            cid,
            order_id=str(order.id),
            status=order.status.value if hasattr(order.status, "value") else str(order.status),
            filled_qty=_as_float(order.filled_qty),
            filled_avg_price=_as_float(order.filled_avg_price) if order.filled_avg_price else None,
            note="submitted",
        )
        return self._to_result(order)

    def cancel_order(self, client_order_id: str) -> None:
        """Cancel an open order by its client id."""
        self._assert_paper_gate()
        order = self._lookup_by_client_order_id(client_order_id)
        if order is None:
            raise RuntimeError(f"No order found for client_order_id {client_order_id}.")
        try:
            self.trading_client.cancel_order_by_id(order.id)
        except APIError as exc:
            raise RuntimeError(f"Failed to cancel {client_order_id}: {exc}") from exc
        self.journal.append_update(client_order_id, status="canceled", note="cancel requested")

    def replace_order(
        self,
        client_order_id: str,
        qty: float | None = None,
        limit_price: float | None = None,
        time_in_force: TimeInForce | None = None,
    ) -> OrderResult:
        """Replace an open order with new qty / limit price / time-in-force."""
        self._assert_paper_gate()
        order = self._lookup_by_client_order_id(client_order_id)
        if order is None:
            raise RuntimeError(f"No order found for client_order_id {client_order_id}.")

        fields: dict[str, object] = {}
        if qty is not None:
            if qty <= 0:
                raise ValueError("Replacement qty must be greater than zero.")
            fields["qty"] = qty
        if limit_price is not None:
            fields["limit_price"] = round(float(limit_price), 2)
        if time_in_force is not None:
            fields["time_in_force"] = time_in_force
        if not fields:
            raise ValueError("replace_order needs at least one field to change.")

        check_qty = qty if qty is not None else _as_float(order.qty)
        check_price = limit_price if limit_price is not None else _as_float(order.limit_price)
        if "qty" in fields or "limit_price" in fields:
            if check_price > 0 and check_qty > 0 and check_price * check_qty > settings.max_order_dollar_value:
                raise ValueError(
                    f"Risk Block: replacement ${check_price * check_qty:,.2f} exceeds "
                    f"MAX_ORDER_DOLLAR_VALUE (${settings.max_order_dollar_value:,.2f})."
                )

        try:
            new_order = self.trading_client.replace_order_by_id(
                order.id, order_data=ReplaceOrderRequest(**fields)  # type: ignore[arg-type]
            )
        except APIError as exc:
            raise RuntimeError(f"Failed to replace {client_order_id}: {exc}") from exc

        self.journal.append_update(
            client_order_id,
            order_id=str(new_order.id),
            status=new_order.status.value if hasattr(new_order.status, "value") else str(new_order.status),
            qty=_as_float(new_order.qty),
            limit_price=_as_float(new_order.limit_price),
            note="replaced",
        )
        return self._to_result(new_order)

    def get_order_status(self, client_order_id: str) -> OrderResult | None:
        """Refresh and return the current state of a journalled order."""
        order = self._lookup_by_client_order_id(client_order_id)
        if order is None:
            return None
        self.journal.append_update(
            client_order_id,
            order_id=str(order.id),
            status=order.status.value if hasattr(order.status, "value") else str(order.status),
            filled_qty=_as_float(order.filled_qty),
            filled_avg_price=_as_float(order.filled_avg_price) if order.filled_avg_price else None,
        )
        return self._to_result(order)

    def reconcile(self) -> dict[str, list[dict]]:
        """Reconcile journalled orders against Alpaca's current order state.

        Returns ``{"updated": [...], "partial_fills": [...]}`` where a partial
        fill is any order with ``0 < filled_qty < qty``.
        """
        self._assert_paper_gate()
        try:
            orders = self.trading_client.get_orders(
                filter=GetOrdersRequest(
                    status=QueryOrderStatus.ALL, limit=500, direction="desc"
                )
            )
        except APIError as exc:
            raise RuntimeError(f"Failed to list orders for reconciliation: {exc}") from exc

        by_client: dict[str, Order] = {}
        by_id: dict[str, Order] = {}
        for order in orders:
            by_client[str(order.client_order_id)] = order
            by_id[str(order.id)] = order

        updated: list[dict] = []
        partial_fills: list[dict] = []
        for row in self.journal.latest_rows():
            cid = row["client_order_id"]
            order = by_client.get(cid)
            if order is None and row.get("order_id"):
                order = by_id.get(str(row["order_id"]))
            if order is None:
                continue
            filled_qty = _as_float(order.filled_qty)
            merged = self.journal.append_update(
                cid,
                order_id=str(order.id),
                status=order.status.value if hasattr(order.status, "value") else str(order.status),
                filled_qty=filled_qty,
                filled_avg_price=_as_float(order.filled_avg_price) if order.filled_avg_price else None,
                note="reconciled",
            )
            if merged is not None:
                updated.append(merged)
                if 0.0 < filled_qty < _as_float(order.qty):
                    partial_fills.append(merged)

        return {"updated": updated, "partial_fills": partial_fills}

    def cancel_all_open_orders(self) -> None:
        """Cancel all pending/queued orders."""
        self._assert_paper_gate()
        try:
            self.trading_client.cancel_orders()
            print("All open/queued paper orders canceled.")
        except APIError as exc:
            raise RuntimeError(f"Failed to cancel open orders: {exc}") from exc


if __name__ == "__main__":
    broker = AlpacaBroker()

    print("1. Checking Account & Market Status...")
    print("   Account:", broker.get_account_summary())
    print("   Market Open Now?:", broker.is_market_open())

    print("\n2. Submitting Demo Paper Limit Buy Order (1 share of AAPL)...")
    result = broker.submit_limit_order(symbol="AAPL", qty=1, side=OrderSide.BUY)
    print(f"   Submitted -> {result}")

    # The order stays queued when the market is closed; uncomment to cancel it.
    # broker.cancel_all_open_orders()
