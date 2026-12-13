from dataclasses import dataclass
from alpaca.common.exceptions import APIError
from alpaca.data.enums import DataFeed
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockLatestTradeRequest
from alpaca.trading.client import TradingClient
from alpaca.trading.enums import OrderSide, TimeInForce
from alpaca.trading.requests import MarketOrderRequest

from config import settings


@dataclass
class OrderResult:
    order_id: str
    symbol: str
    side: str
    qty: float
    status: str
    estimated_notional: float


class AlpacaBroker:
    """Safe paper-trading execution wrapper with built-in dollar risk caps."""

    def __init__(self) -> None:
        settings.validate()
        self.trading_client = TradingClient(
            api_key=settings.api_key,
            secret_key=settings.secret_key,
            paper=settings.paper,
        )
        self.data_client = StockHistoricalDataClient(
            api_key=settings.api_key,
            secret_key=settings.secret_key,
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

    def get_current_position_value(self, symbol: str) -> float:
        """Return current market value of an open position (0.0 if none)."""
        try:
            pos = self.trading_client.get_open_position(symbol)
            return abs(float(pos.market_value))
        except APIError as exc:
            # Fail closed: a failed position lookup must never bypass the cap.
            raise RuntimeError(f"Could not read position for {symbol}: {exc}") from exc

    def submit_market_order(self, symbol: str, qty: float, side: OrderSide) -> OrderResult:
        """Validate risk caps and submit a paper market order."""
        clean_symbol = symbol.strip().upper()
        if qty <= 0:
            raise ValueError("Order quantity must be greater than zero.")

        latest_price = self.get_latest_price(clean_symbol)
        estimated_notional = latest_price * qty

        # Guardrail 1: Single-order dollar cap
        if estimated_notional > settings.max_order_dollar_value:
            raise ValueError(
                f"Risk Block: ${estimated_notional:,.2f} exceeds MAX_ORDER_DOLLAR_VALUE "
                f"(${settings.max_order_dollar_value:,.2f})."
            )

        # Guardrail 2: Total position dollar cap on buys
        if side == OrderSide.BUY:
            existing_val = self.get_current_position_value(clean_symbol)
            if existing_val + estimated_notional > settings.max_position_dollar_value:
                raise ValueError(
                    f"Risk Block: Projected position ${existing_val + estimated_notional:,.2f} "
                    f"exceeds MAX_POSITION_DOLLAR_VALUE (${settings.max_position_dollar_value:,.2f})."
                )

        order_req = MarketOrderRequest(
            symbol=clean_symbol,
            qty=qty,
            side=side,
            time_in_force=TimeInForce.DAY,
        )

        try:
            order = self.trading_client.submit_order(order_data=order_req)
            return OrderResult(
                order_id=str(order.id),
                symbol=clean_symbol,
                side=side.value,
                qty=qty,
                status=str(order.status),
                estimated_notional=round(estimated_notional, 2),
            )
        except APIError as exc:
            raise RuntimeError(f"Order submission failed for {clean_symbol}: {exc}") from exc

    def cancel_all_open_orders(self) -> None:
        """Cancel all pending/queued orders."""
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

    print("\n2. Submitting Demo Paper Buy Order (1 share of AAPL)...")
    result = broker.submit_market_order(symbol="AAPL", qty=1, side=OrderSide.BUY)
    print(f"   Submitted -> {result}")

    # Since markets are closed on weekends, the order stays queued until Monday 9:30 AM ET.
    # Uncomment the line below if you want the demo to immediately cancel the queued test order:
    # broker.cancel_all_open_orders()
