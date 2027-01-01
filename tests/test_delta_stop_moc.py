"""Tests for the exploratory Delta-hedged MOC stop prototype."""

from __future__ import annotations

import math

import pandas as pd
import pytest

from research.strategies.delta_stop_moc import (
    normal_cdf,
    quantize_weight,
    simulate_delta_stop_moc,
    simulate_delta_stop_path,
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


def _run(
    closes: list[float],
    *,
    sigma: float | None = 0.02,
    gate_pct: float = 0.0,
    **kwargs,
):
    bars = _bars(closes)
    days = list(bars.index)
    sigma_series = pd.Series(
        [math.nan if sigma is None else sigma] * len(days),
        index=bars.index,
    )
    path = simulate_delta_stop_path(
        bars,
        sigma_series,
        days,
        entry_loss_gate_pct=gate_pct,
        **kwargs,
    )
    summary = simulate_delta_stop_moc(
        bars,
        sigma_series,
        days,
        entry_loss_gate_pct=gate_pct,
        **kwargs,
    )
    return summary, path


def test_normal_cdf_and_quantized_weights():
    assert normal_cdf(0.0) == pytest.approx(0.5)
    assert normal_cdf(1.96) == pytest.approx(0.975, abs=1e-4)
    assert quantize_weight(0.10, 0.25) == 0.0
    assert quantize_weight(0.13, 0.25) == 0.25
    assert quantize_weight(0.50, 0.25) == 0.5
    assert quantize_weight(0.88, 0.25) == 1.0
    with pytest.raises(ValueError, match="step_size"):
        quantize_weight(0.5, 0.0)


def test_dollar_accounting_tracks_drift_without_free_daily_rebalancing():
    closes = [100.0, 110.0, 92.4, 92.8, 93.0]
    summary, path = _run(
        closes,
        k_mid=8.0,
        k_width=2.5,
        step_size=0.25,
        rebalance_band=0.15,
        allow_reentry=True,
    )
    # Day 2 is exactly z=8 -> raw delta 0.5, so half is moved to cash.
    assert path.loc[path.index[2], "weight"] == pytest.approx(0.5, abs=1e-6)
    # Remaining risky dollars then drift; it is not silently rebalanced back.
    assert path.loc[path.index[3], "weight"] > 0.5
    assert path.loc[path.index[4], "weight"] > path.loc[path.index[3], "weight"]
    # Day 2 trims to 50/50: risky=46,200 and cash=46,200. The risky half then
    # follows 92.4 -> 92.8 -> 93.0: 46,200 * 93.0/92.4 + 46,200 = 92,700.
    assert summary["final_equity"] == pytest.approx(92_700.0, rel=1e-9)
    assert summary["total_return_pct"] == pytest.approx(-7.3)
    assert summary["rebalances"] == 1
    assert summary["triggered"] is True
    assert summary["trigger_source"] == "delta_ramp"


def test_slippage_is_charged_on_entry_rebalance_and_exit():
    closes = [100.0, 110.0, 92.4, 101.64, 111.804]
    no_slip, _ = _run(closes, rebalance_band=0.0, allow_reentry=True)
    with_slip, _ = _run(
        closes,
        rebalance_band=0.0,
        allow_reentry=True,
        slippage_bps=10.0,
    )
    assert with_slip["final_equity"] < no_slip["final_equity"]
    assert with_slip["total_return_pct"] < no_slip["total_return_pct"]
    assert with_slip["total_turnover"] > 1.0
    assert with_slip["triggered"] is True


def test_two_way_reenters_when_price_recovers_but_ratchet_does_not():
    closes = [100.0, 110.0, 92.4, 105.0, 111.0, 111.0]
    args = dict(
        k_mid=8.0,
        k_width=2.5,
        step_size=0.25,
        rebalance_band=0.15,
    )
    _, ratchet = _run(closes, allow_reentry=False, **args)
    _, twoway = _run(closes, allow_reentry=True, **args)

    # Day 2 trims both to about 50% on the 8-sigma pullback.
    assert ratchet.iloc[2]["weight"] == pytest.approx(0.5, abs=1e-6)
    assert twoway.iloc[2]["weight"] == pytest.approx(0.5, abs=1e-6)

    # Day 3 recovery below the old peak: two-way re-levers, ratchet stays low.
    assert twoway.iloc[3]["weight"] == pytest.approx(1.0, abs=1e-6)
    assert ratchet.iloc[3]["weight"] == pytest.approx(0.5, abs=1e-6)

    # Day 4 new closing peak resets the one-way ratchet to 100%.
    assert ratchet.iloc[4]["weight"] == pytest.approx(1.0, abs=1e-6)


def test_var_gate_is_hard_exit_and_never_reenters_within_sleeve():
    summary, path = _run(
        [100.0, 105.0, 89.0, 120.0, 120.0],
        gate_pct=10.0,
        allow_reentry=True,
        rebalance_band=0.15,
    )
    # Gate price is 90; close 89 forces the sleeve flat despite the Delta curve.
    assert path.iloc[2]["weight"] == pytest.approx(0.0, abs=1e-9)
    assert path.iloc[3]["weight"] == pytest.approx(0.0, abs=1e-9)
    assert summary["triggered"] is True
    assert summary["trigger_source"] == "var_gate"
    assert summary["exit_date"] == "2025-01-06"
    assert summary["exit_reason"] == "VaR tail gate"
    assert summary["min_weight"] == pytest.approx(0.0)


def test_zero_var_gate_pct_does_not_create_a_false_entry_price_gate():
    summary, path = _run(
        [100.0, 99.0, 98.0],
        gate_pct=0.0,
        allow_reentry=True,
        rebalance_band=0.15,
    )
    assert summary["triggered"] is False
    assert summary["min_weight"] == pytest.approx(1.0)
    assert (path["weight"] > 0.99).all()


def test_insufficient_sigma_history_fails_closed():
    bars = _bars([100.0, 101.0, 102.0])
    days = list(bars.index)
    sigma = pd.Series([float("nan")] * len(days), index=bars.index)
    with pytest.raises(ValueError, match="Insufficient EWMA volatility"):
        simulate_delta_stop_moc(bars, sigma, days)


def test_summary_keeps_moc_metrics_and_adds_delta_diagnostics():
    summary, _ = _run(
        [100.0, 110.0, 92.4, 101.64, 111.804],
        allow_reentry=True,
        rebalance_band=0.0,
    )
    required = {
        "final_equity",
        "total_return_pct",
        "buy_hold_return_pct",
        "excess_return_pct",
        "max_drawdown_pct",
        "buy_hold_mdd_pct",
        "triggered",
        "trigger_date",
        "trigger_source",
        "exit_date",
        "exit_reason",
        "entry_gate_pct",
        "stop_variant",
    }
    assert required <= set(summary)
    assert summary["stop_variant"] == "delta_moc_twoway"
    assert summary["allow_reentry"] is True
    assert summary["avg_weight"] <= 1.0
    assert summary["final_weight"] >= 0.0
