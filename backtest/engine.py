from dataclasses import dataclass
import numpy as np
import pandas as pd
from strategies.base_strategy import BaseStrategy


@dataclass
class BacktestReport:
    symbol: str
    strategy: str
    initial_capital: float
    final_equity: float
    total_return_pct: float
    sharpe_ratio: float
    max_drawdown_pct: float
    total_trades: int
    benchmark_symbol: str | None = None
    benchmark_return_pct: float | None = None
    excess_return_pct: float | None = None
    beta: float | None = None
    alpha_annual_pct: float | None = None


class BacktestEngine:
    """Simulates long-only strategy execution using next-bar open prices to avoid lookahead bias."""

    def __init__(self, initial_capital: float = 10_000.0, slippage_bps: float = 5.0) -> None:
        self.initial_capital = initial_capital
        self.slippage_rate = slippage_bps / 10_000.0

    def run(
        self,
        symbol: str,
        df: pd.DataFrame,
        strategy: BaseStrategy,
        benchmark_df: pd.DataFrame | None = None,
        benchmark_symbol: str | None = None,
    ) -> BacktestReport:
        signals_df = strategy.generate_signals(df)

        # Shift signal by 1 bar so decisions made at bar T's close execute at bar T+1's open
        exec_signal = signals_df["signal"].shift(1).fillna(0).astype(int)

        cash = self.initial_capital
        shares = 0.0
        trades = 0
        equity_curve: list[float] = []

        for idx, row in signals_df.iterrows():
            sig = int(exec_signal.loc[idx])
            open_price = float(row["open"])
            close_price = float(row["close"])

            if sig == 1 and shares == 0.0:
                fill_price = open_price * (1.0 + self.slippage_rate)
                shares = cash / fill_price
                cash = 0.0
                trades += 1
            elif sig == -1 and shares > 0.0:
                fill_price = open_price * (1.0 - self.slippage_rate)
                cash = shares * fill_price
                shares = 0.0
                trades += 1

            equity_curve.append(cash + shares * close_price)

        equity_series = pd.Series(equity_curve, index=signals_df.index)
        final_equity = float(equity_series.iloc[-1])
        total_return_pct = ((final_equity / self.initial_capital) - 1.0) * 100.0

        daily_returns = equity_series.pct_change().dropna()
        if not daily_returns.empty and daily_returns.std() > 0:
            sharpe_ratio = float((daily_returns.mean() / daily_returns.std()) * np.sqrt(252))
        else:
            sharpe_ratio = 0.0

        running_max = equity_series.cummax()
        drawdown = (equity_series - running_max) / running_max
        max_drawdown_pct = float(drawdown.min() * 100.0)

        bench_sym: str | None = None
        bench_ret: float | None = None
        excess: float | None = None
        beta: float | None = None
        alpha_annual: float | None = None

        if benchmark_df is not None and len(benchmark_df) > 1:
            bench_close = (
                benchmark_df["close"].astype(float).reindex(signals_df.index).ffill().bfill()
            )
            if len(bench_close) > 1 and bench_close.iloc[0] > 0:
                bench_ret = float(bench_close.iloc[-1] / bench_close.iloc[0] - 1.0) * 100.0
                excess = total_return_pct - bench_ret
                bench_returns = bench_close.pct_change().dropna()
                aligned = pd.concat(
                    [daily_returns, bench_returns], axis=1, keys=["strat", "bench"]
                ).dropna()
                if len(aligned) > 1 and aligned["bench"].var() > 0:
                    cov = float(aligned["strat"].cov(aligned["bench"]))
                    var = float(aligned["bench"].var())
                    beta = cov / var
                    alpha_annual = float(
                        (aligned["strat"].mean() - beta * aligned["bench"].mean()) * 252 * 100.0
                    )
                bench_sym = benchmark_symbol

        return BacktestReport(
            symbol=symbol,
            strategy=strategy.name,
            initial_capital=round(self.initial_capital, 2),
            final_equity=round(final_equity, 2),
            total_return_pct=round(total_return_pct, 2),
            sharpe_ratio=round(sharpe_ratio, 2),
            max_drawdown_pct=round(max_drawdown_pct, 2),
            total_trades=trades,
            benchmark_symbol=bench_sym,
            benchmark_return_pct=round(bench_ret, 2) if bench_ret is not None else None,
            excess_return_pct=round(excess, 2) if excess is not None else None,
            beta=round(beta, 3) if beta is not None else None,
            alpha_annual_pct=round(alpha_annual, 2) if alpha_annual is not None else None,
        )
