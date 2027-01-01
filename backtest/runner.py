"""Historical-data backtest runners (Block 2).

All functions here are backward-looking: they read historical bars, run a
promoted strategy, and return a :class:`RunOutput` that the CLI prints and
persists as a performance report. Nothing in this module submits orders.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from backtest.buy_with_stop_loss import (
    BuyWithStopLossConfig,
    format_buy_with_stop_loss_report,
    run_buy_with_stop_loss,
)
from backtest.engine import BacktestEngine
from backtest.evidence import run_evidence as compute_evidence
from backtest.portfolio_engine import PortfolioBacktestEngine
from backtest.strategy_1 import (
    format_evidence_report as format_s1_evidence,
    format_report as format_s1_report,
    format_research_report as format_s1_research,
    format_walk_forward_report as format_s1_walk_forward,
    run_strategy_1,
    run_strategy_1_evidence,
    run_strategy_1_research,
    run_strategy_1_walk_forward,
)
from core.config import settings
from core.data import DATA_DIR, AlpacaDataDownloader
from core.reporting import RunOutput
from core.strategies.ma_crossover import MovingAverageCrossover
from core.strategies.portfolio import MomentumPortfolioStrategy
from core.strategy_1_config import Strategy1Config


def load_or_fetch_bars(symbol: str, timeframe: str = "1Day", lookback_days: int = 730) -> pd.DataFrame:
    """Load cached Parquet data if present, otherwise fetch from Alpaca."""
    file_path = DATA_DIR / f"{symbol}_{timeframe}.parquet"
    if file_path.exists():
        return pd.read_parquet(file_path)

    downloader = AlpacaDataDownloader()
    end_dt = datetime.now(timezone.utc) - timedelta(minutes=16)
    start_dt = end_dt - timedelta(days=lookback_days)
    fetched = downloader.fetch_bars([symbol], start=start_dt, end=end_dt, timeframe=timeframe)
    if symbol not in fetched:
        raise RuntimeError(f"Unable to fetch market data for {symbol}.")
    return fetched[symbol]


def load_benchmark(symbol: str) -> pd.DataFrame | None:
    """Best-effort benchmark load; returns None if unavailable."""
    try:
        return load_or_fetch_bars(symbol)
    except Exception as exc:  # noqa: BLE001 - benchmark is optional evidence
        print(f"  (benchmark {symbol} unavailable: {exc})")
        return None


def _report_dict(report: Any) -> dict[str, Any]:
    if hasattr(report, "__dataclass_fields__"):
        return asdict(report)
    return {"value": report}


def run_sma_backtest(
    symbols: list[str], fast: int, slow: int, benchmark: str = "SPY"
) -> RunOutput:
    strategy = MovingAverageCrossover(fast_window=fast, slow_window=slow)
    engine = BacktestEngine(initial_capital=10_000.0)
    bench_df = load_benchmark(benchmark)

    lines = [f"=== Backtest Report ({strategy.name}) ==="]
    reports: list[dict[str, Any]] = []
    for sym in symbols:
        df = load_or_fetch_bars(sym)
        report = engine.run(
            symbol=sym,
            df=df,
            strategy=strategy,
            benchmark_df=bench_df,
            benchmark_symbol=benchmark,
        )
        reports.append(_report_dict(report))
        line = (
            f"{report.symbol:5s} | Return: {report.total_return_pct:+6.2f}% | "
            f"Final: ${report.final_equity:,.2f} | Sharpe: {report.sharpe_ratio:5.2f} | "
            f"MaxDD: {report.max_drawdown_pct:6.2f}% | Trades: {report.total_trades}"
        )
        if report.benchmark_return_pct is not None:
            line += (
                f"\n        vs {benchmark}: {report.benchmark_return_pct:+.2f}% | "
                f"Excess: {report.excess_return_pct:+.2f}% | Beta: {report.beta} | "
                f"Alpha(ann): {report.alpha_annual_pct:+.2f}%"
            )
        lines.append(line)
    payload = {
        "mode": "sma",
        "strategy": strategy.name,
        "symbols": symbols,
        "fast": fast,
        "slow": slow,
        "benchmark": benchmark,
        "reports": reports,
    }
    return RunOutput(
        title=f"Backtest — {strategy.name}",
        body="\n".join(lines),
        payload=payload,
    )


def run_evidence_mode(
    symbols: list[str], fast: int, slow: int, benchmark: str, oos_ratio: float
) -> RunOutput:
    strategy = MovingAverageCrossover(fast_window=fast, slow_window=slow)
    bench_df = load_benchmark(benchmark)
    lines = [f"=== Evidence Report ({strategy.name}, OOS={oos_ratio:.0%}, bench={benchmark}) ==="]
    results: dict[str, Any] = {}
    for sym in symbols:
        df = load_or_fetch_bars(sym)
        try:
            ev = compute_evidence(
                sym,
                df,
                strategy,
                oos_ratio=oos_ratio,
                benchmark_df=bench_df,
                benchmark_symbol=benchmark,
            )
        except Exception as exc:  # noqa: BLE001 - skip symbols with too little data
            lines.append(f"  {sym}: evidence failed: {exc}")
            results[sym] = {"error": str(exc)}
            continue
        is_rep, oos_rep = ev["in_sample"], ev["out_of_sample"]
        lines.append(
            f"\n  {sym} | IS({ev['in_sample_bars']} bars): {is_rep.total_return_pct:+.2f}% | "
            f"OOS({ev['out_of_sample_bars']} bars): {oos_rep.total_return_pct:+.2f}%"
        )
        if oos_rep.benchmark_return_pct is not None:
            lines.append(
                f"        OOS vs {benchmark}: {oos_rep.benchmark_return_pct:+.2f}% | "
                f"Excess: {oos_rep.excess_return_pct:+.2f}%"
            )
        lines.append("        Slippage sweep (OOS):")
        for bps, rep in ev["slippage_sweep"]:
            lines.append(
                f"          {bps:5.1f} bps -> return {rep.total_return_pct:+6.2f}% | "
                f"Sharpe {rep.sharpe_ratio:5.2f} | MaxDD {rep.max_drawdown_pct:6.2f}%"
            )
        results[sym] = {
            "in_sample": _report_dict(is_rep),
            "out_of_sample": _report_dict(oos_rep),
            "slippage_sweep": [
                {"bps": bps, "report": _report_dict(rep)} for bps, rep in ev["slippage_sweep"]
            ],
            "in_sample_bars": ev["in_sample_bars"],
            "out_of_sample_bars": ev["out_of_sample_bars"],
        }
    return RunOutput(
        title=f"Evidence — {strategy.name}",
        body="\n".join(lines),
        payload={
            "mode": "evidence",
            "strategy": strategy.name,
            "oos_ratio": oos_ratio,
            "benchmark": benchmark,
            "results": results,
        },
    )


def run_portfolio(
    symbols: list[str],
    lookback: int,
    top_n: int,
    benchmark: str,
    rebalance_every: int,
    use_bil: bool,
) -> RunOutput:
    data = {sym: load_or_fetch_bars(sym) for sym in symbols}
    strategy = MomentumPortfolioStrategy(
        lookback=lookback, top_n=top_n, cash_buffer_weight=settings.cash_buffer_weight
    )
    engine = PortfolioBacktestEngine(initial_capital=10_000.0, rebalance_every=rebalance_every)
    bench_df = load_benchmark(benchmark)
    report = engine.run(data, strategy, benchmark_df=bench_df, benchmark_symbol=benchmark)
    lines = [
        f"=== Portfolio Backtest ({strategy.name}) ===",
        f"  Universe: {', '.join(data)} | BIL parking active: {use_bil} (execution-layer only)",
        f"  Return: {report.total_return_pct:+.2f}% | Final: ${report.final_equity:,.2f} | "
        f"Sharpe: {report.sharpe_ratio:5.2f} | MaxDD: {report.max_drawdown_pct:6.2f}% | "
        f"Rebalances: {report.n_rebalances}",
    ]
    if report.benchmark_return_pct is not None:
        lines.append(
            f"  vs {benchmark}: {report.benchmark_return_pct:+.2f}% | "
            f"Excess: {report.excess_return_pct:+.2f}%"
        )
    return RunOutput(
        title=f"Portfolio Backtest — {strategy.name}",
        body="\n".join(lines),
        payload={
            "mode": "portfolio",
            "strategy": strategy.name,
            "symbols": symbols,
            "lookback": lookback,
            "top_n": top_n,
            "rebalance_every": rebalance_every,
            "use_bil": use_bil,
            "benchmark": benchmark,
            "report": _report_dict(report),
        },
    )


# --------------------------------------------------------------------------- #
# strategy_1: promoted frozen SMA workflow
# --------------------------------------------------------------------------- #
def _strategy1_backtest_output(cfg: Strategy1Config, use_cache: bool) -> RunOutput:
    report = run_strategy_1(cfg, use_cache=use_cache)
    body = format_s1_report(report, cfg)
    return RunOutput(
        title=f"Backtest — strategy_1 {cfg.symbol}",
        body=body,
        payload={
            "mode": "strategy1",
            "symbol": cfg.symbol,
            "fast": cfg.fast_window,
            "slow": cfg.slow_window,
            "start": cfg.start_date,
            "end": cfg.end_date,
            "report": _report_dict(report),
        },
    )


def _strategy1_evidence_output(cfg: Strategy1Config, use_cache: bool) -> RunOutput:
    result = run_strategy_1_evidence(cfg, use_cache=use_cache)
    body = format_s1_evidence(result, cfg)
    payload = {
        k: (_report_dict(v) if hasattr(v, "__dataclass_fields__") else v)
        for k, v in result.items()
        if k != "slippage_sweep"
    }
    payload["slippage_sweep"] = [
        {"bps": bps, "report": _report_dict(rep)} for bps, rep in result["slippage_sweep"]
    ]
    payload["mode"] = "strategy1-evidence"
    return RunOutput(
        title=f"Evidence — strategy_1 {cfg.symbol}",
        body=body,
        payload=payload,
    )


def _strategy1_validate_output(cfg: Strategy1Config, use_cache: bool) -> RunOutput:
    result = run_strategy_1_walk_forward(cfg, use_cache=use_cache)
    body = format_s1_walk_forward(result, cfg)
    payload = {
        "mode": "strategy1-validate",
        "symbol": result["symbol"],
        "benchmark_symbol": result["benchmark_symbol"],
        "oos_ratio": result["oos_ratio"],
        "summary": result["summary"],
        "slippage_sweep": [
            {"bps": bps, "mean_return_pct": mean} for bps, mean in result["slippage_sweep"]
        ],
        "folds": [
            {
                "fold": fold.fold,
                "oos_start": str(fold.oos_start),
                "oos_end": str(fold.oos_end),
                "oos_bars": fold.oos_bars,
                "is_bars": fold.is_bars,
                "initial_target_pos": fold.initial_target_pos,
                "strategy": _report_dict(fold.strategy),
                "buy_hold": _report_dict(fold.buy_hold),
            }
            for fold in result["folds"]
        ],
    }
    return RunOutput(
        title=f"Walk-forward OOS — strategy_1 {cfg.symbol}",
        body=body,
        payload=payload,
    )


def _strategy1_research_output(cfg: Strategy1Config, use_cache: bool) -> RunOutput:
    result = run_strategy_1_research(cfg, use_cache=use_cache)
    body = format_s1_research(result, cfg)
    ranked = [
        {
            "fast_window": c.fast_window,
            "slow_window": c.slow_window,
            "score": c.score,
            "report": _report_dict(c.report),
        }
        for c in result["ranked"]
    ]
    return RunOutput(
        title=f"IS Research — strategy_1 {cfg.symbol}",
        body=body,
        payload={
            "mode": "strategy1-research",
            "symbol": result["symbol"],
            "in_sample_bars": result["in_sample_bars"],
            "out_of_sample_bars": result["out_of_sample_bars"],
            "candidates_tested": result["candidates_tested"],
            "ranked": ranked,
            "frozen_is_current_best": result["frozen_is_current_best"],
        },
    )


def run_strategy1_workflow(cfg: Strategy1Config, mode: str, *, use_cache: bool = False) -> RunOutput:
    """Dispatch one of the strategy_1 historical workflows."""
    if mode == "backtest":
        return _strategy1_backtest_output(cfg, use_cache)
    if mode == "evidence":
        return _strategy1_evidence_output(cfg, use_cache)
    if mode in {"validate", "walk-forward"}:
        return _strategy1_validate_output(cfg, use_cache)
    if mode == "research":
        return _strategy1_research_output(cfg, use_cache)
    raise ValueError(f"Unsupported strategy_1 mode: {mode!r}")


# --------------------------------------------------------------------------- #
# buy_with_stop_loss: volatility-scaled trailing stop-limit backtest
# --------------------------------------------------------------------------- #
def run_buy_with_stop_loss_workflow(
    cfg: BuyWithStopLossConfig, *, use_cache: bool = False
) -> RunOutput:
    """Run the exploratory buy-with-stop-loss backtest and wrap its report."""
    result = run_buy_with_stop_loss(cfg, use_cache=use_cache)
    body = format_buy_with_stop_loss_report(result, cfg)
    return RunOutput(
        title=f"Backtest — buy_with_stop_loss {cfg.symbol}",
        body=body,
        payload=result,
    )
