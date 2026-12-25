"""Limit-only bracket & exit execution adapter for the MTF RSI Pullback profile.

Safety rules enforced here (via ``AlpacaBroker`` and ``config.settings``):
- Paper-first gate: refuses live unless explicitly unlocked.
- Limit orders only: entries use ``LimitOrderRequest`` with ``OrderClass.BRACKET``;
  RSI exits cancel resting legs and submit marketable ``LimitOrderRequest`` sells.
- Per-order and per-position dollar caps fail closed.
- Portfolio exposure cap enforces ``max_concurrent_positions``.
- Regular-hours bracket guard defers bracket orders when market is closed.
- Deterministic ``client_order_id`` + isolated append-only ``OrderJournal``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd
from alpaca.common.exceptions import APIError
from alpaca.data.enums import DataFeed
from alpaca.data.requests import StockLatestTradeRequest
from alpaca.trading.enums import OrderClass, OrderSide, QueryOrderStatus, TimeInForce
from alpaca.trading.requests import GetOrdersRequest, LimitOrderRequest, StopLossRequest, TakeProfitRequest

from paper_trading.execution.broker import AlpacaBroker, OrderResult, marketable_limit_price
from paper_trading.execution.journal import JournalEntry, OrderJournal
from research.strategies.mtf_rsi_pullback.config import MTFRSIPullbackConfig
from research.strategies.mtf_rsi_pullback.strategy import TradeSignal


def build_client_order_id(prefix: str, symbol: str, side: str, bar_ts: pd.Timestamp) -> str:
    """Build a deterministic <= 48-char client_order_id for idempotent 4H bar execution."""
    ts = pd.Timestamp(bar_ts)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    else:
        ts = ts.tz_convert("UTC")
    ts_tag = ts.strftime("%y%m%d%H%M")
    side_tag = "b" if side.lower() == "buy" else "s"
    clean_prefix = (prefix or "alpaca")[:8]
    clean_sym = symbol.strip().upper().replace(".", "")[:8]
    return f"{clean_prefix}-mtf-{clean_sym}-{side_tag}-{ts_tag}"[:48]


@dataclass
class ExecutionDecision:
    symbol: str
    action: str  # "submitted_bracket", "submitted_exit", "idempotent_replay", "skipped", "deferred"
    reason: str
    order_result: OrderResult | None = None


class MTFBracketExecutor:
    """Executes ``TradeSignal`` intents safely through ``AlpacaBroker``."""

    def __init__(
        self,
        cfg: MTFRSIPullbackConfig | None = None,
        broker: AlpacaBroker | None = None,
        settings_obj: Any = None,
    ) -> None:
        self.cfg = cfg or MTFRSIPullbackConfig()
        self.cfg.validate()
        if settings_obj is None:
            from core.config import settings as default_settings

            settings_obj = default_settings
        self.settings = settings_obj
        self.broker = broker or AlpacaBroker(journal=OrderJournal(self.cfg.journal_path))

    def _latest_price(self, symbol: str) -> float:
        feed = DataFeed.SIP if self.cfg.feed.lower() == "sip" else DataFeed.IEX
        try:
            req = StockLatestTradeRequest(symbol_or_symbols=symbol, feed=feed)
            trade = self.broker.data_client.get_stock_latest_trade(req)[symbol]
            return float(trade.price)
        except Exception:
            return self.broker.get_latest_price(symbol)

    def _open_buy_symbols(self) -> set[str]:
        try:
            open_orders = self.broker.trading_client.get_orders(
                filter=GetOrdersRequest(status=QueryOrderStatus.OPEN, limit=200)
            )
        except APIError as exc:
            raise RuntimeError(f"Failed to list open orders: {exc}") from exc
        syms: set[str] = set()
        for o in open_orders:
            side_val = o.side.value if hasattr(o.side, "value") else str(o.side)
            if side_val.lower() == "buy":
                syms.add(str(o.symbol).upper())
        return syms

    def _cancel_open_orders_for_symbol(self, symbol: str) -> int:
        try:
            open_orders = self.broker.trading_client.get_orders(
                filter=GetOrdersRequest(status=QueryOrderStatus.OPEN, symbols=[symbol], limit=50)
            )
        except APIError as exc:
            raise RuntimeError(f"Failed to list open orders for {symbol}: {exc}") from exc
        canceled = 0
        for o in open_orders:
            try:
                self.broker.trading_client.cancel_order_by_id(o.id)
                canceled += 1
            except APIError as exc:
                raise RuntimeError(f"Failed to cancel open leg {o.id} for {symbol}: {exc}") from exc
        return canceled

    def submit_limit_bracket_buy(
        self,
        signal: TradeSignal,
        order_dollars: float,
        time_in_force: TimeInForce = TimeInForce.GTC,
    ) -> ExecutionDecision:
        """Validate safety gates, caps, and submit a limit bracket BUY order."""
        self.broker._assert_paper_gate()
        sym = signal.symbol.strip().upper()
        if order_dollars <= 0:
            raise ValueError("order_dollars must be positive.")

        positions = self.broker.get_all_positions_map()
        if sym in positions and positions[sym].get("qty", 0.0) > 0:
            return ExecutionDecision(sym, "skipped", "Already holding open position.")

        open_buys = self._open_buy_symbols()
        if sym in open_buys:
            return ExecutionDecision(sym, "skipped", "Open BUY order already exists.")

        active_slots = len(positions) + len(open_buys - set(positions))
        if active_slots >= self.cfg.max_concurrent_positions:
            return ExecutionDecision(
                sym,
                "skipped",
                f"Portfolio cap reached ({active_slots}/{self.cfg.max_concurrent_positions} concurrent positions).",
            )

        if self.cfg.regular_hours_only_brackets and not self.broker.is_market_open():
            return ExecutionDecision(
                sym,
                "deferred",
                "Market closed: bracket orders require regular hours (9:30 AM - 4:00 PM ET).",
            )

        ref_price = self._latest_price(sym)
        limit_price = marketable_limit_price(ref_price, OrderSide.BUY, self.settings.limit_offset_bps)
        qty = int(order_dollars // limit_price)
        if qty < 1:
            return ExecutionDecision(
                sym,
                "skipped",
                f"order_dollars (${order_dollars:,.2f}) < 1 share at ${limit_price:,.2f}.",
            )

        estimated_notional = limit_price * qty
        if estimated_notional > self.settings.max_order_dollar_value:
            raise ValueError(
                f"Risk Block: ${estimated_notional:,.2f} exceeds MAX_ORDER_DOLLAR_VALUE "
                f"(${self.settings.max_order_dollar_value:,.2f})."
            )

        existing_val = self.broker.get_current_position_value(sym)
        if existing_val + estimated_notional > self.settings.max_position_dollar_value:
            raise ValueError(
                f"Risk Block: Projected position ${existing_val + estimated_notional:,.2f} "
                f"exceeds MAX_POSITION_DOLLAR_VALUE (${self.settings.max_position_dollar_value:,.2f})."
            )

        # Anchor stop-loss and take-profit to the entry limit price so bracket bounds stay valid.
        if signal.atr_14 > 0 and not pd.isna(signal.atr_14):
            stop_price = round(limit_price - self.cfg.atr_stop_multiplier * signal.atr_14, 2)
        elif signal.stop_loss_price is not None:
            stop_price = round(float(signal.stop_loss_price), 2)
        else:
            stop_price = round(limit_price * 0.97, 2)

        if stop_price <= 0 or stop_price >= round(limit_price - 0.01, 2):
            raise ValueError(f"Invalid bracket stop_price={stop_price} vs limit_price={limit_price}.")

        if self.cfg.take_profit_pct is not None:
            tp_price = round(limit_price * (1.0 + self.cfg.take_profit_pct), 2)
        elif self.cfg.atr_take_profit_multiplier is not None and signal.atr_14 > 0 and not pd.isna(signal.atr_14):
            tp_price = round(limit_price + self.cfg.atr_take_profit_multiplier * signal.atr_14, 2)
        elif signal.take_profit_price is not None:
            tp_price = round(float(signal.take_profit_price), 2)
        else:
            tp_price = round(limit_price * 1.06, 2)

        if tp_price <= round(limit_price + 0.01, 2):
            raise ValueError(f"Invalid bracket take_profit={tp_price} vs limit_price={limit_price}.")

        cid = build_client_order_id(
            self.settings.client_order_id_prefix, sym, "buy", signal.timestamp
        )
        existing = self.broker._lookup_by_client_order_id(cid)
        if existing is not None:
            return ExecutionDecision(
                sym,
                "idempotent_replay",
                f"Replayed existing bracket order {cid}.",
                order_result=self.broker._to_result(existing, idempotent_replay=True),
            )

        self.broker.journal.record(
            JournalEntry(
                client_order_id=cid,
                symbol=sym,
                side="buy",
                qty=float(qty),
                limit_price=limit_price,
                time_in_force=str(getattr(time_in_force, "value", time_in_force)),
                note=f"pending_bracket sl={stop_price} tp={tp_price}",
            )
        )

        order_req = LimitOrderRequest(
            symbol=sym,
            qty=qty,
            side=OrderSide.BUY,
            time_in_force=time_in_force,
            order_class=OrderClass.BRACKET,
            limit_price=limit_price,
            client_order_id=cid,
            take_profit=TakeProfitRequest(limit_price=tp_price),
            stop_loss=StopLossRequest(stop_price=stop_price),
        )
        try:
            order = self.broker.trading_client.submit_order(order_data=order_req)
        except APIError as exc:
            self.broker.journal.append_update(cid, status="submit_failed", note=str(exc))
            raise RuntimeError(f"Bracket order submission failed for {sym}: {exc}") from exc

        status = order.status.value if hasattr(order.status, "value") else str(order.status)
        self.broker.journal.append_update(
            cid,
            order_id=str(order.id),
            status=status,
            note=f"submitted_bracket sl={stop_price} tp={tp_price}",
        )
        return ExecutionDecision(
            sym,
            "submitted_bracket",
            f"Submitted limit bracket BUY {qty} {sym} @ ${limit_price:.2f} (SL=${stop_price:.2f}, TP=${tp_price:.2f}).",
            order_result=self.broker._to_result(order),
        )

    def submit_rsi_exit(self, signal: TradeSignal) -> ExecutionDecision:
        """Close an open position on 4H RSI overbought signal via marketable limit SELL."""
        self.broker._assert_paper_gate()
        sym = signal.symbol.strip().upper()
        positions = self.broker.get_all_positions_map()
        pos = positions.get(sym)
        if not pos or pos.get("qty", 0.0) <= 0:
            return ExecutionDecision(sym, "skipped", "No open position to close on RSI exit.")

        qty = float(pos["qty"])
        self._cancel_open_orders_for_symbol(sym)
        cid = build_client_order_id(
            self.settings.client_order_id_prefix, sym, "sell", signal.timestamp
        )
        res = self.broker.submit_limit_order(
            symbol=sym,
            qty=qty,
            side=OrderSide.SELL,
            client_order_id=cid,
            time_in_force=TimeInForce.DAY,
        )
        action = "idempotent_replay" if res.idempotent_replay else "submitted_exit"
        return ExecutionDecision(
            sym,
            action,
            f"RSI exit SELL {qty} {sym} @ limit ${res.limit_price:.2f}.",
            order_result=res,
        )

    def execute_signals(
        self,
        signals: list[TradeSignal],
        order_dollars: float = 1000.0,
    ) -> list[ExecutionDecision]:
        """Process RSI exits first (freeing slots), then bracket BUY entries."""
        decisions: list[ExecutionDecision] = []
        exits = [s for s in signals if s.signal == -1]
        entries = [s for s in signals if s.signal == 1]

        for sig in exits:
            decisions.append(self.submit_rsi_exit(sig))
        for sig in entries:
            decisions.append(self.submit_limit_bracket_buy(sig, order_dollars=order_dollars))

        self.broker.reconcile()
        return decisions
