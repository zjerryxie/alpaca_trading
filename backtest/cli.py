"""Backtest block CLI (Block 2): historical-data performance reports.

Examples:
    python -m backtest.cli --mode sma --symbols AAPL MSFT SPY
    python -m backtest.cli --mode evidence --symbols AAPL MSFT
    python -m backtest.cli --mode portfolio --symbols AAPL MSFT NVDA
    python -m backtest.cli --mode strategy1 --symbol TECL --use-cache
    python -m backtest.cli --mode strategy1-evidence --symbol XLK
    python -m backtest.cli --mode strategy1-validate --symbol XLK --folds 5
    python -m backtest.cli --mode strategy1-research --symbol XLK --use-cache
    python -m backtest.cli --mode buy-with-stop-loss --symbol MU --universe Stock_universe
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
from core.universes import DEFAULT_UNIVERSE, ensure_symbol_in_universe, resolve_symbols
from backtest.buy_with_stop_loss import (
    DEFAULT_ATR_WINDOW,
    DEFAULT_BENCHMARK,
    DEFAULT_K,
    DEFAULT_LIMIT_OFFSET_SIGMA,
    DEFAULT_RESET_K,
    DEFAULT_ROTATION_DAYS,
    DEFAULT_SIGMA_WINDOW,
    DEFAULT_SYMBOL,
    BuyWithStopLossConfig,
)
from backtest.runner import (
    run_buy_with_stop_loss_workflow,
    run_evidence_mode,
    run_portfolio,
    run_sma_backtest,
    run_strategy1_workflow,
)


STOP_LOSS_MODE = "buy-with-stop-loss"
STOP_LOSS_UNIVERSE = "Stock_universe"
STRATEGY1_MODES = {
    "strategy1": "backtest",
    "strategy1-evidence": "evidence",
    "strategy1-validate": "validate",
    "strategy1-research": "research",
}


def _strategy1_config(args: argparse.Namespace) -> Strategy1Config:
    symbol = ensure_symbol_in_universe(args.symbol or "TECL", args.universe or DEFAULT_UNIVERSE)
    cfg = Strategy1Config(
        symbol=symbol,
        benchmark_symbol=args.benchmark,
        fast_window=args.fast if args.fast is not None else FAST_WINDOW_2_WEEKS,
        slow_window=args.slow if args.slow is not None else SLOW_WINDOW_3_MONTHS,
        start_date=args.start or "2018-01-01",
        end_date=args.end or "2026-12-18",
        initial_capital=args.capital if args.capital is not None else 10_000.0,
        slippage_bps=args.slippage_bps if args.slippage_bps is not None else 5.0,
        oos_ratio=args.oos_ratio,
        walk_forward_folds=args.folds,
    )
    cfg.validate()
    return cfg


def _buy_with_stop_loss_config(args: argparse.Namespace) -> BuyWithStopLossConfig:
    universe = args.universe or STOP_LOSS_UNIVERSE
    symbol = ensure_symbol_in_universe(args.symbol or DEFAULT_SYMBOL, universe)
    cfg = BuyWithStopLossConfig(
        symbol=symbol,
        benchmark_symbol=args.benchmark or DEFAULT_BENCHMARK,
        start_date=args.start or "2026-07-29",
        end_date=args.end or "2026-11-09",
        entry_at=args.entry_at or "close",
        initial_capital=args.capital if args.capital is not None else 100_000.0,
        k=args.k if args.k is not None else DEFAULT_K,
        reset_k=args.reset_k if args.reset_k is not None else DEFAULT_RESET_K,
        sigma_window=args.sigma_window if args.sigma_window is not None else DEFAULT_SIGMA_WINDOW,
        atr_window=args.atr_window if args.atr_window is not None else DEFAULT_ATR_WINDOW,
        limit_offset_sigma=(
            args.limit_offset_sigma
            if args.limit_offset_sigma is not None
            else DEFAULT_LIMIT_OFFSET_SIGMA
        ),
        rotation_days=(
            args.rotation_days if args.rotation_days is not None else DEFAULT_ROTATION_DAYS
        ),
        slippage_bps=args.slippage_bps if args.slippage_bps is not None else 0.0,
    )
    cfg.validate()
    return cfg


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Backtest block: historical data driven process with performance reports"
    )
    parser.add_argument(
        "--mode",
        choices=["sma", "evidence", "portfolio", *STRATEGY1_MODES, STOP_LOSS_MODE],
        default="sma",
    )
    parser.add_argument("--symbols", nargs="+", default=None)
    parser.add_argument(
        "--symbol",
        default=None,
        help="Single symbol for strategy1 / buy-with-stop-loss modes",
    )
    parser.add_argument(
        "--universe",
        default=None,
        help=(
            f"Shared universe symbol scope (default: {DEFAULT_UNIVERSE}; "
            f"{STOP_LOSS_UNIVERSE} for {STOP_LOSS_MODE})"
        ),
    )
    parser.add_argument("--benchmark", default=settings.benchmark_symbol)
    parser.add_argument("--fast", type=int, default=None)
    parser.add_argument("--slow", type=int, default=None)
    parser.add_argument("--start", default=None)
    parser.add_argument("--end", default=None)
    parser.add_argument(
        "--capital",
        type=float,
        default=None,
        help=(
            "Initial capital (default: 10000 for other modes; "
            "100000 for buy-with-stop-loss)"
        ),
    )
    parser.add_argument(
        "--slippage-bps",
        type=float,
        default=None,
        help="Cost in bps (default: 5 for strategy1; 0 for buy-with-stop-loss)",
    )
    parser.add_argument("--oos-ratio", type=float, default=settings.oos_split_ratio)
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument("--lookback", type=int, default=126)
    parser.add_argument("--top-n", type=int, default=3)
    parser.add_argument("--rebalance-every", type=int, default=5)
    parser.add_argument("--use-bil", action="store_true")
    parser.add_argument("--use-cache", action="store_true", help="Reuse cached Parquet bars")
    parser.add_argument(
        "--entry-at",
        choices=["open", "close"],
        default=None,
        help="Entry timing for buy-with-stop-loss (default: close)",
    )
    parser.add_argument("--k", type=float, default=None, help="Stop sigma multiple (default: 5)")
    parser.add_argument("--reset-k", type=float, default=None, help="Daily-reset ATR multiple (default: 3)")
    parser.add_argument("--sigma-window", type=int, default=None, help="Sigma lookback bars (default: 42)")
    parser.add_argument("--atr-window", type=int, default=None, help="ATR lookback bars (default: 14)")
    parser.add_argument(
        "--limit-offset-sigma",
        type=float,
        default=None,
        help="Limit offset in sigma below stop (default: 0.5)",
    )
    parser.add_argument(
        "--rotation-days",
        type=int,
        default=None,
        help="Rotation window in trading sessions (default: 14)",
    )
    parser.add_argument("--report-dir", default=None, help="Override reports/backtest output root")
    parser.add_argument("--no-report", action="store_true", help="Print only; do not write report files")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        if args.mode == STOP_LOSS_MODE:
            cfg = _buy_with_stop_loss_config(args)
            output = run_buy_with_stop_loss_workflow(cfg, use_cache=args.use_cache)
            output.payload["universe"] = args.universe or STOP_LOSS_UNIVERSE
        elif args.mode in STRATEGY1_MODES:
            cfg = _strategy1_config(args)
            output = run_strategy1_workflow(
                cfg, STRATEGY1_MODES[args.mode], use_cache=args.use_cache
            )
        elif args.mode == "sma":
            symbols = list(
                resolve_symbols(
                    universe=args.universe,
                    symbols=args.symbols,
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
        if "universe" not in output.payload:
            if args.universe:
                output.payload["universe"] = args.universe
            elif not args.symbols:
                output.payload["universe"] = DEFAULT_UNIVERSE
    except (ValueError, RuntimeError) as exc:
        print(f"Error: {exc}")
        print(
            "If data is missing, add paper Alpaca keys to .env or use --use-cache; "
            "otherwise correct the error above."
        )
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
