"""Tests for adaptive regime strategy (no network)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from research.strategies.adaptive_trading.backtest import run_backtest, run_evidence
from research.strategies.adaptive_trading.config import AdaptiveConfig
from research.strategies.adaptive_trading.strategy import generate_target_weights


def _frame() -> pd.DataFrame:
    idx = pd.bdate_range("2025-10-01", periods=260, tz="UTC")
    # uptrend, then range, then downtrend
    close = np.concatenate([
        np.linspace(100, 140, 90),
        140 + 2 * np.sin(np.linspace(0, 8 * np.pi, 80)),
        np.linspace(140, 110, 90),
    ])
    return pd.DataFrame(
        {"open": close - 0.1, "high": close + 1.0, "low": close - 1.0, "close": close, "volume": 1_000_000},
        index=idx,
    )


def test_adaptive_backtest_runs():
    frame = _frame()
    cfg = AdaptiveConfig(start_date=str(frame.index[0].date()), end_date=str(frame.index[-1].date()), symbol="XLK")
    result = run_backtest(cfg, data={"XLK": frame, "SPY": frame})
    assert result.report.symbol == "XLK"
    assert "regime" in result.frame.columns
    assert "target_weight" in result.frame.columns
    assert result.frame["target_weight"].between(0, 1).all()


def test_adaptive_evidence_runs():
    frame = _frame()
    cfg = AdaptiveConfig(start_date=str(frame.index[0].date()), end_date=str(frame.index[-1].date()), symbol="XLK")
    result = run_evidence(cfg, data={"XLK": frame, "SPY": frame})
    assert result["in_sample_bars"] + result["out_of_sample_bars"] == len(frame)
    assert len(result["slippage_sweep"]) == 4


def test_adaptive_does_not_trade_before_regime_is_defined():
    frame = _frame()
    out = generate_target_weights(frame)
    # regime_slow_window(63) + regime_slope_lookback(10): slope is undefined
    # for the first 72 bars; the dispatcher must stay in cash until then.
    assert (out["regime"].iloc[:72] == "unknown").all()
    assert out["target_weight"].iloc[:72].eq(0.0).all()
    assert (out["regime"].iloc[72:] != "unknown").all()
