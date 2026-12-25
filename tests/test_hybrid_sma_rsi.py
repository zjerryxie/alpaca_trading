"""Tests for hybrid SMA+RSI profile (no network)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from research.strategies.hybrid_sma_rsi.backtest import run_backtest, run_evidence
from research.strategies.hybrid_sma_rsi.config import HybridSMARSIConfig
from research.strategies.hybrid_sma_rsi.strategy import HybridSMARSI


def _frame() -> pd.DataFrame:
    idx = pd.bdate_range("2025-10-01", periods=220, tz="UTC")
    close = np.array(
        [100 + i * 0.4 for i in range(70)]
        + [128 - i * 0.2 for i in range(30)]
        + [122 + i * 0.5 for i in range(70)]
        + [157 - i * 0.3 for i in range(50)]
    )
    return pd.DataFrame(
        {
            "open": close - 0.1,
            "high": close + 1.0,
            "low": close - 1.0,
            "close": close,
            "volume": 1_000_000,
        },
        index=idx,
    )


def test_hybrid_strategy_generates_signals():
    frame = _frame()
    strat = HybridSMARSI(fast_window=10, slow_window=63, rsi_period=14, rsi_buy=45, rsi_sell=65)
    out = strat.generate_signals(frame)
    assert set(out["signal"].unique()).issubset({-1, 0, 1})
    assert "rsi" in out.columns
    assert "sma_fast" in out.columns


def test_hybrid_backtest_runs_with_injected_data():
    frame = _frame()
    cfg = HybridSMARSIConfig(start_date=str(frame.index[0].date()), end_date=str(frame.index[-1].date()), symbol="XLK")
    report = run_backtest(cfg, data={"XLK": frame, "SPY": frame})
    assert report.symbol == "XLK"
    assert report.total_trades >= 0
    assert report.initial_capital == 10_000.0


def test_hybrid_evidence_runs():
    frame = _frame()
    cfg = HybridSMARSIConfig(start_date=str(frame.index[0].date()), end_date=str(frame.index[-1].date()), symbol="XLK")
    result = run_evidence(cfg, data={"XLK": frame, "SPY": frame})
    assert result["in_sample_bars"] + result["out_of_sample_bars"] == len(frame)
    assert len(result["slippage_sweep"]) == 4
