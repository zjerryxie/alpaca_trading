"""Backtest/evidence for adaptive regime strategy (weight-based)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

from backtest.engine import BacktestReport
from backtest.evidence import DEFAULT_BPS_LEVELS, split_oos
from core.data import AlpacaDataDownloader
from research.strategies.adaptive_trading.config import AdaptiveConfig
from research.strategies.adaptive_trading.strategy import generate_target_weights


@dataclass
class WeightBacktestResult:
    report: BacktestReport
    frame: pd.DataFrame


def cache_path(cfg: AdaptiveConfig, symbol: str) -> Path:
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


def load_window_data(cfg: AdaptiveConfig, symbols: Iterable[str], *, use_cache=False, save_parquet=True, fetcher=None):
    cfg.validate()
    clean = sorted({s.strip().upper() for s in symbols if s and s.strip()})
    if not clean:
        raise ValueError("At least one symbol is required.")
    start, end = cfg.window_bounds()
    out = {}
    missing = []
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


def _weights_for(cfg: AdaptiveConfig, df: pd.DataFrame) -> pd.DataFrame:
    return generate_target_weights(
        df,
        regime_fast_window=cfg.regime_fast_window,
        regime_slow_window=cfg.regime_slow_window,
        regime_slope_lookback=cfg.regime_slope_lookback,
        regime_slope_threshold=cfg.regime_slope_threshold,
        mean_window=cfg.mean_window,
        band_std_mult=cfg.band_std_mult,
        base_stock_pct=cfg.base_stock_pct,
        tilt_pct=cfg.tilt_pct,
        trend_fast_window=cfg.trend_fast_window,
        trend_slow_window=cfg.trend_slow_window,
        rsi_period=cfg.rsi_period,
        rsi_buy=cfg.rsi_buy,
        rsi_sell=cfg.rsi_sell,
    )


def _run_weight_backtest(symbol, df, target_weight, *, strategy_name, initial_capital, slippage_bps, benchmark_df=None, benchmark_symbol=None, initial_weight=0.0):
    slippage_rate = slippage_bps / 10_000.0
    cash = float(initial_capital)
    shares = 0.0
    trades = 0
    idx = df.index
    # initial carry at first open
    if initial_weight > 0:
        open_price = float(df["open"].iloc[0]) * (1.0 + slippage_rate)
        desired_shares = (cash * float(initial_weight)) / open_price
        if desired_shares > 0:
            cash -= desired_shares * open_price
            shares = desired_shares
            trades += 1

    equity_curve = []
    for pos, (_, row) in enumerate(df.iterrows()):
        if pos > 0:
            w = float(target_weight.loc[idx[pos - 1]])
            open_price = float(row["open"])
            equity_before = cash + shares * open_price
            desired_shares = (equity_before * w) / (open_price * (1.0 + slippage_rate)) if w > 0 else 0.0
            delta = desired_shares - shares
            if abs(delta) * open_price > 1.0:  # ignore tiny dust
                if delta > 0:
                    fill = open_price * (1.0 + slippage_rate)
                    buy_shares = min(delta, cash / fill) if fill > 0 else 0.0
                    cash -= buy_shares * fill
                    shares += buy_shares
                    trades += 1
                else:
                    fill = open_price * (1.0 - slippage_rate)
                    sell_shares = min(-delta, shares)
                    cash += sell_shares * fill
                    shares -= sell_shares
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
    report = BacktestReport(symbol, strategy_name, round(initial_capital, 2), round(final_equity, 2), round(total_return_pct, 2), round(sharpe, 2), round(max_dd, 2), trades, bench_sym, None if bench_ret is None else round(bench_ret, 2), None if excess is None else round(excess, 2), None if beta is None else round(beta, 3), None if alpha is None else round(alpha, 2))
    return report


def run_backtest(cfg: AdaptiveConfig, *, data=None, use_cache=False, fetcher=None):
    cfg.validate()
    start, end = cfg.window_bounds()
    source = data or load_window_data(cfg, [cfg.symbol, cfg.benchmark_symbol], use_cache=use_cache, fetcher=fetcher)
    symbol = cfg.symbol.strip().upper()
    benchmark_symbol = cfg.benchmark_symbol.strip().upper()
    bars = slice_window(source[symbol], start, end)
    benchmark = source.get(benchmark_symbol)
    benchmark = None if benchmark is None else slice_window(benchmark, start, end)
    frame = _weights_for(cfg, bars)
    report = _run_weight_backtest(symbol, bars, frame["target_weight"], strategy_name="ADAPTIVE_REGIME", initial_capital=cfg.initial_capital, slippage_bps=cfg.slippage_bps, benchmark_df=benchmark, benchmark_symbol=benchmark_symbol)
    return WeightBacktestResult(report=report, frame=frame)


def run_evidence(cfg: AdaptiveConfig, *, data=None, use_cache=False, fetcher=None):
    cfg.validate()
    start, end = cfg.window_bounds()
    source = data or load_window_data(cfg, [cfg.symbol, cfg.benchmark_symbol], use_cache=use_cache, fetcher=fetcher)
    symbol = cfg.symbol.strip().upper()
    benchmark_symbol = cfg.benchmark_symbol.strip().upper()
    bars = slice_window(source[symbol], start, end)
    benchmark = source.get(benchmark_symbol)
    benchmark = None if benchmark is None else slice_window(benchmark, start, end)
    in_sample, out_of_sample = split_oos(bars, cfg.oos_ratio)
    full = _weights_for(cfg, bars)
    initial_weight = float(full.loc[in_sample.index[-1], "target_weight"])
    bench_is = None if benchmark is None else benchmark.reindex(in_sample.index).ffill().bfill()
    bench_oos = None if benchmark is None else benchmark.reindex(out_of_sample.index).ffill().bfill()
    is_report = _run_weight_backtest(symbol, in_sample, full["target_weight"], strategy_name="ADAPTIVE_REGIME", initial_capital=cfg.initial_capital, slippage_bps=cfg.slippage_bps, benchmark_df=bench_is, benchmark_symbol=benchmark_symbol)
    oos_report = _run_weight_backtest(symbol, out_of_sample, full["target_weight"], strategy_name="ADAPTIVE_REGIME", initial_capital=cfg.initial_capital, slippage_bps=cfg.slippage_bps, benchmark_df=bench_oos, benchmark_symbol=benchmark_symbol, initial_weight=initial_weight)
    sweep = []
    for bps in DEFAULT_BPS_LEVELS:
        sweep.append((bps, _run_weight_backtest(symbol, out_of_sample, full["target_weight"], strategy_name="ADAPTIVE_REGIME", initial_capital=cfg.initial_capital, slippage_bps=bps, benchmark_df=bench_oos, benchmark_symbol=benchmark_symbol, initial_weight=initial_weight)))
    regime_counts = full.loc[out_of_sample.index, "regime"].value_counts().to_dict()
    return {"in_sample": is_report, "out_of_sample": oos_report, "slippage_sweep": sweep, "oos_ratio": cfg.oos_ratio, "in_sample_bars": len(in_sample), "out_of_sample_bars": len(out_of_sample), "split_date": out_of_sample.index[0], "initial_target_weight": initial_weight, "oos_regimes": regime_counts, "symbol": symbol}


def _metric_lines(r: BacktestReport):
    lines = [f"Return: {r.total_return_pct:+.2f}%", f"Final equity: ${r.final_equity:,.2f}", f"Sharpe: {r.sharpe_ratio:.2f}", f"Max drawdown: {r.max_drawdown_pct:.2f}%", f"Rebalance trades: {r.total_trades}"]
    if r.benchmark_return_pct is not None:
        lines += [f"Benchmark ({r.benchmark_symbol}): {r.benchmark_return_pct:+.2f}%", f"Excess return: {r.excess_return_pct:+.2f}%", f"Beta: {r.beta}", f"Annualized alpha: {r.alpha_annual_pct:+.2f}%"]
    return lines


def format_report(result: WeightBacktestResult, cfg: AdaptiveConfig):
    r = result.report
    regimes = result.frame["regime"].value_counts().to_dict()
    lines = [f"=== adaptive_trading backtest: {cfg.symbol} ===", f"Window: {cfg.start_date} -> {cfg.end_date}", f"Dispatcher: fast/slow={cfg.regime_fast_window}/{cfg.regime_slow_window}, slope lookback={cfg.regime_slope_lookback}, threshold={cfg.regime_slope_threshold:.2%}", f"Mean reversion: mean={cfg.mean_window}, band={cfg.band_std_mult} std, base={cfg.base_stock_pct:.0%}, tilt={cfg.tilt_pct:.0%}", f"Trend: SMA {cfg.trend_fast_window}/{cfg.trend_slow_window}, RSI {cfg.rsi_period} buy<{cfg.rsi_buy} sell-cross<{cfg.rsi_sell}", f"Regime bars: {regimes}", ""]
    lines.extend(_metric_lines(r))
    return "\n".join(lines)


def format_evidence(result: dict, cfg: AdaptiveConfig):
    lines = [f"=== adaptive_trading evidence: {cfg.symbol} ===", f"Window: {cfg.start_date} -> {cfg.end_date}", f"Dispatcher: fast/slow={cfg.regime_fast_window}/{cfg.regime_slow_window}, slope lookback={cfg.regime_slope_lookback}, threshold={cfg.regime_slope_threshold:.2%}", f"Mean reversion: mean={cfg.mean_window}, band={cfg.band_std_mult} std, base={cfg.base_stock_pct:.0%}, tilt={cfg.tilt_pct:.0%}", f"Trend: SMA {cfg.trend_fast_window}/{cfg.trend_slow_window}, RSI {cfg.rsi_period} buy<{cfg.rsi_buy} sell-cross<{cfg.rsi_sell}", f"OOS ratio: {cfg.oos_ratio:.0%} | split: {pd.Timestamp(result['split_date']).date()} | IS bars: {result['in_sample_bars']} | OOS bars: {result['out_of_sample_bars']}", f"OOS inherits target weight {result['initial_target_weight']:.0%} at split open. OOS regimes: {result['oos_regimes']}", "", "In-sample:"]
    lines.extend(f"  {l}" for l in _metric_lines(result["in_sample"]))
    lines += ["", "Out-of-sample:"]
    lines.extend(f"  {l}" for l in _metric_lines(result["out_of_sample"]))
    lines += ["", "OOS slippage sweep:"]
    for bps, r in result["slippage_sweep"]:
        lines.append(f"  {bps:g} bps: {r.total_return_pct:+.2f}% return | {r.max_drawdown_pct:.2f}% max DD | {r.total_trades} trades")
    return "\n".join(lines)
