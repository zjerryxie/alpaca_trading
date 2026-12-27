"""CLI for hybrid SMA+RSI backtest (no order submission).

Examples:
  python -m research.strategies.hybrid_sma_rsi.cli --mode backtest --symbol XLK --use-cache
  python -m research.strategies.hybrid_sma_rsi.cli --mode evidence --symbol TECL --use-cache
"""

from __future__ import annotations

import argparse

from research.strategies.hybrid_sma_rsi.backtest import format_evidence, format_report, load_window_data, run_backtest, run_evidence
from research.strategies.hybrid_sma_rsi.config import HybridSMARSIConfig
from core.universes import DEFAULT_UNIVERSE, ensure_symbol_in_universe


def build_config(args: argparse.Namespace) -> HybridSMARSIConfig:
    cfg = HybridSMARSIConfig(
        symbol=args.symbol,
        benchmark_symbol=args.benchmark,
        fast_window=args.fast,
        slow_window=args.slow,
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
    return cfg


def main() -> None:
    p = argparse.ArgumentParser(description="Hybrid SMA+RSI backtest (research only)")
    p.add_argument("--mode", choices=["backtest", "evidence", "check-data"], default="backtest")
    p.add_argument("--symbol", default="XLK")
    p.add_argument(
        "--universe",
        default=None,
        help=f"Validate --symbol against shared universe (default: {DEFAULT_UNIVERSE})",
    )
    p.add_argument("--benchmark", default="SPY")
    p.add_argument("--fast", type=int, default=10)
    p.add_argument("--slow", type=int, default=63)
    p.add_argument("--rsi-period", type=int, default=14)
    p.add_argument("--rsi-buy", type=float, default=40.0, help="Buy when RSI crosses up through this level in uptrend")
    p.add_argument("--rsi-sell", type=float, default=70.0, help="Sell when RSI crosses down through this level")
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

    cfg = build_config(args)
    try:
        if args.mode == "check-data":
            data = load_window_data(cfg, [cfg.symbol, cfg.benchmark_symbol], use_cache=args.use_cache)
            for sym, frame in sorted(data.items()):
                if frame.empty:
                    print(f"{sym}: 0 bars")
                else:
                    print(f"{sym}: {len(frame)} bars | {frame.index.min().date()} -> {frame.index.max().date()}")
            return
        if args.mode == "evidence":
            result = run_evidence(cfg, use_cache=args.use_cache)
            print()
            print(format_evidence(result, cfg))
            return
        report = run_backtest(cfg, use_cache=args.use_cache)
        print()
        print(format_report(report, cfg))
    except (ValueError, RuntimeError) as exc:
        print(f"Error: {exc}")
        print("If data is missing, set paper Alpaca keys in .env or use --use-cache.")
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
