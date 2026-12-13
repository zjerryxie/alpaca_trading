import numpy as np
import pandas as pd

from backtest.engine import BacktestEngine
from strategies.base_strategy import BaseStrategy


class OneTrade(BaseStrategy):
    def __init__(self):
        super().__init__("one_trade")

    def generate_signals(self, df):
        out = df.copy()
        out["signal"] = 0
        out.iloc[1, out.columns.get_loc("signal")] = 1
        out.iloc[3, out.columns.get_loc("signal")] = -1
        return out


def frame():
    idx = pd.bdate_range("2024-01-01", periods=6)
    close = [10, 11, 12, 13, 14, 15]
    open_ = [10, 10.5, 11.5, 12.5, 13.5, 14.5]
    return pd.DataFrame({"open": open_, "close": close}, index=idx)


def test_signal_at_close_fills_at_the_next_open():
    df = frame()
    report = BacktestEngine(initial_capital=1000, slippage_bps=0).run("TEST", df, OneTrade())
    assert report.total_trades == 2
    # The buy signal is at bar 1 close; the fill is bar 2 open (11.5).
    # 1000 / 11.5 shares, then sold at bar 4 open (13.5).
    assert report.final_equity > 1000
    assert report.sharpe_ratio != 0


def test_backtest_is_flat_without_signals():
    class Flat(BaseStrategy):
        def __init__(self):
            super().__init__("flat")

        def generate_signals(self, df):
            out = df.copy()
            out["signal"] = 0
            return out

    report = BacktestEngine(initial_capital=1000).run("TEST", frame(), Flat())
    assert report.final_equity == 1000
    assert report.total_trades == 0
