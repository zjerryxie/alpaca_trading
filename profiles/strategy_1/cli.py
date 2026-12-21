"""CLI for strategy_1: TECL single-ETF SMA crossover.

Stages:
  research   - IS-only parameter search (diagnostic; do NOT tune on OOS)
  validate   - walk-forward OOS on frozen params (default validation)
  evidence   - single-split IS/OOS report on frozen params
  paper      - submit capped limit orders for the latest frozen signal
  check-data - inspect cached/fetched bars

Examples:
    python -m profiles.strategy_1.cli --mode research --symbol XLK
    python -m profiles.strategy_1.cli --mode validate --symbol XLK --folds 5
    python -m profiles.strategy_1.cli --mode paper --symbol XLK --dollars 1000
    python -m profiles.strategy_1.cli --mode evidence --symbol XLK
"""

from __future__ import annotations

import argparse

from profiles.strategy_1.backtest import (
    format_evidence_report,
    format_research_report,
    format_report,
    format_walk_forward_report,
    load_window_data,
    run_strategy_1,
    run_strategy_1_evidence,
    run_strategy_1_research,
    run_strategy_1_walk_forward,
)
from profiles.strategy_1.config import Strategy1Config
from profiles.strategy_1.execution import Strategy1PaperExecutor


def build_config(args: argparse.Namespace) -> Strategy1Config:
    cfg = Strategy1Config(
        symbol=args.symbol,
        benchmark_symbol=args.benchmark,
        fast_window=args.fast,
        slow_window=args.slow,
        start_date=args.start,
        end_date=args.end,
        initial_capital=args.capital,
        slippage_bps=args.slippage_bps,
        oos_ratio=args.oos_ratio,
        walk_forward_folds=args.folds,
        max_order_dollar_value=args.dollars,
    )
    cfg.validate()
    return cfg


def check_data(cfg: Strategy1Config, use_cache: bool) -> None:
    data = load_window_data(
        cfg,
        [cfg.symbol, cfg.benchmark_symbol],
        use_cache=use_cache,
    )
    print(f"\n=== strategy_1 data check ({cfg.start_date} -> {cfg.end_date}) ===")
    for symbol, frame in sorted(data.items()):
        if frame.empty:
            print(f"  {symbol}: 0 bars")
            continue
        print(f"  {symbol}: {len(frame)} bars | {frame.index.min().date()} -> {frame.index.max().date()}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="strategy_1: TECL single-ETF SMA crossover (research/validate/paper stages)"
    )
    parser.add_argument(
        "--mode",
        choices=["research", "validate", "walk-forward", "evidence", "backtest", "paper", "check-data"],
        default="validate",
        help="research=IS-only param search; validate/walk-forward=OOS on frozen params; paper=capped limit order",
    )
    parser.add_argument("--symbol", default="TECL")
    parser.add_argument("--benchmark", default="SPY")
    parser.add_argument("--fast", type=int, default=10, help="Frozen fast SMA in daily bars (~2 weeks)")
    parser.add_argument("--slow", type=int, default=63, help="Frozen slow SMA in daily bars (~3 months)")
    parser.add_argument("--start", default="2018-01-01")
    parser.add_argument("--end", default="2026-12-18")
    parser.add_argument("--capital", type=float, default=10_000.0)
    parser.add_argument("--slippage-bps", type=float, default=5.0)
    parser.add_argument(
        "--oos-ratio",
        type=float,
        default=0.30,
        help="Tail fraction reserved for out-of-sample testing (default: 0.30)",
    )
    parser.add_argument(
        "--folds",
        type=int,
        default=5,
        help="Number of equal expanding OOS folds in validate/walk-forward mode (default: 5)",
    )
    parser.add_argument(
        "--dollars",
        type=float,
        default=1000.0,
        help="Max dollars per paper order (also capped by global MAX_ORDER_DOLLAR_VALUE)",
    )
    parser.add_argument(
        "--use-cache",
        action="store_true",
        help="Reuse cached bars; no Alpaca keys needed if all bars are cached",
    )
    args = parser.parse_args()

    cfg = build_config(args)
    try:
        if args.mode == "check-data":
            check_data(cfg, use_cache=args.use_cache)
            return

        if args.mode == "research":
            result = run_strategy_1_research(cfg, use_cache=args.use_cache)
            print()
            print(format_research_report(result, cfg))
            return

        if args.mode == "evidence":
            result = run_strategy_1_evidence(cfg, use_cache=args.use_cache)
            print()
            print(format_evidence_report(result, cfg))
            return

        if args.mode in {"validate", "walk-forward"}:
            result = run_strategy_1_walk_forward(cfg, use_cache=args.use_cache)
            print()
            print(format_walk_forward_report(result, cfg))
            return

        if args.mode == "paper":
            executor = Strategy1PaperExecutor(cfg)
            decision = executor.run(order_dollars=args.dollars, use_cache=args.use_cache)
            print(f"\n=== strategy_1 paper execution ({cfg.symbol}, frozen {cfg.fast_window}/{cfg.slow_window}) ===")
            print(f"  target={decision.target_pos} close={decision.latest_close:.2f}")
            print(f"  action={decision.action} | {decision.reason}")
            if decision.order_result is not None:
                print(f"  order={decision.order_result}")
            return

        report = run_strategy_1(cfg, use_cache=args.use_cache)
    except (ValueError, RuntimeError) as exc:
        print(f"Error: {exc}")
        print("Add paper Alpaca keys to .env, or use --use-cache if bars are cached.")
        raise SystemExit(1) from exc

    print()
    print(format_report(report, cfg))


if __name__ == "__main__":
    main()
