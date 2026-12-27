"""CLI entrypoint for the isolated Multi-Timeframe Daily Trend + 4H RSI Pullback profile.

Examples:
    python -m research.strategies.mtf_rsi_pullback.cli --mode check-alignment --symbols SPY QQQ
    python -m research.strategies.mtf_rsi_pullback.cli --mode scan
    python -m research.strategies.mtf_rsi_pullback.cli --mode backtest --use-cache
    python -m research.strategies.mtf_rsi_pullback.cli --mode evidence --use-cache
    python -m research.strategies.mtf_rsi_pullback.cli --mode paper --dollars 1000
"""

from __future__ import annotations

import argparse
from dataclasses import replace

from research.strategies.mtf_rsi_pullback.backtest import MTFBacktestEngine, run_mtf_evidence
from research.strategies.mtf_rsi_pullback.config import (
    LEGACY_DEFAULT_UNIVERSE,
    STARTER_UNIVERSE,
    MTFRSIPullbackConfig,
)
from research.strategies.mtf_rsi_pullback.data import SIPDataClient, inspect_4h_alignment
from research.strategies.mtf_rsi_pullback.execution import MTFBracketExecutor
from research.strategies.mtf_rsi_pullback.strategy import MTFRSIPullbackStrategy
from core.universes import (
    DEFAULT_UNIVERSE as SHARED_DEFAULT_UNIVERSE,
    available_universes,
    load_universe_symbols,
)


def _shared_universe_choices() -> tuple[str, ...]:
    return tuple(
        name for name in available_universes() if name not in {"legacy", "starter"}
    )


def _build_config(args: argparse.Namespace) -> MTFRSIPullbackConfig:
    if args.symbols:
        symbols = tuple(s.strip().upper() for s in args.symbols if s.strip())
    elif args.universe == "starter":
        symbols = STARTER_UNIVERSE
    elif args.universe == "legacy":
        symbols = LEGACY_DEFAULT_UNIVERSE
    else:
        symbols = load_universe_symbols(args.universe)

    cfg = MTFRSIPullbackConfig(
        symbols=symbols,
        feed=args.feed,
        adjustment=args.adjustment,
        rsi_entry_threshold=args.rsi_entry,
        rsi_exit_threshold=args.rsi_exit,
        atr_stop_multiplier=args.atr_stop,
        max_concurrent_positions=args.max_positions,
        oos_split_ratio=args.oos_ratio,
        benchmark_symbol=args.benchmark.upper(),
    )
    cfg.validate()
    return cfg


def cmd_check_alignment(cfg: MTFRSIPullbackConfig) -> None:
    client = SIPDataClient(cfg)
    _, four_hr, trimmed = client.fetch_mtf_bundle(
        cfg.symbols[:3], use_cache=False, save_parquet=False
    )
    print(f"\n=== 4-Hour Bar Alignment Check (feed={cfg.feed}, adj={cfg.adjustment}) ===")
    for sym, df in four_hr.items():
        info = inspect_4h_alignment(df)
        print(
            f"  {sym:6s} | bars={info['bars']} | dropped_forming={trimmed.get(sym, False)} | "
            f"UTC hours={info['utc_hours']} | ET hours={info['et_hours']} | "
            f"latest close ET={info.get('latest_bar_close_et')}"
        )


