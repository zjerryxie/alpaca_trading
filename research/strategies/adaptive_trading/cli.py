"""CLI for adaptive regime strategy (backtest/evidence only)."""

from __future__ import annotations

import argparse

from research.strategies.adaptive_trading.backtest import format_evidence, format_report, load_window_data, run_backtest, run_evidence
from research.strategies.adaptive_trading.config import AdaptiveConfig
from core.universes import DEFAULT_UNIVERSE, ensure_symbol_in_universe


def main() -> None:
    p = argparse.ArgumentParser(description="Adaptive regime trading backtest (research only)")
    p.add_argument("--mode", choices=["backtest", "evidence", "check-data"], default="backtest")
    p.add_argument("--symbol", default="XLK")
    p.add_argument(
        "--universe",
        default=None,
        help=f"Validate --symbol against shared universe (default: {DEFAULT_UNIVERSE})",
    )
    p.add_argument("--benchmark", default="SPY")
    p.add_argument("--regime-fast", type=int, default=20)
    p.add_argument("--regime-slow", type=int, default=63)
    p.add_argument("--regime-slope-lookback", type=int, default=10)
    p.add_argument("--regime-slope-threshold", type=float, default=0.01)
    p.add_argument("--mean-window", type=int, default=20)
    p.add_argument("--band-std", type=float, default=2.0)
    p.add_argument("--base-stock-pct", type=float, default=0.50)
    p.add_argument("--tilt-pct", type=float, default=0.30)
    p.add_argument("--trend-fast", type=int, default=10)
    p.add_argument("--trend-slow", type=int, default=63)
    p.add_argument("--rsi-period", type=int, default=14)
    p.add_argument("--rsi-buy", type=float, default=40.0)
    p.add_argument("--rsi-sell", type=float, default=70.0)
    p.add_argument("--start", default="2026-01-01")
    p.add_argument("--end", default="2026-12-18")
    p.add_argument("--capital", type=float, default=10_000.0)
    p.add_argument("--slippage-bps", type=float, default=5.0)
    p.add_argument("--oos-ratio", type=float, default=0.30)
    p.add_argument("--use-cache", action="store_true")
    args = p.parse_args()

    try:
        args.symbol = ensure_symbol_in_universe(
            args.symbol, args.universe or DEFAULT_UNIVERSE
        )
    except ValueError as exc:
        p.error(str(exc))

    cfg = AdaptiveConfig(
        symbol=args.symbol,
        benchmark_symbol=args.benchmark,
        regime_fast_window=args.regime_fast,
        regime_slow_window=args.regime_slow,
        regime_slope_lookback=args.regime_slope_lookback,
        regime_slope_threshold=args.regime_slope_threshold,
        mean_window=args.mean_window,
        band_std_mult=args.band_std,
        base_stock_pct=args.base_stock_pct,
        tilt_pct=args.tilt_pct,
        trend_fast_window=args.trend_fast,
        trend_slow_window=args.trend_slow,
        rsi_period=args.rsi_period,
        rsi_buy=args.rsi_buy,
        rsi_sell=args.rsi_sell,
        start_date=args.start,
        end_date=args.end,
        initial_capital=args.capital,
        slippage_bps=args.slippage_bps,
        oos_ratio=args.oos_ratio,
    )
    cfg.validate()
    try:
        if args.mode == "check-data":
            data = load_window_data(cfg, [cfg.symbol, cfg.benchmark_symbol], use_cache=args.use_cache)
            for sym, frame in sorted(data.items()):
                print(f"{sym}: {len(frame)} bars | {frame.index.min().date()} -> {frame.index.max().date()}")
            return
        if args.mode == "evidence":
            print()
            print(format_evidence(run_evidence(cfg, use_cache=args.use_cache), cfg))
            return
        print()
        print(format_report(run_backtest(cfg, use_cache=args.use_cache), cfg))
    except (ValueError, RuntimeError) as exc:
        print(f"Error: {exc}")
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
