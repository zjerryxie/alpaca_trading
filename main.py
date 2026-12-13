import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pandas as pd
from alpaca.trading.enums import OrderSide

from backtest.engine import BacktestEngine
from config import settings
from data.downloader import AlpacaDataDownloader
from execution.alpaca_broker import AlpacaBroker
from strategies.ma_crossover import MovingAverageCrossover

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


def run_backtest(symbols: list[str], fast: int, slow: int) -> None:
    strategy = MovingAverageCrossover(fast_window=fast, slow_window=slow)
    engine = BacktestEngine(initial_capital=10_000.0)

    print(f"\n=== Running Backtest ({strategy.name}) ===")
    for sym in symbols:
        df = load_or_fetch_bars(sym)
        report = engine.run(symbol=sym, df=df, strategy=strategy)
        print(
            f"{report.symbol:5s} | Return: {report.total_return_pct:+6.2f}% | "
            f"Final: ${report.final_equity:,.2f} | Sharpe: {report.sharpe_ratio:5.2f} | "
            f"MaxDD: {report.max_drawdown_pct:6.2f}% | Trades: {report.total_trades}"
        )


def run_paper(symbols: list[str], fast: int, slow: int, order_dollars: float) -> None:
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
            print(f"[{sym}] BUY signal detected! Submitting {qty} share(s) (~${qty * latest_close:,.2f})...")
            res = broker.submit_market_order(symbol=sym, qty=qty, side=OrderSide.BUY)
            print(f"       Order Result: {res}")
        elif latest_signal == -1:
            pos_val = broker.get_current_position_value(sym)
            if pos_val > 0:
                pos = broker.trading_client.get_open_position(sym)
                qty = float(pos.qty)
                print(f"[{sym}] SELL signal detected! Closing {qty} share(s)...")
                res = broker.submit_market_order(symbol=sym, qty=qty, side=OrderSide.SELL)
                print(f"       Order Result: {res}")
            else:
                print(f"[{sym}] SELL signal detected, but no open position to close.")
        else:
            print(f"[{sym}] HOLD (no new crossover on latest bar; close=${latest_close:.2f}).")


if __name__ == "__main__":
    settings.validate()
    parser = argparse.ArgumentParser(description="US Stock Investment Platform")
    parser.add_argument("--mode", choices=["backtest", "paper"], default="backtest")
    parser.add_argument("--symbols", nargs="+", default=["AAPL", "MSFT", "SPY"])
    parser.add_argument("--fast", type=int, default=20)
    parser.add_argument("--slow", type=int, default=50)
    parser.add_argument("--dollars", type=float, default=1000.0, help="Target dollar size per paper buy")
    args = parser.parse_args()

    clean_syms = [s.upper() for s in args.symbols]
    if args.mode == "backtest":
        run_backtest(clean_syms, fast=args.fast, slow=args.slow)
    else:
        run_paper(clean_syms, fast=args.fast, slow=args.slow, order_dollars=args.dollars)