def cmd_scan(cfg: MTFRSIPullbackConfig, use_cache: bool) -> None:
    client = SIPDataClient(cfg)
    daily, four_hr, trimmed = client.fetch_mtf_bundle(use_cache=use_cache, save_parquet=True)
    strategy = MTFRSIPullbackStrategy(cfg)
    signals = strategy.scan_universe(daily, four_hr)

    dropped_count = sum(1 for v in trimmed.values() if v)
    print(f"\n=== MTF Scanner ({strategy.name}, universe={len(cfg.symbols)}, feed={cfg.feed}) ===")
    if dropped_count:
        print(f"  Excluded forming 4H bar on {dropped_count} symbol(s) for closed-bar safety.")

    buys = [s for s in signals if s.signal == 1]
    exits = [s for s in signals if s.signal == -1]
    print(f"  Actionable BUY entries: {len(buys)} | RSI exits: {len(exits)} | Scanned: {len(signals)}")

    for s in buys:
        print(
            f"  [BUY ] {s.symbol:6s} @ ${s.close_price:7.2f} | RSI4H {s.prev_rsi_4h:4.1f}->{s.rsi_4h:4.1f} | "
            f"ATR14=${s.atr_14:.2f} | SL=${s.stop_loss_price} | TP=${s.take_profit_price}"
        )
    for s in exits:
        print(
            f"  [SELL] {s.symbol:6s} @ ${s.close_price:7.2f} | RSI4H {s.prev_rsi_4h:4.1f}->{s.rsi_4h:4.1f} | "
            f"{s.reason}"
        )


def cmd_backtest(cfg: MTFRSIPullbackConfig, use_cache: bool, initial_capital: float) -> None:
    client = SIPDataClient(cfg)
    daily, four_hr, _ = client.fetch_mtf_bundle(use_cache=use_cache, save_parquet=True)
    bench_df = daily.get(cfg.benchmark_symbol)
    if bench_df is None:
        bench_map = client.load_or_fetch_bars(
            [cfg.benchmark_symbol], "1Day", cfg.daily_lookback_days, use_cache=use_cache
        )
        bench_df = bench_map.get(cfg.benchmark_symbol)

    engine = MTFBacktestEngine(cfg, initial_capital=initial_capital)
    rep = engine.run_portfolio(
        daily, four_hr, benchmark_df=bench_df, benchmark_symbol=cfg.benchmark_symbol
    )
    print(f"\n=== MTF Portfolio Backtest ({rep.strategy}) ===")
    print(
        f"  Return: {rep.total_return_pct:+.2f}% | Final: ${rep.final_equity:,.2f} | "
        f"Sharpe: {rep.sharpe_ratio:5.2f} | MaxDD: {rep.max_drawdown_pct:6.2f}% | "
        f"Trades: {rep.total_trades} | WinRate: {rep.win_rate_pct:.1f}% | PF: {rep.profit_factor}"
    )
    if rep.benchmark_return_pct is not None:
        print(
            f"  vs {rep.benchmark_symbol}: {rep.benchmark_return_pct:+.2f}% | "
            f"Excess: {rep.excess_return_pct:+.2f}%"
        )


def cmd_evidence(cfg: MTFRSIPullbackConfig, use_cache: bool, initial_capital: float) -> None:
    client = SIPDataClient(cfg)
    daily, four_hr, _ = client.fetch_mtf_bundle(use_cache=use_cache, save_parquet=True)
    bench_df = daily.get(cfg.benchmark_symbol)
    if bench_df is None:
        bench_map = client.load_or_fetch_bars(
            [cfg.benchmark_symbol], "1Day", cfg.daily_lookback_days, use_cache=use_cache
        )
        bench_df = bench_map.get(cfg.benchmark_symbol)

    ev = run_mtf_evidence(
        daily, four_hr, cfg=cfg, initial_capital=initial_capital, benchmark_df=bench_df
    )
    is_rep = ev["in_sample"]
    oos_rep = ev["out_of_sample"]
    print(f"\n=== MTF Evidence Report (split={ev['split_timestamp']}, OOS={cfg.oos_split_ratio:.0%}) ===")
    print(
        f"  IS ({ev['in_sample_bars']} bars): Return {is_rep.total_return_pct:+.2f}% | "
        f"Sharpe {is_rep.sharpe_ratio:5.2f} | Trades {is_rep.total_trades}"
    )
    print(
        f"  OOS({ev['out_of_sample_bars']} bars): Return {oos_rep.total_return_pct:+.2f}% | "
        f"Sharpe {oos_rep.sharpe_ratio:5.2f} | MaxDD {oos_rep.max_drawdown_pct:6.2f}% | "
        f"Trades {oos_rep.total_trades}"
    )
    if oos_rep.benchmark_return_pct is not None:
        print(
            f"  OOS vs {oos_rep.benchmark_symbol}: {oos_rep.benchmark_return_pct:+.2f}% | "
            f"Excess: {oos_rep.excess_return_pct:+.2f}%"
        )
    print("  OOS Slippage Sweep:")
    for bps, rep in ev["slippage_sweep"]:
        print(
            f"    {bps:5.1f} bps -> Return {rep.total_return_pct:+6.2f}% | "
            f"Sharpe {rep.sharpe_ratio:5.2f} | MaxDD {rep.max_drawdown_pct:6.2f}%"
        )


