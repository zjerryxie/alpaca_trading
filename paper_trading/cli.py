"""Paper trading block CLI (Block 1): forward-looking paper execution + report.

Examples:
    python -m paper_trading.cli --strategy strategy_1 --symbol XLK --dollars 1000
    python -m paper_trading.cli --strategy sma --symbols AAPL MSFT SPY --dollars 1000
    python -m paper_trading.cli --strategy sma --symbols AAPL --compare-ibkr ibkr_fills.csv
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
from paper_trading.runner import run_sma_paper, run_strategy1_paper

DEFAULT_SYMBOLS = ("AAPL", "MSFT", "SPY")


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
        slippage_bps=args.slippage_bps,
        oos_ratio=args.oos_ratio,
        walk_forward_folds=args.folds,
        max_order_dollar_value=args.dollars,
    )
    cfg.validate()
    return cfg


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Paper trading block: forward-looking execution with performance reports"
    )
    parser.add_argument(
        "--strategy",
        choices=["sma", "strategy_1"],
        default="sma",
        help="Promoted strategy to run in paper mode",
    )
    parser.add_argument("--symbols", nargs="+", default=None)
    parser.add_argument("--symbol", default="TECL", help="Single symbol for strategy_1")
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
    parser.add_argument("--dollars", type=float, default=1000.0, help="Target/max dollars per paper buy")
    parser.add_argument("--slippage-bps", type=float, default=5.0)
    parser.add_argument("--oos-ratio", type=float, default=settings.oos_split_ratio)
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument("--use-cache", action="store_true", help="strategy_1 only: reuse cached bars")
    parser.add_argument(
        "--compare-ibkr",
        default=None,
        help="sma only: path to an IBKR fills CSV to diff against Alpaca paper fills",
    )
    parser.add_argument("--report-dir", default=None, help="Override reports/paper_trading output root")
    parser.add_argument("--no-report", action="store_true", help="Print only; do not write report files")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        settings.validate()
        if args.strategy == "strategy_1":
            cfg = _strategy1_config(args)
            output = run_strategy1_paper(
                cfg,
                order_dollars=args.dollars,
                use_cache=args.use_cache,
            )
            report_name = "strategy_1"
        else:
            symbols = list(
                resolve_symbols(
                    universe=args.universe,
                    symbols=args.symbols,
                    default=DEFAULT_SYMBOLS,
                )
            )
            fast = args.fast if args.fast is not None else 20
            slow = args.slow if args.slow is not None else 50
            output = run_sma_paper(
                symbols,
                fast=fast,
                slow=slow,
                order_dollars=args.dollars,
                compare_ibkr=args.compare_ibkr,
            )
            report_name = "sma"
        if args.universe:
            output.payload["universe"] = args.universe
    except (ValueError, RuntimeError) as exc:
        print(f"Error: {exc}")
        raise SystemExit(1) from exc

    print()
    print(output.body)
    if not args.no_report:
        artifact = write_report(
            "paper_trading", report_name, output, report_dir=args.report_dir
        )
        print(f"\nReport written: {artifact.markdown_path}")
        print(f"Structured data: {artifact.json_path}")


if __name__ == "__main__":
    main()
