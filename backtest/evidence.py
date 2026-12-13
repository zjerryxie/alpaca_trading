"""Evidence tooling: out-of-sample split, benchmark comparison, cost sensitivity.

A backtest is only exploratory until it has a frozen parameter set, an OOS
window, realistic costs, a benchmark and a paper record. These helpers supply the
mechanical pieces (split, benchmark, slippage sweep) so a result can be reported
honestly. They never tune parameters on the reporting window.
"""

from __future__ import annotations

import pandas as pd

from backtest.engine import BacktestEngine, BacktestReport
from strategies.base_strategy import BaseStrategy

DEFAULT_BPS_LEVELS: tuple[float, ...] = (0.0, 5.0, 10.0, 25.0)


def split_oos(
    df: pd.DataFrame, oos_ratio: float = 0.3
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split ``df`` positionally into ``(in_sample, out_of_sample)`` frames."""
    if not 0.0 < oos_ratio < 1.0:
        raise ValueError("oos_ratio must be in (0, 1).")
    n = len(df)
    if n < 2:
        raise ValueError("Need at least 2 rows to split.")
    n_oos = int(round(n * oos_ratio))
    n_oos = max(1, min(n - 1, n_oos))
    split_at = n - n_oos
    return df.iloc[:split_at].copy(), df.iloc[split_at:].copy()


def slippage_sweep(
    symbol: str,
    df: pd.DataFrame,
    strategy: BaseStrategy,
    bps_levels: tuple[float, ...] = DEFAULT_BPS_LEVELS,
    initial_capital: float = 10_000.0,
    benchmark_df: pd.DataFrame | None = None,
    benchmark_symbol: str | None = None,
) -> list[tuple[float, BacktestReport]]:
    """Re-run the same strategy at several slippage levels; return ``(bps, report)``."""
    out: list[tuple[float, BacktestReport]] = []
    for bps in bps_levels:
        engine = BacktestEngine(initial_capital=initial_capital, slippage_bps=bps)
        out.append(
            (
                bps,
                engine.run(
                    symbol,
                    df,
                    strategy,
                    benchmark_df=benchmark_df,
                    benchmark_symbol=benchmark_symbol,
                ),
            )
        )
    return out


def run_evidence(
    symbol: str,
    df: pd.DataFrame,
    strategy: BaseStrategy,
    oos_ratio: float = 0.3,
    bps_levels: tuple[float, ...] = DEFAULT_BPS_LEVELS,
    initial_capital: float = 10_000.0,
    benchmark_df: pd.DataFrame | None = None,
    benchmark_symbol: str | None = None,
) -> dict[str, object]:
    """Produce in-sample, OOS, and slippage-sweep reports in one call."""
    in_sample, out_of_sample = split_oos(df, oos_ratio)
    engine = BacktestEngine(initial_capital=initial_capital)
    is_report = engine.run(
        symbol, in_sample, strategy, benchmark_df=benchmark_df, benchmark_symbol=benchmark_symbol
    )
    oos_report = engine.run(
        symbol, out_of_sample, strategy, benchmark_df=benchmark_df, benchmark_symbol=benchmark_symbol
    )
    sweep = slippage_sweep(
        symbol,
        out_of_sample,
        strategy,
        bps_levels=bps_levels,
        initial_capital=initial_capital,
        benchmark_df=benchmark_df,
        benchmark_symbol=benchmark_symbol,
    )
    return {
        "in_sample": is_report,
        "out_of_sample": oos_report,
        "slippage_sweep": sweep,
        "oos_ratio": oos_ratio,
        "in_sample_bars": len(in_sample),
        "out_of_sample_bars": len(out_of_sample),
    }
