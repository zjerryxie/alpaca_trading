"""Date-bounded backtest runner for strategy_1.

Runs the existing SMA crossover strategy on a single ETF (default TECL) with
next-bar-open fills and a benchmark. The workflow is backtest-only: it never
submits orders.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

from backtest.engine import BacktestEngine, BacktestReport
from backtest.evidence import DEFAULT_BPS_LEVELS, split_oos
from data.downloader import AlpacaDataDownloader
from profiles.strategy_1.config import Strategy1Config
from strategies.base_strategy import BaseStrategy
from strategies.ma_crossover import MovingAverageCrossover




@dataclass(frozen=True)
class WalkForwardFold:
    """One expanding-window OOS evaluation with the parameters held fixed."""

    fold: int
    oos_start: pd.Timestamp
    oos_end: pd.Timestamp
    oos_bars: int
    is_bars: int
    initial_target_pos: int
    strategy: BacktestReport
    buy_hold: BacktestReport


@dataclass(frozen=True)
class ResearchCandidate:
    """One IS-only calibration candidate. Not an OOS result."""

    fast_window: int
    slow_window: int
    report: BacktestReport
    score: float


def _benchmark_for(frame: pd.DataFrame, benchmark: pd.DataFrame | None) -> pd.DataFrame | None:
    if benchmark is None:
        return None
    return benchmark.reindex(frame.index).ffill().bfill()


class _SignalsFromFullHistory(BaseStrategy):
    """Reuse signals computed on the full window for an OOS sub-frame.

    The SMA values at an OOS bar depend only on that bar and earlier bars, so
    retaining earlier bars for warmup is not lookahead. The engine still shifts
    signals by one bar and fills at the next open.
    """

    def __init__(self, signals: pd.DataFrame, name: str) -> None:
        super().__init__(name)
        self._signals = signals

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        return self._signals.loc[df.index].copy()


def cache_path(cfg: Strategy1Config, symbol: str) -> Path:
    return cfg.data_dir / f"{symbol.strip().upper()}_1Day.parquet"


def normalize_index(df: pd.DataFrame) -> pd.DataFrame:
    """Return a UTC, sorted copy of a bar frame."""
    out = df.copy()
    idx = pd.DatetimeIndex(out.index)
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    else:
        idx = idx.tz_convert("UTC")
    out.index = idx
    return out.sort_index()


def slice_window(df: pd.DataFrame, start: datetime, end: datetime) -> pd.DataFrame:
    """Keep only bars inside the inclusive UTC backtest window."""
    out = normalize_index(df)
    mask = (out.index >= pd.Timestamp(start)) & (out.index <= pd.Timestamp(end))
    return out.loc[mask].copy()


def load_window_data(
    cfg: Strategy1Config,
    symbols: Iterable[str],
    *,
    use_cache: bool = False,
    save_parquet: bool = True,
    fetcher: AlpacaDataDownloader | None = None,
) -> dict[str, pd.DataFrame]:
    """Load daily bars for the configured window from cache or Alpaca.

    When all requested symbols are cached and ``use_cache=True``, no Alpaca
    credentials are required.
    """
    cfg.validate()
    clean = sorted({s.strip().upper() for s in symbols if s and s.strip()})
    if not clean:
        raise ValueError("At least one symbol is required.")

    start, end = cfg.window_bounds()
    out: dict[str, pd.DataFrame] = {}
    missing: list[str] = []

    if use_cache:
        for symbol in clean:
            path = cache_path(cfg, symbol)
            if path.exists():
                out[symbol] = slice_window(pd.read_parquet(path), start, end)
            else:
                missing.append(symbol)
    else:
        missing = clean

    if missing:
        downloader = fetcher or AlpacaDataDownloader()
        fetched = downloader.fetch_bars(
            missing,
            start=start,
            end=end,
            timeframe="1Day",
            save_parquet=False,
        )
        for symbol, frame in fetched.items():
            normalized = normalize_index(frame)
            if save_parquet:
                cfg.data_dir.mkdir(parents=True, exist_ok=True)
                normalized.to_parquet(cache_path(cfg, symbol), engine="pyarrow")
            out[symbol] = slice_window(normalized, start, end)

    return out


def run_strategy_1(
    cfg: Strategy1Config,
    *,
    data: dict[str, pd.DataFrame] | None = None,
    benchmark_df: pd.DataFrame | None = None,
    use_cache: bool = False,
    save_parquet: bool = True,
    fetcher: AlpacaDataDownloader | None = None,
) -> BacktestReport:
    """Run TECL SMA crossover backtest for the configured date window."""
    cfg.validate()
    start, end = cfg.window_bounds()

    if data is not None:
        source = data
    else:
        source = load_window_data(
            cfg,
            [cfg.symbol, cfg.benchmark_symbol],
            use_cache=use_cache,
            save_parquet=save_parquet,
            fetcher=fetcher,
        )

    symbol = cfg.symbol.strip().upper()
    bars = source.get(symbol)
    if bars is None or bars.empty:
        raise RuntimeError(
            f"No {symbol} bars found between {start.date()} and {end.date()}. "
            "Check the date window, cache and Alpaca data access."
        )
    bars = slice_window(bars, start, end)
    if len(bars) < cfg.slow_window + 1:
        raise ValueError(
            f"Need at least {cfg.slow_window + 1} daily bars in the window for "
            f"SMA({cfg.slow_window}); got {len(bars)}."
        )

    benchmark = benchmark_df
    if benchmark is None:
        benchmark = source.get(cfg.benchmark_symbol.strip().upper())
    if benchmark is not None:
        benchmark = slice_window(benchmark, start, end)

    strategy = MovingAverageCrossover(
        fast_window=cfg.fast_window,
        slow_window=cfg.slow_window,
    )
    engine = BacktestEngine(
        initial_capital=cfg.initial_capital,
        slippage_bps=cfg.slippage_bps,
    )
    return engine.run(
        symbol=symbol,
        df=bars,
        strategy=strategy,
        benchmark_df=benchmark,
        benchmark_symbol=cfg.benchmark_symbol.strip().upper(),
    )


def _run_oos_with_carry(
    symbol: str,
    out_of_sample: pd.DataFrame,
    signals: pd.DataFrame,
    initial_target: int,
    *,
    strategy_name: str,
    initial_capital: float,
    slippage_bps: float,
    benchmark_df: pd.DataFrame | None = None,
    benchmark_symbol: str | None = None,
) -> BacktestReport:
    """Evaluate an OOS frame while carrying the position held at the split.

    The last in-sample target position is filled at the first OOS bar's open.
    Later signals are still executed at the following bar's open. This avoids
    the misleading "flat at split" result for strategies that were invested.
    """
    slippage_rate = slippage_bps / 10_000.0
    cash = float(initial_capital)
    shares = 0.0
    trades = 0
    idx = out_of_sample.index

    if initial_target == 1 and shares == 0.0:
        fill_price = float(out_of_sample["open"].iloc[0]) * (1.0 + slippage_rate)
        shares = cash / fill_price
        cash = 0.0
        trades += 1

    equity_curve: list[float] = []
    for pos, (_, row) in enumerate(out_of_sample.iterrows()):
        if pos > 0:
            sig = int(signals.loc[idx[pos - 1], "signal"])
            open_price = float(row["open"])
            if sig == 1 and shares == 0.0:
                fill_price = open_price * (1.0 + slippage_rate)
                shares = cash / fill_price
                cash = 0.0
                trades += 1
            elif sig == -1 and shares > 0.0:
                fill_price = open_price * (1.0 - slippage_rate)
                cash = shares * fill_price
                shares = 0.0
                trades += 1
        equity_curve.append(cash + shares * float(row["close"]))

    equity_series = pd.Series(equity_curve, index=idx)
    final_equity = float(equity_series.iloc[-1])
    total_return_pct = ((final_equity / initial_capital) - 1.0) * 100.0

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
        bench_close = benchmark_df["close"].astype(float).reindex(idx).ffill().bfill()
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
        strategy=strategy_name,
        initial_capital=round(initial_capital, 2),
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


def run_strategy_1_evidence(
    cfg: Strategy1Config,
    *,
    data: dict[str, pd.DataFrame] | None = None,
    benchmark_df: pd.DataFrame | None = None,
    use_cache: bool = False,
    save_parquet: bool = True,
    fetcher: AlpacaDataDownloader | None = None,
) -> dict[str, object]:
    """Run in-sample/OOS evidence for strategy_1 with fixed parameters.

    Indicators are computed once on the full window so the 63-day SMA has
    warmup history. The position held at the last IS bar is carried into the
    first OOS open, so the OOS result does not assume a false flat start.
    """
    cfg.validate()
    start, end = cfg.window_bounds()

    if data is not None:
        source = data
    else:
        source = load_window_data(
            cfg,
            [cfg.symbol, cfg.benchmark_symbol],
            use_cache=use_cache,
            save_parquet=save_parquet,
            fetcher=fetcher,
        )

    symbol = cfg.symbol.strip().upper()
    benchmark_symbol = cfg.benchmark_symbol.strip().upper()
    bars = source.get(symbol)
    if bars is None or bars.empty:
        raise RuntimeError(
            f"No {symbol} bars found between {start.date()} and {end.date()}. "
            "Check the date window, cache and Alpaca data access."
        )
    bars = slice_window(bars, start, end)
    if len(bars) < cfg.slow_window + 1:
        raise ValueError(
            f"Need at least {cfg.slow_window + 1} daily bars in the window for "
            f"SMA({cfg.slow_window}); got {len(bars)}."
        )

    benchmark = benchmark_df
    if benchmark is None:
        benchmark = source.get(benchmark_symbol)
    if benchmark is not None:
        benchmark = slice_window(benchmark, start, end)

    in_sample, out_of_sample = split_oos(bars, cfg.oos_ratio)
    if len(out_of_sample) < 2:
        raise ValueError("OOS window is too short to evaluate next-bar-open fills.")

    base_strategy = MovingAverageCrossover(
        fast_window=cfg.fast_window,
        slow_window=cfg.slow_window,
    )
    full_signals = base_strategy.generate_signals(bars)
    signal_strategy = _SignalsFromFullHistory(full_signals, base_strategy.name)
    initial_target = int(full_signals.loc[in_sample.index[-1], "target_pos"])

    def bench_for(frame: pd.DataFrame) -> pd.DataFrame | None:
        return _benchmark_for(frame, benchmark)

    engine = BacktestEngine(
        initial_capital=cfg.initial_capital,
        slippage_bps=cfg.slippage_bps,
    )
    is_report = engine.run(
        symbol,
        in_sample,
        signal_strategy,
        benchmark_df=bench_for(in_sample),
        benchmark_symbol=benchmark_symbol,
    )
    oos_report = _run_oos_with_carry(
        symbol,
        out_of_sample,
        full_signals,
        initial_target,
        strategy_name=base_strategy.name,
        initial_capital=cfg.initial_capital,
        slippage_bps=cfg.slippage_bps,
        benchmark_df=bench_for(out_of_sample),
        benchmark_symbol=benchmark_symbol,
    )

    sweep: list[tuple[float, BacktestReport]] = []
    for bps in DEFAULT_BPS_LEVELS:
        sweep.append(
            (
                bps,
                _run_oos_with_carry(
                    symbol,
                    out_of_sample,
                    full_signals,
                    initial_target,
                    strategy_name=base_strategy.name,
                    initial_capital=cfg.initial_capital,
                    slippage_bps=bps,
                    benchmark_df=bench_for(out_of_sample),
                    benchmark_symbol=benchmark_symbol,
                ),
            )
        )

    return {
        "in_sample": is_report,
        "out_of_sample": oos_report,
        "slippage_sweep": sweep,
        "oos_ratio": cfg.oos_ratio,
        "in_sample_bars": len(in_sample),
        "out_of_sample_bars": len(out_of_sample),
        "split_date": out_of_sample.index[0],
        "initial_target_pos": initial_target,
        "symbol": symbol,
    }


def _walk_forward_bounds(n_is: int, n_oos: int, folds: int) -> list[int]:
    """Return bar offsets that split the OOS tail into ``folds`` equal folds."""
    if n_oos < folds * 2:
        raise ValueError(
            f"Need at least {folds * 2} OOS bars for {folds} walk-forward folds "
            f"(got {n_oos}). Extend the window, reduce folds, or lower oos_ratio."
        )
    bounds = [n_is + int(round(k * n_oos / folds)) for k in range(folds + 1)]
    bounds[-1] = n_is + n_oos
    return bounds


def run_strategy_1_walk_forward(
    cfg: Strategy1Config,
    *,
    data: dict[str, pd.DataFrame] | None = None,
    benchmark_df: pd.DataFrame | None = None,
    use_cache: bool = False,
    save_parquet: bool = True,
    fetcher: AlpacaDataDownloader | None = None,
) -> dict[str, object]:
    """Run expanding-window walk-forward OOS with the same frozen parameters.

    Signals are computed once on the full window so each fold keeps its SMA
    warmup from earlier bars. Only the fold's OOS bars are evaluated, starting
    from the target position held at that fold's split open. Every fold is
    funded with the same fresh capital so returns are comparable across folds.
    """
    cfg.validate()
    start, end = cfg.window_bounds()

    if data is not None:
        source = data
    else:
        source = load_window_data(
            cfg,
            [cfg.symbol, cfg.benchmark_symbol],
            use_cache=use_cache,
            save_parquet=save_parquet,
            fetcher=fetcher,
        )

    symbol = cfg.symbol.strip().upper()
    benchmark_symbol = cfg.benchmark_symbol.strip().upper()
    bars = source.get(symbol)
    if bars is None or bars.empty:
        raise RuntimeError(
            f"No {symbol} bars found between {start.date()} and {end.date()}. "
            "Check the date window, cache and Alpaca data access."
        )
    bars = slice_window(bars, start, end)
    if len(bars) < cfg.slow_window + 1:
        raise ValueError(
            f"Need at least {cfg.slow_window + 1} daily bars in the window for "
            f"SMA({cfg.slow_window}); got {len(bars)}."
        )

    benchmark = benchmark_df
    if benchmark is None:
        benchmark = source.get(benchmark_symbol)
    if benchmark is not None:
        benchmark = slice_window(benchmark, start, end)

    in_sample, out_of_sample = split_oos(bars, cfg.oos_ratio)
    bounds = _walk_forward_bounds(len(in_sample), len(out_of_sample), cfg.walk_forward_folds)

    base_strategy = MovingAverageCrossover(
        fast_window=cfg.fast_window,
        slow_window=cfg.slow_window,
    )
    full_signals = base_strategy.generate_signals(bars)
    flat_signals = pd.DataFrame({"signal": 0}, index=bars.index)
    bench_full = (
        benchmark.reindex(bars.index).ffill().bfill() if benchmark is not None else None
    )

    fold_inputs: list[tuple[pd.DataFrame, int, pd.DataFrame | None]] = []
    for lo, hi in zip(bounds[:-1], bounds[1:]):
        oos = bars.iloc[lo:hi]
        initial_target = int(full_signals.loc[bars.index[lo - 1], "target_pos"])
        bench_oos = bench_full.loc[oos.index] if bench_full is not None else None
        fold_inputs.append((oos, initial_target, bench_oos))

    fold_reports: list[WalkForwardFold] = []
    for fold_no, (oos, initial_target, bench_oos) in enumerate(fold_inputs, start=1):
        strategy_report = _run_oos_with_carry(
            symbol,
            oos,
            full_signals,
            initial_target,
            strategy_name=base_strategy.name,
            initial_capital=cfg.initial_capital,
            slippage_bps=cfg.slippage_bps,
            benchmark_df=bench_oos,
            benchmark_symbol=benchmark_symbol,
        )
        buy_hold_report = _run_oos_with_carry(
            symbol,
            oos,
            flat_signals,
            1,
            strategy_name=f"BUY_HOLD_{symbol}",
            initial_capital=cfg.initial_capital,
            slippage_bps=cfg.slippage_bps,
            benchmark_df=bench_oos,
            benchmark_symbol=benchmark_symbol,
        )
        fold_reports.append(
            WalkForwardFold(
                fold=fold_no,
                oos_start=oos.index[0],
                oos_end=oos.index[-1],
                oos_bars=len(oos),
                is_bars=bounds[fold_no - 1],
                initial_target_pos=initial_target,
                strategy=strategy_report,
                buy_hold=buy_hold_report,
            )
        )

    strat_returns = [f.strategy.total_return_pct for f in fold_reports]
    bench_excess = [
        f.strategy.excess_return_pct
        for f in fold_reports
        if f.strategy.excess_return_pct is not None
    ]
    bh_excess = [
        f.strategy.total_return_pct - f.buy_hold.total_return_pct for f in fold_reports
    ]
    summary: dict[str, object] = {
        "folds": len(fold_reports),
        "total_oos_bars": sum(f.oos_bars for f in fold_reports),
        "mean_oos_return_pct": round(float(np.mean(strat_returns)), 2),
        "median_oos_return_pct": round(float(np.median(strat_returns)), 2),
        "worst_oos_return_pct": round(float(np.min(strat_returns)), 2),
        "best_oos_return_pct": round(float(np.max(strat_returns)), 2),
        "mean_excess_vs_benchmark_pct": (
            round(float(np.mean(bench_excess)), 2) if bench_excess else None
        ),
        "folds_beating_benchmark": sum(1 for value in bench_excess if value > 0),
        "benchmark_folds_compared": len(bench_excess),
        "mean_excess_vs_buy_hold_pct": round(float(np.mean(bh_excess)), 2),
        "folds_beating_buy_hold": sum(1 for value in bh_excess if value > 0),
    }

    sweep: list[tuple[float, float]] = []
    for bps in DEFAULT_BPS_LEVELS:
        fold_returns = [
            _run_oos_with_carry(
                symbol,
                oos,
                full_signals,
                initial_target,
                strategy_name=base_strategy.name,
                initial_capital=cfg.initial_capital,
                slippage_bps=bps,
                benchmark_df=None,
            ).total_return_pct
            for oos, initial_target, _ in fold_inputs
        ]
        sweep.append((bps, round(float(np.mean(fold_returns)), 2)))

    return {
        "folds": fold_reports,
        "summary": summary,
        "slippage_sweep": sweep,
        "symbol": symbol,
        "benchmark_symbol": benchmark_symbol,
        "oos_ratio": cfg.oos_ratio,
        "split_dates": [f.oos_start for f in fold_reports],
    }


def run_strategy_1_research(
    cfg: Strategy1Config,
    *,
    data: dict[str, pd.DataFrame] | None = None,
    benchmark_df: pd.DataFrame | None = None,
    use_cache: bool = False,
    save_parquet: bool = True,
    fetcher: AlpacaDataDownloader | None = None,
    fast_grid: Iterable[int] = (5, 10, 15, 20),
    slow_grid: Iterable[int] = (40, 50, 63, 100, 126),
    top_n: int = 10,
) -> dict[str, object]:
    """IS-only parameter search. Results are diagnostics, not evidence.

    The selected candidate must be copied into frozen config/code before running
    validation or paper execution. This function never writes config.
    """
    cfg.validate()
    start, end = cfg.window_bounds()
    if data is not None:
        source = data
    else:
        source = load_window_data(
            cfg,
            [cfg.symbol, cfg.benchmark_symbol],
            use_cache=use_cache,
            save_parquet=save_parquet,
            fetcher=fetcher,
        )

    symbol = cfg.symbol.strip().upper()
    benchmark_symbol = cfg.benchmark_symbol.strip().upper()
    bars = source.get(symbol)
    if bars is None or bars.empty:
        raise RuntimeError(
            f"No {symbol} bars found between {start.date()} and {end.date()}. "
            "Check the date window, cache and Alpaca data access."
        )
    bars = slice_window(bars, start, end)
    benchmark = benchmark_df
    if benchmark is None:
        benchmark = source.get(benchmark_symbol)
    if benchmark is not None:
        benchmark = slice_window(benchmark, start, end)

    in_sample, out_of_sample = split_oos(bars, cfg.oos_ratio)
    candidates: list[ResearchCandidate] = []
    rejected: list[str] = []
    for fast in sorted({int(v) for v in fast_grid}):
        for slow in sorted({int(v) for v in slow_grid}):
            if fast <= 0 or slow <= 0 or fast >= slow:
                rejected.append(f"{fast}/{slow} (invalid)")
                continue
            if len(in_sample) < slow + 1:
                rejected.append(f"{fast}/{slow} (insufficient IS bars)")
                continue
            strategy = MovingAverageCrossover(fast_window=fast, slow_window=slow)
            report = BacktestEngine(
                initial_capital=cfg.initial_capital, slippage_bps=cfg.slippage_bps
            ).run(
                symbol,
                in_sample,
                strategy,
                benchmark_df=_benchmark_for(in_sample, benchmark),
                benchmark_symbol=benchmark_symbol,
            )
            score = report.sharpe_ratio
            candidates.append(ResearchCandidate(fast, slow, report, score))

    if not candidates:
        raise ValueError("No valid SMA candidates fit the in-sample window.")

    ranked = sorted(
        candidates,
        key=lambda c: (c.score, c.report.total_return_pct, -c.report.max_drawdown_pct),
        reverse=True,
    )
    frozen = next((c for c in ranked if c.fast_window == cfg.fast_window and c.slow_window == cfg.slow_window), None)
    return {
        "symbol": symbol,
        "benchmark_symbol": benchmark_symbol,
        "in_sample_bars": len(in_sample),
        "out_of_sample_bars": len(out_of_sample),
        "split_date": out_of_sample.index[0],
        "oos_ratio": cfg.oos_ratio,
        "candidates_tested": len(ranked),
        "rejected": rejected,
        "ranked": ranked[: max(1, top_n)],
        "best": ranked[0],
        "frozen": frozen,
        "frozen_is_current_best": frozen is ranked[0] if frozen is not None else False,
    }


def _metric_lines(report: BacktestReport) -> list[str]:
    lines = [
        f"Return: {report.total_return_pct:+.2f}%",
        f"Final equity: ${report.final_equity:,.2f}",
        f"Sharpe: {report.sharpe_ratio:.2f}",
        f"Max drawdown: {report.max_drawdown_pct:.2f}%",
        f"Trades: {report.total_trades}",
    ]
    if report.benchmark_return_pct is not None:
        lines.extend(
            [
                f"Benchmark ({report.benchmark_symbol}): {report.benchmark_return_pct:+.2f}%",
                f"Excess return: {report.excess_return_pct:+.2f}%",
                f"Beta: {report.beta}",
                f"Annualized alpha: {report.alpha_annual_pct:+.2f}%",
            ]
        )
    else:
        lines.append("Benchmark: unavailable")
    return lines


def format_report(report: BacktestReport, cfg: Strategy1Config) -> str:
    """Render a compact human-readable backtest result."""
    lines = [
        f"=== strategy_1 backtest: {cfg.symbol} SMA crossover ===",
        f"Window: {cfg.start_date} -> {cfg.end_date}",
        f"Windows: fast={cfg.fast_window} daily bars (~2 weeks), "
        f"slow={cfg.slow_window} daily bars (~3 months)",
        f"Capital: ${report.initial_capital:,.2f} | Slippage: {cfg.slippage_bps:g} bps",
        "",
    ]
    lines.extend(_metric_lines(report))
    return "\n".join(lines)


def format_evidence_report(
    result: dict[str, object],
    cfg: Strategy1Config,
) -> str:
    """Render strategy_1 in-sample/OOS evidence in plain text."""
    is_report = result["in_sample"]
    oos_report = result["out_of_sample"]
    sweep = result["slippage_sweep"]
    split_date = result["split_date"]

    lines = [
        f"=== strategy_1 evidence: {cfg.symbol} SMA crossover ===",
        f"Window: {cfg.start_date} -> {cfg.end_date}",
        f"Frozen params: fast={cfg.fast_window}, slow={cfg.slow_window}, "
        f"capital=${cfg.initial_capital:,.2f}, base slippage={cfg.slippage_bps:g} bps",
        f"OOS ratio: {cfg.oos_ratio:.0%} | split: {pd.Timestamp(split_date).date()} | "
        f"IS bars: {result['in_sample_bars']} | OOS bars: {result['out_of_sample_bars']}",
        "OOS inherits "
        + ("LONG" if result["initial_target_pos"] == 1 else "CASH")
        + " at the split open; prior bars are used only for SMA warmup.",
        "",
        "In-sample:",
    ]
    lines.extend(f"  {line}" for line in _metric_lines(is_report))
    lines.extend(["", "Out-of-sample:"])
    lines.extend(f"  {line}" for line in _metric_lines(oos_report))
    lines.extend(["", "OOS slippage sweep:"])
    for bps, report in sweep:
        lines.append(
            f"  {bps:g} bps: {report.total_return_pct:+.2f}% return | "
            f"{report.max_drawdown_pct:.2f}% max DD | {report.total_trades} trades"
        )
    return "\n".join(lines)


def format_research_report(result: dict[str, object], cfg: Strategy1Config) -> str:
    ranked: list[ResearchCandidate] = result["ranked"]  # type: ignore[assignment]
    best: ResearchCandidate = result["best"]  # type: ignore[assignment]
    frozen: ResearchCandidate | None = result["frozen"]  # type: ignore[assignment]
    lines = [
        f"=== strategy_1 research (IS only): {cfg.symbol} SMA crossover ===",
        f"Window: {cfg.start_date} -> {cfg.end_date}",
        f"IS bars: {result['in_sample_bars']} | OOS bars reserved (untouched): {result['out_of_sample_bars']} | "
        f"split: {pd.Timestamp(result['split_date']).date()}",
        f"Objective: IS Sharpe (higher is better). Costs: {cfg.slippage_bps:g} bps. "
        f"Candidates tested: {result['candidates_tested']}.",
        "WARNING: Research output is NOT evidence. Do not tune on OOS. "
        "Freeze chosen params before validation.",
        "",
        "Top candidates (IS only):",
        "  fast slow |  Sharpe |  Return |  MaxDD | Trades | vs bench",
    ]
    for cand in ranked:
        rep = cand.report
        excess = f"{rep.excess_return_pct:+.2f}%" if rep.excess_return_pct is not None else "n/a"
        marker = " *frozen*" if (cand.fast_window == cfg.fast_window and cand.slow_window == cfg.slow_window) else ""
        lines.append(
            f"  {cand.fast_window:>4} {cand.slow_window:>4} | {rep.sharpe_ratio:7.2f} | "
            f"{rep.total_return_pct:+7.2f}% | {rep.max_drawdown_pct:6.2f}% | {rep.total_trades:>6} | {excess}{marker}"
        )
    if result["rejected"]:
        lines.extend(["", f"Rejected: {', '.join(result['rejected'])}"])
    lines.extend(["", "Selection:"])
    lines.append(
        f"  Best IS candidate: fast={best.fast_window}, slow={best.slow_window}, Sharpe={best.report.sharpe_ratio:.2f}"
    )
    if frozen is None:
        lines.append(
            f"  Frozen config: fast={cfg.fast_window}, slow={cfg.slow_window} (not in tested grid)"
        )
    else:
        lines.append(
            f"  Frozen config: fast={frozen.fast_window}, slow={frozen.slow_window}, Sharpe={frozen.report.sharpe_ratio:.2f}"
        )
        lines.append(
            "  Frozen == best IS candidate: " + ("yes" if result["frozen_is_current_best"] else "no")
        )
    lines.append(
        "  Next: copy chosen params into Strategy1Config / CLI defaults, then run "
        "`--mode validate` (walk-forward OOS). Do not use this search to pick OOS params."
    )
    return "\n".join(lines)


def format_walk_forward_report(
    result: dict[str, object],
    cfg: Strategy1Config,
) -> str:
    """Render expanding-window walk-forward OOS results in plain text."""
    folds: list[WalkForwardFold] = result["folds"]  # type: ignore[assignment]
    summary: dict[str, object] = result["summary"]  # type: ignore[assignment]
    sweep: list[tuple[float, float]] = result["slippage_sweep"]  # type: ignore[assignment]

    lines = [
        f"=== strategy_1 walk-forward OOS: {cfg.symbol} SMA crossover ===",
        f"Window: {cfg.start_date} -> {cfg.end_date}",
        f"Frozen params: fast={cfg.fast_window}, slow={cfg.slow_window}, "
        f"capital=${cfg.initial_capital:,.2f}, base slippage={cfg.slippage_bps:g} bps",
        f"OOS tail: {cfg.oos_ratio:.0%} split into {len(folds)} expanding folds | "
        f"OOS bars: {summary['total_oos_bars']}",
        "Each fold inherits LONG/CASH from earlier bars at its split open; "
        "fresh capital per fold.",
        "",
        "Fold | OOS window                | Bars |  Strategy |      SPY |   vs SPY | "
        " Buy&Hold |   vs B&H | MaxDD",
    ]
    for fold in folds:
        strategy = fold.strategy
        bench_ret = (
            f"{strategy.benchmark_return_pct:+.2f}%"
            if strategy.benchmark_return_pct is not None
            else "n/a"
        )
        vs_bench = (
            f"{strategy.excess_return_pct:+.2f}%"
            if strategy.excess_return_pct is not None
            else "n/a"
        )
        vs_bh = strategy.total_return_pct - fold.buy_hold.total_return_pct
        lines.append(
            f"  {fold.fold:>2} | {fold.oos_start.date()} -> {fold.oos_end.date()} | "
            f"{fold.oos_bars:>4} | {strategy.total_return_pct:+8.2f}% | {bench_ret:>8} | "
            f"{vs_bench:>8} | {fold.buy_hold.total_return_pct:+8.2f}% | "
            f"{vs_bh:+8.2f}% | {strategy.max_drawdown_pct:6.2f}%"
        )

    lines.extend(
        [
            "",
            "Summary (equal-weight across folds):",
            f"  Mean OOS return: {summary['mean_oos_return_pct']:+.2f}% | "
            f"median: {summary['median_oos_return_pct']:+.2f}% | "
            f"worst: {summary['worst_oos_return_pct']:+.2f}% | "
            f"best: {summary['best_oos_return_pct']:+.2f}%",
        ]
    )
    bench_mean = summary["mean_excess_vs_benchmark_pct"]
    if bench_mean is not None:
        lines.append(
            f"  Mean excess vs {result['benchmark_symbol']}: {bench_mean:+.2f}% | "
            f"folds ahead: {summary['folds_beating_benchmark']}/"
            f"{summary['benchmark_folds_compared']}"
        )
    else:
        lines.append("  Benchmark: unavailable")
    lines.append(
        f"  Mean excess vs buy-and-hold {cfg.symbol}: "
        f"{summary['mean_excess_vs_buy_hold_pct']:+.2f}% | "
        f"folds ahead: {summary['folds_beating_buy_hold']}/{summary['folds']}"
    )
    lines.extend(["", "OOS slippage sweep (mean return across folds):"])
    for bps, mean_return in sweep:
        lines.append(f"  {bps:g} bps: {mean_return:+.2f}%")
    return "\n".join(lines)
