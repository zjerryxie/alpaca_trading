"""Portfolio strategies and a broker-agnostic rebalancer.

Strategies emit ``TargetWeights`` (symbol -> weight in [0, 1], summing to <= 1).
The rebalancer turns those weights into whole-share ``OrderIntent`` deltas given
the current positions, NAV, and prices. Any residual weight can be parked in a
cash-equivalent (BIL) when ``use_bil`` is enabled.

Nothing here talks to a broker: the same target weights drive the Alpaca adapter
here and can be ported unchanged to myInvestment/IBKR.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from strategies.base_strategy import PortfolioStrategy, TargetWeights, validate_weights


def _trailing_return(df: pd.DataFrame, lookback: int) -> float | None:
    if len(df) < lookback + 1:
        return None
    close = df["close"].astype(float)
    first = float(close.iloc[-lookback - 1])
    last = float(close.iloc[-1])
    if first <= 0:
        return None
    return last / first - 1.0


class EqualWeightStrategy(PortfolioStrategy):
    """Hold every available symbol at an equal weight, minus a cash buffer."""

    def __init__(self, cash_buffer_weight: float = 0.05) -> None:
        if not 0.0 <= cash_buffer_weight < 1.0:
            raise ValueError("cash_buffer_weight must be in [0, 1).")
        super().__init__(name="EqualWeight")
        self.cash_buffer_weight = cash_buffer_weight

    def target_weights(self, data: dict[str, pd.DataFrame]) -> TargetWeights:
        universe = [sym for sym, df in data.items() if df is not None and len(df) > 0]
        if not universe:
            return {}
        weight = (1.0 - self.cash_buffer_weight) / len(universe)
        return {sym: weight for sym in universe}


class MomentumPortfolioStrategy(PortfolioStrategy):
    """Rank the universe by trailing return; hold the top ``top_n`` winners."""

    def __init__(
        self,
        lookback: int = 126,
        top_n: int = 3,
        min_return: float = 0.0,
        cash_buffer_weight: float = 0.05,
    ) -> None:
        if lookback <= 0:
            raise ValueError("lookback must be positive.")
        if top_n <= 0:
            raise ValueError("top_n must be positive.")
        if not 0.0 <= cash_buffer_weight < 1.0:
            raise ValueError("cash_buffer_weight must be in [0, 1).")
        super().__init__(name=f"Momentum_{lookback}_{top_n}")
        self.lookback = lookback
        self.top_n = top_n
        self.min_return = min_return
        self.cash_buffer_weight = cash_buffer_weight

    def target_weights(self, data: dict[str, pd.DataFrame]) -> TargetWeights:
        returns: dict[str, float] = {}
        for sym, df in data.items():
            if df is None:
                continue
            ret = _trailing_return(df, self.lookback)
            if ret is not None:
                returns[sym] = ret
        ranked = sorted(returns.items(), key=lambda kv: kv[1], reverse=True)
        selected = [(sym, ret) for sym, ret in ranked if ret >= self.min_return][: self.top_n]
        if not selected:
            return {}
        weight = (1.0 - self.cash_buffer_weight) / len(selected)
        return {sym: weight for sym, _ in selected}


@dataclass
class OrderIntent:
    """A desired whole-share trade to move from current to target exposure."""

    symbol: str
    side: str  # "buy" or "sell"
    qty: int
    target_dollars: float
    current_dollars: float
    limit_price: float | None = None

    @property
    def notional(self) -> float:
        price = self.limit_price if self.limit_price is not None else 0.0
        return round(price * self.qty, 2)


class PortfolioRebalancer:
    """Convert target weights into whole-share delta orders.

    Per-symbol targets are capped at ``max_position_dollars`` (if supplied) and a
    single order is split into ``max_order_dollars`` chunks so the broker's
    per-order cap is respected at the planning layer too.
    """

    def __init__(
        self,
        cash_buffer_weight: float = 0.05,
        use_bil: bool = False,
        bil_symbol: str = "BIL",
        min_trade_dollars: float = 1.0,
    ) -> None:
        if not 0.0 <= cash_buffer_weight < 1.0:
            raise ValueError("cash_buffer_weight must be in [0, 1).")
        if min_trade_dollars < 0:
            raise ValueError("min_trade_dollars must be non-negative.")
        self.cash_buffer_weight = cash_buffer_weight
        self.use_bil = use_bil
        self.bil_symbol = bil_symbol
        self.min_trade_dollars = min_trade_dollars

    def effective_targets(self, target_weights: TargetWeights) -> TargetWeights:
        """Validate weights and (optionally) sweep the residual into BIL."""
        validate_weights(target_weights)
        targets = {sym: float(w) for sym, w in target_weights.items() if w > 0.0}
        invested = sum(targets.values())
        remainder = max(0.0, 1.0 - invested)
        if self.use_bil and remainder > 1e-9:
            targets[self.bil_symbol] = targets.get(self.bil_symbol, 0.0) + remainder
        return targets

    def compute_orders(
        self,
        target_weights: TargetWeights,
        nav: float,
        current_positions: dict[str, dict[str, float]],
        prices: dict[str, float],
        max_position_dollars: float | None = None,
        max_order_dollars: float | None = None,
    ) -> list[OrderIntent]:
        """Return the list of whole-share orders needed to reach the targets."""
        if nav <= 0:
            raise ValueError("nav must be positive.")

        targets = self.effective_targets(target_weights)
        symbols = set(targets) | set(current_positions)
        intents: list[OrderIntent] = []

        for symbol in sorted(symbols):
            current = current_positions.get(symbol, {})
            current_qty = float(current.get("qty", 0.0))
            current_dollars = float(current.get("market_value", 0.0))
            target_weight = targets.get(symbol, 0.0)
            target_dollars = nav * target_weight
            if max_position_dollars is not None:
                target_dollars = min(target_dollars, max_position_dollars)

            # Full exit: held but no longer a target.
            if target_weight == 0.0 and current_qty > 0:
                intents.extend(
                    self._split(symbol, "sell", int(round(current_qty)), 0.0, current_dollars, prices, max_order_dollars)
                )
                continue

            price = prices.get(symbol)
            if target_dollars <= 0 or not price or price <= 0:
                continue

            target_qty = target_dollars / price
            share_delta = target_qty - current_qty
            if abs(share_delta) * price < self.min_trade_dollars:
                continue
            qty = int(abs(share_delta))
            if qty < 1:
                continue
            side = "buy" if share_delta > 0 else "sell"
            intents.extend(
                self._split(symbol, side, qty, target_dollars, current_dollars, prices, max_order_dollars)
            )

        return intents

    @staticmethod
    def _split(
        symbol: str,
        side: str,
        qty: int,
        target_dollars: float,
        current_dollars: float,
        prices: dict[str, float],
        max_order_dollars: float | None,
    ) -> list[OrderIntent]:
        price = prices.get(symbol)
        if not max_order_dollars or not price or price <= 0:
            return [OrderIntent(symbol, side, qty, target_dollars, current_dollars)]
        max_shares = max(1, int(max_order_dollars // price))
        lots: list[OrderIntent] = []
        remaining = qty
        while remaining > 0:
            chunk = min(max_shares, remaining)
            lots.append(OrderIntent(symbol, side, chunk, target_dollars, current_dollars))
            remaining -= chunk
        return lots

