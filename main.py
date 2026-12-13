import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
from alpaca.trading.enums import OrderSide

from backtest.engine import BacktestEngine
from backtest.evidence import run_evidence as compute_evidence
from backtest.portfolio_engine import PortfolioBacktestEngine
from config import settings
from data.downloader import AlpacaDataDownloader
from execution.alpaca_broker import AlpacaBroker
from execution.fill_comparison import compare_fills, fills_from_journal, load_fills_csv
from execution.order_journal import OrderJournal
from strategies.ma_crossover import MovingAverageCrossover
from strategies.portfolio import MomentumPortfolioStrategy

DATA_DIR = Path(__file__).resolve().parent / "data"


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
    """Best-effort benchmark load; returns None (with a note) if unavailable."""
    try:
        return load_or_fetch_bars(symbol)
    except Exception as exc:  # noqa: BLE001 - benchmark is optional evidence
        print(f"  (benchmark {symbol} unavailable: {exc})")
        return None


def run_backtest(symbols: list[str], fast: int, slow: int, benchmark: str = "SPY") -> None:
    strategy = MovingAverageCrossover(fast_window=fast, slow_window=slow)
    engine = BacktestEngine(initial_capital=10_000.0)
    bench_df = load_benchmark(benchmark)

    print(f"\n=== Running Backtest ({strategy.name}) ===")
    for sym in symbols:
        df = load_or_fetch_bars(sym)
        report = engine.run(
            symbol=sym, df=df, strategy=strategy, benchmark_df=bench_df, benchmark_symbol=benchmark
        )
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
        print(line)