def cmd_paper(cfg: MTFRSIPullbackConfig, order_dollars: float) -> None:
    # Always fetch fresh closed bars before placing paper orders.
    fresh_cfg = replace(cfg, drop_incomplete_bar=True)
    client = SIPDataClient(fresh_cfg)
    daily, four_hr, _ = client.fetch_mtf_bundle(use_cache=False, save_parquet=True)
    strategy = MTFRSIPullbackStrategy(fresh_cfg)
    signals = strategy.scan_universe(daily, four_hr)

    executor = MTFBracketExecutor(fresh_cfg)
    print(f"\n=== MTF Paper Execution ({strategy.name}) ===")
    print("  Account:", executor.broker.get_account_summary())
    print("  Market Open?:", executor.broker.is_market_open())

    decisions = executor.execute_signals(signals, order_dollars=order_dollars)
    if not decisions:
        print("  No actionable BUY or SELL signals on the latest closed 4H bar.")
    for d in decisions:
        print(f"  [{d.action.upper():17s}] {d.symbol:6s} | {d.reason}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Multi-Timeframe Daily Trend + 4-Hour RSI Pullback Profile CLI"
    )
    parser.add_argument(
        "--mode",
        choices=["scan", "backtest", "evidence", "paper", "check-alignment"],
        default="scan",
    )
    parser.add_argument(
        "--universe",
        choices=["legacy", "starter", *_shared_universe_choices()],
        default=SHARED_DEFAULT_UNIVERSE,
        help=f"Scope for research: shared default ({SHARED_DEFAULT_UNIVERSE}), legacy, starter, or another shared universe",
    )
    parser.add_argument("--symbols", nargs="+", default=None, help="Override universe symbols")
    parser.add_argument("--feed", choices=["sip", "iex", "delayed_sip"], default="sip")
    parser.add_argument("--adjustment", choices=["all", "split", "dividend", "raw"], default="all")
    parser.add_argument("--rsi-entry", type=float, default=35.0)
    parser.add_argument("--rsi-exit", type=float, default=68.0)
    parser.add_argument("--atr-stop", type=float, default=2.0)
    parser.add_argument("--max-positions", type=int, default=5)
    parser.add_argument("--dollars", type=float, default=1000.0, help="Target dollars per bracket buy")
    parser.add_argument("--capital", type=float, default=25_000.0, help="Backtest starting capital")
    parser.add_argument("--benchmark", default="SPY")
    parser.add_argument("--oos-ratio", type=float, default=0.30)
    parser.add_argument("--use-cache", action="store_true", help="Reuse cached Parquet bars if present")
    args = parser.parse_args()

    cfg = _build_config(args)
    if args.mode == "check-alignment":
        cmd_check_alignment(cfg)
    elif args.mode == "scan":
        cmd_scan(cfg, use_cache=args.use_cache)
    elif args.mode == "backtest":
        cmd_backtest(cfg, use_cache=args.use_cache, initial_capital=args.capital)
    elif args.mode == "evidence":
        cmd_evidence(cfg, use_cache=args.use_cache, initial_capital=args.capital)
    else:
        cmd_paper(cfg, order_dollars=args.dollars)


if __name__ == "__main__":
    main()
