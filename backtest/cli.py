"""Backtest block CLI (Block 2): historical-data performance reports.

Examples:
    python -m backtest.cli --mode sma --symbols AAPL MSFT SPY
    python -m backtest.cli --mode evidence --symbols AAPL MSFT
    python -m backtest.cli --mode portfolio --symbols AAPL MSFT NVDA
    python -m backtest.cli --mode strategy1 --symbol TECL --use-cache
    python -m backtest.cli --mode strategy1-evidence --symbol XLK
    python -m backtest.cli --mode strategy1-validate --symbol XLK --folds 5
    python -m backtest.cli --mode strategy1-research --symbol XLK --use-cache
"""

from __future__ import annotations

import argparse

from core.config import settings
from core.reporting import write_report
from core.strategy_1_config import (
    FAST_WINDOW_2_WEEKS,
    SLOW_WINDOW_3_MONTHS,
    Strategy1Config,
)
from core.universes import ensure_symbol_in_universe, resolve_symbols
from backtest.runner import (
    run_evidence_mode,
    run_portfolio,
    run_sma_backtest,
    run_strategy1_workflow,
)

DEFAULT_SYMBOLS = ("AAPL", "MSFT", "SPY")

STRATEGY1_MODES = {
    "strategy1": "backtest",
    "strategy1-evidence": "evidence",
    "strategy1-validate": "validate",
    "strategy1-research": "research",
}


def _strategy1_config(args: argparse.Namespace) -> Strategy1Config:
    symbol = (
        ensure_symbol_in_universe(args.symbol, args.universe)
        if args.universe
        else args.symbol
    )
    cfg = Strategy1Config(
        symbol=symbol,
        benchmark_symbol=args.benchmark,
        fast_window=args.fast if args.fast is not None else FAST_WINDOW_2_WEEKS,
        slow_window=args.slow if args.slow is not None else SLOW_WINDOW_3_MONTHS,
        start_date=args.start or "2018-01-01",
        end_date=args.end or "2026-12-18",
        initial_capital=args.capital,
        slippage_bps=args.slippage_bps,
        oos_ratio=args.oos_ratio,
        walk_forward_folds=args.folds,
    )
    cfg.validate()
    return cfg


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Backtest block: historical data driven process with performance reports"
    )
    parser.add_argument(
        "--mode",
        choices=["sma", "evidence", "portfolio", *STRATEGY1_MODES],
        default="sma",
    )
    parser.add_argument("--symbols", nargs="+", default=None)
    parser.add_argument("--symbol", default="TECL", help="Single symbol for strategy1 modes")
    parser.add_argument(
        "--universe",
        default=None,
        help="Use a shared universe from core/universes (e.g. ETF_universe) as the symbol scope",
    )
    parser.add_argument("--benchmark", default=settings.benchmark_symbol)
    parser.add_argument("--fast", type=int, default=None)
    parser.add_argument("--slow", type=int, default=None)
    parser.add_argument("--start", default=None)
    parser.add_argument("--end", default=None)
    parser.add_argument("--capital", type=float, default=10_000.0)
    parser.add_argument("--slippage-bps", type=float, default=5.0)
    parser.add_argument("--oos-ratio", type=float, default=settings.oos_split_ratio)
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument("--lookback", type=int, default=126)
    parser.add_argument("--top-n", type=int, default=3)
    parser.add_argument("--rebalance-every", type=int, default=5)
    parser.add_argument("--use-bil", action="store_true")
    parser.add_argument("--use-cache", action="store_true", help="Reuse cached Parquet bars")
    parser.add_argument("--report-dir", default=None, help="Override reports/backtest output root")
    parser.add_argument("--no-report", action="store_true", help="Print only; do not write report files")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        if args.mode in STRATEGY1_MODES:
            cfg = _strategy1_config(args)
            output = run_strategy1_workflow(
                cfg, STRATEGY1_MODES[args.mode], use_cache=args.use_cache
            )
        elif args.mode == "sma":
            symbols = list(
                resolve_symbols(
                    universe=args.universe,
                    symbols=args.symbols,
                    default=DEFAULT_SYMBOLS,
                )
            )
            fast = args.fast if args.fast is not None else 20
            slow = args.slow if args.slow is not None else 50
            output = run_sma_backtest(
                symbols,
                fast=fast,
                slow=slow,
                benchmark=args.benchmark,
            )
        elif args.mode == "evidence":
            symbols = list(
                resolve_symbols(
                    universe=args.universe,
                    symbols=args.symbols,
                    default=DEFAULT_SYMBOLS,
                )
            )
            fast = args.fast if args.fast is not None else 20
            slow = args.slow if args.slow is not None else 50
            output = run_evidence_mode(
                symbols,
                fast=fast,
                slow=slow,
                benchmark=args.benchmark,
                oos_ratio=args.oos_ratio,
            )
        else:
            symbols = list(
                resolve_symbols(
                    universe=args.universe,
                    symbols=args.symbols,
                    default=DEFAULT_SYMBOLS,
                )
            )
            output = run_portfolio(
                symbols,
                lookback=args.lookback,
                top_n=args.top_n,
                benchmark=args.benchmark,
                rebalance_every=args.rebalance_every,
                use_bil=args.use_bil,
            )
        if args.universe:
            output.payload["universe"] = args.universe
    except (ValueError, RuntimeError) as exc:
        print(f"Error: {exc}")
        print("Add paper Alpaca keys to .env, or use --use-cache if bars are cached.")
        raise SystemExit(1) from exc

    print()
    print(output.body)
    if not args.no_report:
        artifact = write_report(
            "backtest", args.mode, output, report_dir=args.report_dir
        )
        print(f"\nReport written: {artifact.markdown_path}")
        print(f"Structured data: {artifact.json_path}")


if __name__ == "__main__":
    main()
