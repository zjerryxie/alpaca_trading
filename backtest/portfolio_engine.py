"""Multi-symbol portfolio backtest with scheduled rebalancing.

Fills happen at the next bar's open with slippage, so a weight decision made at
bar T's close is never executed at bar T. Positions are whole-share-ish floats
(the engine tracks fractional shares internally for smooth equity accounting).

Residual weight (``1 - sum(weights)``) is held as cash; parking it in BIL is an
execution-layer decision handled by ``PortfolioRebalancer``, not here.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from strategies.base_strategy import PortfolioStrategy


@dataclass
class PortfolioBacktestReport:
    strategy: str
    initial_capital: float
    final_equity: float
    total_return_pct: float
    sharpe_ratio: float
    max_drawdown_pct: float
    n_rebalances: int
    benchmark_symbol: str | None = None
    benchmark_return_pct: float | None = None
    excess_return_pct: float | None = None


class PortfolioBacktestEngine:
    """Simulate weight-target portfolio rebalancing with next-bar-open fills."""

    def __init__(
        self,
        initial_capital: float = 10_000.0,
        slippage_bps: float = 5.0,
        rebalance_every: int = 5,
        min_trade_dollars: float = 1.0,
    ) -> None:
        if rebalance_every <= 0:
            raise ValueError("rebalance_every must be positive.")
        self.initial_capital = initial_capital
        self.slippage_rate = slippage_bps / 10_000.0
        self.rebalance_every = rebalance_every
        self.min_trade_dollars = min_trade_dollars

    def run(
        self,
        data: dict[str, pd.DataFrame],
        strategy: PortfolioStrategy,
        benchmark_df: pd.DataFrame | None = None,
        benchmark_symbol: str | None = None,
    ) -> PortfolioBacktestReport:
        if not data:
            raise ValueError("data must contain at least one symbol.")
        symbols = list(data)
        close = (
            pd.DataFrame({s: data[s]["close"].astype(float) for s in symbols})
            .sort_index()
            .ffill()
            .bfill()
        )
        open_ = (
            pd.DataFrame({s: data[s]["open"].astype(float) for s in symbols})
            .sort_index()
            .ffill()
            .bfill()
        )
        index = close.index
        if len(index) < 2:
            raise ValueError("Need at least 2 bars to backtest.")

        cash = float(self.initial_capital)
        shares = {s: 0.0 for s in symbols}
        pending: dict[str, float] | None = None
        n_rebalances = 0
        equity_curve: list[float] = []

        for i, ts in enumerate(index):
            if pending is not None:
                cash = self._execute(pending, ts, open_, shares, cash, symbols)
                pending = None

            is_last = i == len(index) - 1
            if not is_last and i % self.rebalance_every == 0:
                hist = {s: data[s].loc[:ts] for s in symbols}
                pending = {k: float(v) for k, v in strategy.target_weights(hist).items()}
                n_rebalances += 1

            equity_curve.append(
                cash + sum(shares[s] * float(close.at[ts, s]) for s in symbols)
            )

        equity_series = pd.Series(equity_curve, index=index)
        return self._summarize(
            strategy.name, equity_series, n_rebalances, benchmark_df, benchmark_symbol, index
        )

    def _execute(
        self,
        weights: dict[str, float],
        ts,
        open_: pd.DataFrame,
        shares: dict[str, float],
        cash: float,
        symbols: list[str],
    ) -> float:
        """Trade toward ``weights`` at this bar's open; sells first, then buys."""
        nav_open = cash + sum(shares[s] * float(open_.at[ts, s]) for s in symbols)
        deltas: dict[str, float] = {}
        for s in symbols:
            price = float(open_.at[ts, s])
            if price <= 0 or np.isnan(price):
                continue
            deltas[s] = (nav_open * float(weights.get(s, 0.0)) / price) - shares[s]

        for s, delta in deltas.items():  # sells free up cash
            if delta < 0:
                price = float(open_.at[ts, s])
                qty = -delta
                if qty * price < self.min_trade_dollars:
                    continue
                cash += qty * price * (1.0 - self.slippage_rate)
                shares[s] -= qty

        for s, delta in deltas.items():  # then buys
            if delta > 0:
                price = float(open_.at[ts, s])
                if delta * price < self.min_trade_dollars:
                    continue
                cost = delta * price * (1.0 + self.slippage_rate)
                if cost > cash:
                    delta = cash / (price * (1.0 + self.slippage_rate))
                    cost = delta * price * (1.0 + self.slippage_rate)
                if delta * price < self.min_trade_dollars:
                    continue
                cash -= cost
                shares[s] += delta

        return cash

    def _summarize(
        self,
        name: str,
        equity_series: pd.Series,
        n_rebalances: int,
        benchmark_df: pd.DataFrame | None,
        benchmark_symbol: str | None,
        index: pd.Index,
    ) -> PortfolioBacktestReport:
        final_equity = float(equity_series.iloc[-1])
        total_return_pct = (final_equity / self.initial_capital - 1.0) * 100.0
        daily = equity_series.pct_change().dropna()
        if len(daily) > 0 and daily.std() > 0:
            sharpe = float((daily.mean() / daily.std()) * np.sqrt(252))
        else:
            sharpe = 0.0
        running_max = equity_series.cummax()
        drawdown = (equity_series - running_max) / running_max
        max_drawdown_pct = float(drawdown.min() * 100.0)

        bench_sym: str | None = None
        bench_ret: float | None = None
        excess: float | None = None
        if benchmark_df is not None and len(benchmark_df) > 1:
            bench_close = benchmark_df["close"].astype(float).reindex(index).ffill().bfill()
            if len(bench_close) > 1 and bench_close.iloc[0] > 0:
                bench_ret = float(bench_close.iloc[-1] / bench_close.iloc[0] - 1.0) * 100.0
                excess = total_return_pct - bench_ret
                bench_sym = benchmark_symbol

        return PortfolioBacktestReport(
            strategy=name,
            initial_capital=round(self.initial_capital, 2),
            final_equity=round(final_equity, 2),
            total_return_pct=round(total_return_pct, 2),
            sharpe_ratio=round(sharpe, 2),
            max_drawdown_pct=round(max_drawdown_pct, 2),
            n_rebalances=n_rebalances,
            benchmark_symbol=bench_sym,
            benchmark_return_pct=round(bench_ret, 2) if bench_ret is not None else None,
            excess_return_pct=round(excess, 2) if excess is not None else None,
        )
