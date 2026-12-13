"""Evidence tooling tests: OOS split, benchmark/alpha/beta, cost sweep, IBKR diff."""

import pandas as pd
import pytest

from backtest.engine import BacktestEngine
from backtest.evidence import run_evidence, slippage_sweep, split_oos
from execution.fill_comparison import (
    Fill,
    compare_fills,
    fills_from_journal,
    load_fills_csv,
    slippage_vs_reference,
)
from strategies.base_strategy import BaseStrategy


def frame(n=12, start=10.0, step=1.0):
    idx = pd.bdate_range("2024-01-01", periods=n)
    close = [start + step * i for i in range(n)]
    return pd.DataFrame({"open": close, "close": close}, index=idx)


class OneTrade(BaseStrategy):
    def __init__(self):
        super().__init__("one_trade")

    def generate_signals(self, df):
        out = df.copy()
        out["signal"] = 0
        out.iloc[1, out.columns.get_loc("signal")] = 1
        out.iloc[3, out.columns.get_loc("signal")] = -1
        return out


class BuyAndHold(BaseStrategy):
    def __init__(self):
        super().__init__("buy_hold")

    def generate_signals(self, df):
        out = df.copy()
        out["signal"] = 0
        if len(out) > 0:
            out.iloc[0, out.columns.get_loc("signal")] = 1
        return out


def test_split_oos_sizes_and_validation():
    df = frame(10)
    in_sample, out_of_sample = split_oos(df, 0.3)
    assert len(out_of_sample) == 3
    assert len(in_sample) == 7
    for bad in (0.0, 1.0):
        with pytest.raises(ValueError):
            split_oos(df, bad)
    with pytest.raises(ValueError):
        split_oos(frame(1), 0.5)


def test_slippage_sweep_is_monotonic_non_increasing():
    results = slippage_sweep("TEST", frame(12), OneTrade(), bps_levels=(0.0, 25.0), initial_capital=1000)
    assert len(results) == 2
    assert results[0][1].final_equity >= results[-1][1].final_equity


def test_run_evidence_splits_and_sweeps():
    ev = run_evidence("TEST", frame(20), BuyAndHold(), oos_ratio=0.3, bps_levels=(0.0, 10.0), initial_capital=1000)
    assert ev["in_sample_bars"] + ev["out_of_sample_bars"] == 20
    assert len(ev["slippage_sweep"]) == 2
    assert ev["out_of_sample"].symbol == "TEST"


def test_engine_reports_benchmark_excess_and_beta():
    bench = frame(12, start=100.0, step=1.0)
    report = BacktestEngine(initial_capital=1000, slippage_bps=0).run(
        "TEST", frame(12), OneTrade(), benchmark_df=bench, benchmark_symbol="SPY"
    )
    assert report.benchmark_symbol == "SPY"
    assert report.benchmark_return_pct is not None
    assert report.excess_return_pct is not None
    assert report.beta is not None


def test_fill_comparison_and_csv_roundtrip(tmp_path):
    csv = tmp_path / "ibkr.csv"
    csv.write_text("symbol,side,qty,price,time\nAAPL,buy,10,99.0,2024-01-02\n", encoding="utf-8")
    ibkr = load_fills_csv(csv)
    alpaca = fills_from_journal(
        [{"symbol": "AAPL", "side": "buy", "qty": 10, "filled_qty": 10, "filled_avg_price": 100.0, "updated_at": "t"}]
    )
    result = compare_fills(alpaca, ibkr)
    assert len(ibkr) == 1
    assert result["symbols"]["AAPL"]["vwap_diff_bps"] == pytest.approx(101.01, abs=0.1)


def test_slippage_vs_reference_signs():
    fills = [Fill("AAPL", "buy", 10, 100.5), Fill("AAPL", "sell", 10, 99.5)]
    out = slippage_vs_reference(fills, {"AAPL": 100.0})
    assert out["mean_slippage_bps"] == pytest.approx(50.0)
