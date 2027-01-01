"""Tests for the binary vs Delta-stop diagnostic comparison."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from research.strategies.compare_delta_stops import (
    compute_sleeve_diagnostics,
    format_diagnostic_summary,
    load_price_bars,
    run_diagnostic_comparison,
    simulate_binary_stop_sleeve,
)


def _bars(closes: list[float]) -> pd.DataFrame:
    idx = pd.bdate_range("2025-01-02", periods=len(closes))
    return pd.DataFrame(
        {
            "open": closes,
            "high": closes,
            "low": closes,
            "close": closes,
            "volume": 1_000_000.0,
        },
        index=idx,
    )


def _sigma(bars: pd.DataFrame, value: float = 0.02) -> pd.Series:
    return pd.Series([value] * len(bars), index=bars.index)


def test_binary_baseline_uses_identical_accounting_and_turnover_cap():
    bars = _bars([100.0, 110.0, 92.0])
    summary, path = simulate_binary_stop_sleeve(
        bars,
        _sigma(bars),
        list(bars.index),
        k_stop=8.0,
    )
    # Day 2 is z > 8 -> binary stop exits at the close.
    assert summary["triggered"] is True
    assert summary["trigger_source"] == "ewma_trail"
    assert path.iloc[2]["weight"] == pytest.approx(0.0)
    assert summary["total_return_pct"] == pytest.approx(-8.0)
    assert summary["total_turnover"] == pytest.approx(2.0)
    assert summary["final_weight"] == 0.0


def test_binary_baseline_no_trigger_still_charges_entry_and_exit():
    bars = _bars([100.0, 101.0, 102.0])
    summary, _ = simulate_binary_stop_sleeve(
        bars, _sigma(bars), list(bars.index), k_stop=8.0
    )
    assert summary["triggered"] is False
    assert summary["total_turnover"] == pytest.approx(2.0)
    assert summary["total_return_pct"] == pytest.approx(2.0)


def test_binary_baseline_var_gate_matches_prototype_convention():
    bars = _bars([100.0, 99.0, 90.0, 120.0])
    summary, path = simulate_binary_stop_sleeve(
        bars,
        _sigma(bars),
        list(bars.index),
        k_stop=8.0,
        entry_loss_gate_pct=10.0,
    )
    assert summary["triggered"] is True
    assert summary["trigger_source"] == "var_gate"
    assert path.iloc[2]["weight"] == pytest.approx(0.0)
    assert path.iloc[3]["weight"] == pytest.approx(0.0)
    assert summary["exit_reason"] == "VaR tail gate"


def test_sleeve_diagnostics_compute_capture_and_whipsaw():
    idx = pd.bdate_range("2025-01-02", periods=3)
    path = pd.DataFrame(
        {
            "close": [100.0, 110.0, 99.0],
            "daily_ret": [0.0, 0.05, -0.05],
            "weight": [1.0, 0.75, 0.25],
            "turnover": [1.0, 0.25, 0.5],
            "equity": [100_000.0, 105_000.0, 99_750.0],
        },
        index=idx,
    )
    summary = {"total_return_pct": -0.25, "total_turnover": 1.75}
    diag = compute_sleeve_diagnostics(path, summary)
    assert diag["up_capture"] == pytest.approx(0.5)
    assert diag["down_capture"] == pytest.approx(0.5)
    assert diag["avg_exposure"] == pytest.approx((1.0 + 0.75 + 0.25) / 3.0)
    assert math.isnan(diag["whipsaw_regret"])

    rally_path = pd.DataFrame(
        {
            "close": [100.0, 130.0],
            "daily_ret": [0.0, 0.25],
            "weight": [1.0, 0.5],
            "turnover": [1.0, 0.5],
            "equity": [100_000.0, 125_000.0],
        },
        index=pd.bdate_range("2025-01-02", periods=2),
    )
    rally_summary = {"total_return_pct": 25.0, "total_turnover": 1.5}
    rally_diag = compute_sleeve_diagnostics(rally_path, rally_summary)
    assert rally_diag["whipsaw_regret"] == pytest.approx(0.05)


def test_rolling_comparison_returns_three_modes_and_turnover_bounds():
    rng = np.random.default_rng(7)
    periods = 520
    dates = pd.bdate_range("2023-01-02", periods=periods)
    returns = rng.normal(0.0005, 0.02, size=periods)
    close = pd.Series(100.0 * np.cumprod(1.0 + returns), index=dates)
    summary = run_diagnostic_comparison(
        close=close,
        sleeve_len=63,
        step_days=21,
        k_mid=8.0,
        k_width=2.5,
        slippage_bps=2.0,
    )
    assert list(summary.index) == ["Binary Stop", "One-Way Ratchet", "Two-Way Delta"]
    assert (summary["sleeves"] > 0).all()
    assert summary.loc["Binary Stop", "total_turnover"] <= 2.0001
    assert set(
        [
            "mean_sleeve_return",
            "total_turnover",
            "up_capture",
            "down_capture",
            "whipsaw_regret",
            "time_weighted_exposure",
        ]
    ) <= set(summary.columns)
    display = format_diagnostic_summary(summary)
    assert list(display.columns) == [
        "Sleeves",
        "Mean Sleeve Ret",
        "Buy & Hold Ret",
        "Total Turnover",
        "Up-Capture",
        "Down-Capture",
        "Whipsaw Regret (>20% Rally)",
        "Time-Weighted Exposure",
    ]


def test_load_price_bars_accepts_close_only_csv(tmp_path):
    csv = tmp_path / "prices.csv"
    csv.write_text(
        "date,close\n2025-01-02,100\n2025-01-03,101\n2025-01-06,102\n"
    )
    bars = load_price_bars(csv)
    assert list(bars.index) == list(pd.bdate_range("2025-01-02", periods=3))
    assert {"open", "high", "low", "close"} <= set(bars.columns)
    assert bars["high"].tolist() == [100.0, 101.0, 102.0]