def run_paper(
    symbols: list[str], fast: int, slow: int, order_dollars: float, compare_ibkr: str | None = None
) -> None:
    strategy = MovingAverageCrossover(fast_window=fast, slow_window=slow)
    broker = AlpacaBroker()

    print(f"\n=== Running Paper Execution Check ({strategy.name}) ===")
    print("Account:", broker.get_account_summary())
    print("Market Open Now?:", broker.is_market_open())

    for sym in symbols:
        # Always refresh latest bars before making a live/paper decision
        downloader = AlpacaDataDownloader()
        end_dt = datetime.now(timezone.utc) - timedelta(minutes=16)
        start_dt = end_dt - timedelta(days=max(slow * 3, 120))
        bars = downloader.fetch_bars([sym], start=start_dt, end=end_dt, timeframe="1Day", save_parquet=False)

        signals_df = strategy.generate_signals(bars[sym])
        latest_signal = int(signals_df["signal"].iloc[-1])
        latest_close = float(signals_df["close"].iloc[-1])

        if latest_signal == 1:
            qty = max(1, int(order_dollars // latest_close))
            print(f"[{sym}] BUY signal detected! Submitting {qty} share(s) (~${qty * latest_close:,.2f}) via limit...")
            res = broker.submit_limit_order(symbol=sym, qty=qty, side=OrderSide.BUY)
            print(f"       Order Result: {res}")
        elif latest_signal == -1:
            pos_val = broker.get_current_position_value(sym)
            if pos_val > 0:
                pos = broker.trading_client.get_open_position(sym)
                qty = float(pos.qty)
                print(f"[{sym}] SELL signal detected! Closing {qty} share(s) via limit...")
                res = broker.submit_limit_order(symbol=sym, qty=qty, side=OrderSide.SELL)
                print(f"       Order Result: {res}")
            else:
                print(f"[{sym}] SELL signal detected, but no open position to close.")
        else:
            print(f"[{sym}] HOLD (no new crossover on latest bar; close=${latest_close:.2f}).")

    print("\nReconciling journal against Alpaca order state...")
    rec = broker.reconcile()
    print(f"  Updated entries: {len(rec['updated'])} | Partial fills: {len(rec['partial_fills'])}")

    if compare_ibkr:
        _compare_alpaca_vs_ibkr(compare_ibkr)


def _compare_alpaca_vs_ibkr(csv_path: str) -> None:
    """Diff Alpaca paper fills (from the journal) against an IBKR fills CSV."""
    print(f"\n=== Alpaca vs IBKR fill comparison ({csv_path}) ===")
    journal = OrderJournal(settings.journal_path)
    alpaca_fills = fills_from_journal(journal.load())
    try:
        ibkr_fills = load_fills_csv(csv_path)
    except Exception as exc:  # noqa: BLE001 - comparison is best-effort evidence
        print(f"  Could not load IBKR CSV: {exc}")
        return
    result = compare_fills(alpaca_fills, ibkr_fills)
    for sym, m in result["symbols"].items():
        print(
            f"  {sym:6s} alpaca_vwap={m['alpaca_vwap']} ibkr_vwap={m['ibkr_vwap']} "
            f"diff={m['vwap_diff_bps']}bps qty={m['alpaca_qty']}/{m['ibkr_qty']}"
        )
    print("  Overall:", result["overall"])


def run_evidence_mode(
    symbols: list[str], fast: int, slow: int, benchmark: str, oos_ratio: float
) -> None:
    strategy = MovingAverageCrossover(fast_window=fast, slow_window=slow)
    bench_df = load_benchmark(benchmark)
    print(f"\n=== Evidence Report ({strategy.name}, OOS={oos_ratio:.0%}, bench={benchmark}) ===")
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
            print(f"  {sym}: evidence failed: {exc}")
            continue
        is_rep, oos_rep = ev["in_sample"], ev["out_of_sample"]
        print(
            f"\n  {sym} | IS({ev['in_sample_bars']} bars): {is_rep.total_return_pct:+.2f}% | "
            f"OOS({ev['out_of_sample_bars']} bars): {oos_rep.total_return_pct:+.2f}%"
        )
        if oos_rep.benchmark_return_pct is not None:
            print(
                f"        OOS vs {benchmark}: {oos_rep.benchmark_return_pct:+.2f}% | "
                f"Excess: {oos_rep.excess_return_pct:+.2f}%"
            )
        print("        Slippage sweep (OOS):")
        for bps, rep in ev["slippage_sweep"]:
            print(
                f"          {bps:5.1f} bps -> return {rep.total_return_pct:+6.2f}% | "
                f"Sharpe {rep.sharpe_ratio:5.2f} | MaxDD {rep.max_drawdown_pct:6.2f}%"
            )


def run_portfolio(
    symbols: list[str],
    lookback: int,
    top_n: int,
    benchmark: str,
    rebalance_every: int,
    use_bil: bool,
) -> None:
    data = {sym: load_or_fetch_bars(sym) for sym in symbols}
    strategy = MomentumPortfolioStrategy(
        lookback=lookback, top_n=top_n, cash_buffer_weight=settings.cash_buffer_weight
    )
    engine = PortfolioBacktestEngine(initial_capital=10_000.0, rebalance_every=rebalance_every)
    bench_df = load_benchmark(benchmark)
    report = engine.run(data, strategy, benchmark_df=bench_df, benchmark_symbol=benchmark)
    print(f"\n=== Portfolio Backtest ({strategy.name}) ===")
    print(f"  Universe: {', '.join(data)} | BIL parking active: {use_bil} (execution-layer only)")
    print(
        f"  Return: {report.total_return_pct:+.2f}% | Final: ${report.final_equity:,.2f} | "
        f"Sharpe: {report.sharpe_ratio:5.2f} | MaxDD: {report.max_drawdown_pct:6.2f}% | "
        f"Rebalances: {report.n_rebalances}"
    )
    if report.benchmark_return_pct is not None:
        print(
            f"  vs {benchmark}: {report.benchmark_return_pct:+.2f}% | "
            f"Excess: {report.excess_return_pct:+.2f}%"
        )


if __name__ == "__main__":
    settings.validate()
    parser = argparse.ArgumentParser(description="US Stock Investment Platform")
    parser.add_argument("--mode", choices=["backtest", "paper", "portfolio", "evidence"], default="backtest")
    parser.add_argument("--symbols", nargs="+", default=["AAPL", "MSFT", "SPY"])
    parser.add_argument("--fast", type=int, default=20)
    parser.add_argument("--slow", type=int, default=50)
    parser.add_argument("--dollars", type=float, default=1000.0, help="Target dollar size per paper buy")
    parser.add_argument("--benchmark", default=settings.benchmark_symbol, help="Benchmark symbol for alpha/beta")
    parser.add_argument("--oos-ratio", type=float, default=settings.oos_split_ratio, help="Out-of-sample fraction")
    parser.add_argument("--lookback", type=int, default=126, help="Momentum lookback (bars) for portfolio mode")
    parser.add_argument("--top-n", type=int, default=3, help="Number of momentum winners to hold")
    parser.add_argument("--rebalance-every", type=int, default=5, help="Rebalance cadence in bars (portfolio mode)")
    parser.add_argument("--use-bil", action="store_true", help="Park residual weight in BIL (execution layer)")
    parser.add_argument("--compare-ibkr", default=None, help="Path to an IBKR fills CSV to diff against Alpaca paper fills")
    args = parser.parse_args()

    clean_syms = [s.upper() for s in args.symbols]
    if args.mode == "backtest":
        run_backtest(clean_syms, fast=args.fast, slow=args.slow, benchmark=args.benchmark)
    elif args.mode == "paper":
        run_paper(
            clean_syms,
            fast=args.fast,
            slow=args.slow,
            order_dollars=args.dollars,
            compare_ibkr=args.compare_ibkr,
        )
    elif args.mode == "evidence":
        run_evidence_mode(
            clean_syms,
            fast=args.fast,
            slow=args.slow,
            benchmark=args.benchmark,
            oos_ratio=args.oos_ratio,
        )
    else:
        run_portfolio(
            clean_syms,
            lookback=args.lookback,
            top_n=args.top_n,
            benchmark=args.benchmark,
            rebalance_every=args.rebalance_every,
            use_bil=args.use_bil,
        )