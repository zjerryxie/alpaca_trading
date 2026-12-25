"""Backtest/evidence runner for hybrid SMA+RSI strategy."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

from backtest.engine import BacktestEngine, BacktestReport
from backtest.evidence import DEFAULT_BPS_LEVELS, split_oos
from core.data import AlpacaDataDownloader
from research.strategies.hybrid_sma_rsi.config import HybridSMARSIConfig
from research.strategies.hybrid_sma_rsi.strategy import HybridSMARSI
from core.contracts import BaseStrategy


class _SignalsFromFullHistory(BaseStrategy):
    def __init__(self, signals: pd.DataFrame, name: str) -> None:
        super().__init__(name)
        self._signals = signals

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        return self._signals.loc[df.index].copy()


def cache_path(cfg: HybridSMARSIConfig, symbol: str) -> Path:
    return cfg.data_dir / f"{symbol.strip().upper()}_1Day.parquet"


def normalize_index(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    idx = pd.DatetimeIndex(out.index)
    idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    out.index = idx
    return out.sort_index()


def slice_window(df: pd.DataFrame, start, end) -> pd.DataFrame:
    out = normalize_index(df)
    mask = (out.index >= pd.Timestamp(start)) & (out.index <= pd.Timestamp(end))
    return out.loc[mask].copy()


def load_window_data(
    cfg: HybridSMARSIConfig,
    symbols: Iterable[str],
    *,
    use_cache: bool = False,
    save_parquet: bool = True,
    fetcher: AlpacaDataDownloader | None = None,
) -> dict[str, pd.DataFrame]:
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
        fetched = downloader.fetch_bars(missing, start=start, end=end, timeframe="1Day", save_parquet=False)
        for symbol, frame in fetched.items():
            normalized = normalize_index(frame)
            if save_parquet:
                cfg.data_dir.mkdir(parents=True, exist_ok=True)
                normalized.to_parquet(cache_path(cfg, symbol), engine="pyarrow")
            out[symbol] = slice_window(normalized, start, end)
    return out


def _make_strategy(cfg: HybridSMARSIConfig) -> HybridSMARSI:
    return HybridSMARSI(
        fast_window=cfg.fast_window,
        slow_window=cfg.slow_window,
        rsi_period=cfg.rsi_period,
        rsi_buy=cfg.rsi_buy,
        rsi_sell=cfg.rsi_sell,
    )


def run_backtest(
    cfg: HybridSMARSIConfig,
    *,
    data: dict[str, pd.DataFrame] | None = None,
    use_cache: bool = False,
    fetcher: AlpacaDataDownloader | None = None,
) -> BacktestReport:
    cfg.validate()
    start, end = cfg.window_bounds()
    source = data or load_window_data(cfg, [cfg.symbol, cfg.benchmark_symbol], use_cache=use_cache, fetcher=fetcher)
    symbol = cfg.symbol.strip().upper()
    benchmark_symbol = cfg.benchmark_symbol.strip().upper()
    bars = source.get(symbol)
    if bars is None or bars.empty:
        raise RuntimeError(f"No {symbol} bars found between {start.date()} and {end.date()}.")
    bars = slice_window(bars, start, end)
    benchmark = source.get(benchmark_symbol)
    if benchmark is not None:
        benchmark = slice_window(benchmark, start, end)
    strategy = _make_strategy(cfg)
    engine = BacktestEngine(initial_capital=cfg.initial_capital, slippage_bps=cfg.slippage_bps)
    return engine.run(symbol, bars, strategy, benchmark_df=benchmark, benchmark_symbol=benchmark_symbol)


def _run_oos_with_carry(symbol, out_of_sample, signals, initial_target, *, strategy_name, initial_capital, slippage_bps, benchmark_df=None, benchmark_symbol=None):
    slippage_rate = slippage_bps / 10_000.0
    cash = float(initial_capital)
    shares = 0.0
    trades = 0
    idx = out_of_sample.index
    if initial_target == 1:
        fill_price = float(out_of_sample["open"].iloc[0]) * (1.0 + slippage_rate)
        shares = cash / fill_price
        cash = 0.0
        trades += 1
    equity_curve = []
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
    sharpe = float((daily_returns.mean() / daily_returns.std()) * np.sqrt(252)) if not daily_returns.empty and daily_returns.std() > 0 else 0.0
    running_max = equity_series.cummax()
    max_dd = float(((equity_series - running_max) / running_max).min() * 100.0)
    bench_sym = bench_ret = excess = beta = alpha = None
    if benchmark_df is not None and len(benchmark_df) > 1:
        bench_close = benchmark_df["close"].astype(float).reindex(idx).ffill().bfill()
        if len(bench_close) > 1 and bench_close.iloc[0] > 0:
            bench_ret = float(bench_close.iloc[-1] / bench_close.iloc[0] - 1.0) * 100.0
            excess = total_return_pct - bench_ret
            bench_returns = bench_close.pct_change().dropna()
            aligned = pd.concat([daily_returns, bench_returns], axis=1, keys=["s", "b"]).dropna()
            if len(aligned) > 1 and aligned["b"].var() > 0:
                beta = float(aligned["s"].cov(aligned["b"]) / aligned["b"].var())
                alpha = float((aligned["s"].mean() - beta * aligned["b"].mean()) * 252 * 100.0)
            bench_sym = benchmark_symbol
    return BacktestReport(symbol, strategy_name, round(initial_capital, 2), round(final_equity, 2), round(total_return_pct, 2), round(sharpe, 2), round(max_dd, 2), trades, bench_sym, None if bench_ret is None else round(bench_ret, 2), None if excess is None else round(excess, 2), None if beta is None else round(beta, 3), None if alpha is None else round(alpha, 2))


def run_evidence(
    cfg: HybridSMARSIConfig,
    *,
    data: dict[str, pd.DataFrame] | None = None,
    use_cache: bool = False,
    fetcher: AlpacaDataDownloader | None = None,
) -> dict[str, object]:
    cfg.validate()
    start, end = cfg.window_bounds()
    source = data or load_window_data(cfg, [cfg.symbol, cfg.benchmark_symbol], use_cache=use_cache, fetcher=fetcher)
    symbol = cfg.symbol.strip().upper()
    benchmark_symbol = cfg.benchmark_symbol.strip().upper()
    bars = source.get(symbol)
    if bars is None or bars.empty:
        raise RuntimeError(f"No {symbol} bars found between {start.date()} and {end.date()}.")
    bars = slice_window(bars, start, end)
    benchmark = source.get(benchmark_symbol)
    if benchmark is not None:
        benchmark = slice_window(benchmark, start, end)
    in_sample, out_of_sample = split_oos(bars, cfg.oos_ratio)
    strategy = _make_strategy(cfg)
    full_signals = strategy.generate_signals(bars)
    signal_strategy = _SignalsFromFullHistory(full_signals, strategy.name)
    initial_target = int(full_signals.loc[in_sample.index[-1], "target_pos"]) if "target_pos" in full_signals.columns else 0
    # derive target_pos if not present
    if "target_pos" not in full_signals.columns:
        pos = 0
        targets = []
        for s in full_signals["signal"].astype(int):
            if s == 1:
                pos = 1
            elif s == -1:
                pos = 0
            targets.append(pos)
        full_signals = full_signals.copy()
        full_signals["target_pos"] = targets
        initial_target = int(full_signals.loc[in_sample.index[-1], "target_pos"])

    engine = BacktestEngine(initial_capital=cfg.initial_capital, slippage_bps=cfg.slippage_bps)
    bench_is = None if benchmark is None else benchmark.reindex(in_sample.index).ffill().bfill()
    bench_oos = None if benchmark is None else benchmark.reindex(out_of_sample.index).ffill().bfill()
    is_report = engine.run(symbol, in_sample, signal_strategy, benchmark_df=bench_is, benchmark_symbol=benchmark_symbol)
    oos_report = _run_oos_with_carry(symbol, out_of_sample, full_signals, initial_target, strategy_name=strategy.name, initial_capital=cfg.initial_capital, slippage_bps=cfg.slippage_bps, benchmark_df=bench_oos, benchmark_symbol=benchmark_symbol)
    sweep = []
    for bps in DEFAULT_BPS_LEVELS:
        sweep.append((bps, _run_oos_with_carry(symbol, out_of_sample, full_signals, initial_target, strategy_name=strategy.name, initial_capital=cfg.initial_capital, slippage_bps=bps, benchmark_df=bench_oos, benchmark_symbol=benchmark_symbol)))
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


def _metric_lines(report: BacktestReport) -> list[str]:
    lines = [
        f"Return: {report.total_return_pct:+.2f}%",
        f"Final equity: ${report.final_equity:,.2f}",
        f"Sharpe: {report.sharpe_ratio:.2f}",
        f"Max drawdown: {report.max_drawdown_pct:.2f}%",
        f"Trades: {report.total_trades}",
    ]
    if report.benchmark_return_pct is not None:
        lines.extend([
            f"Benchmark ({report.benchmark_symbol}): {report.benchmark_return_pct:+.2f}%",
            f"Excess return: {report.excess_return_pct:+.2f}%",
            f"Beta: {report.beta}",
            f"Annualized alpha: {report.alpha_annual_pct:+.2f}%",
        ])
    return lines


def format_report(report: BacktestReport, cfg: HybridSMARSIConfig) -> str:
    lines = [
        f"=== hybrid_sma_rsi backtest: {cfg.symbol} ===",
        f"Window: {cfg.start_date} -> {cfg.end_date}",
        f"Params: SMA fast/slow={cfg.fast_window}/{cfg.slow_window}, RSI period={cfg.rsi_period}, buy<{cfg.rsi_buy}, sell-cross<{cfg.rsi_sell}",
        f"Capital: ${report.initial_capital:,.2f} | Slippage: {cfg.slippage_bps:g} bps",
        "",
    ]
    lines.extend(_metric_lines(report))
    return "\n".join(lines)


def format_evidence(result: dict[str, object], cfg: HybridSMARSIConfig) -> str:
    lines = [
        f"=== hybrid_sma_rsi evidence: {cfg.symbol} ===",
        f"Window: {cfg.start_date} -> {cfg.end_date}",
        f"Params: SMA {cfg.fast_window}/{cfg.slow_window}, RSI {cfg.rsi_period} buy<{cfg.rsi_buy} sell-cross<{cfg.rsi_sell}",
        f"OOS ratio: {cfg.oos_ratio:.0%} | split: {pd.Timestamp(result['split_date']).date()} | IS bars: {result['in_sample_bars']} | OOS bars: {result['out_of_sample_bars']}",
        "OOS inherits " + ("LONG" if result["initial_target_pos"] == 1 else "CASH") + " at split open; prior bars used only for indicator warmup.",
        "",
        "In-sample:",
    ]
    lines.extend(f"  {l}" for l in _metric_lines(result["in_sample"]))
    lines.extend(["", "Out-of-sample:"])
    lines.extend(f"  {l}" for l in _metric_lines(result["out_of_sample"]))
    lines.extend(["", "OOS slippage sweep:"])
    for bps, report in result["slippage_sweep"]:
        lines.append(f"  {bps:g} bps: {report.total_return_pct:+.2f}% return | {report.max_drawdown_pct:.2f}% max DD | {report.total_trades} trades")
    return "\n".join(lines)
