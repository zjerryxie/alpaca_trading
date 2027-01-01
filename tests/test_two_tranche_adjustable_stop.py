"""Tests for the two-tranche adjustable-stop research prototype."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from core.contracts import BaseStrategy, PortfolioStrategy, validate_weights
from research.strategies.two_tranche_adjustable_stop import (
    CASH_DISTRIBUTIONS,
    TECL_DISTRIBUTIONS,
    TECL_LIVE_PRESET,
    TQQQ_DISTRIBUTIONS,
    TQQQ_LIVE_PRESET,
    CashDistribution,
    TrancheState,
    TwoTrancheAdjustableStopStrategy,
    TwoTrancheParams,
    run_intrabar_backtest,
    run_parameter_sweep,
)


def _bars(rows: list[tuple[float, float, float, float]]) -> pd.DataFrame:
    idx = pd.bdate_range("2025-01-02", periods=len(rows))
    return pd.DataFrame(
        rows,
        columns=["open", "high", "low", "close"],
        index=idx,
    )


def _params(**overrides) -> TwoTrancheParams:
    kwargs = dict(
        symbol="TEST",
        tranche_a_weight=0.6,
        tranche_b_weight=0.4,
        stop_a_pct=0.10,
        stop_b_pct=0.11,
        target_pct=0.20,
        trail_pct=0.20,
        slippage_bps=0.0,
        entry_sma_fast=2,
        entry_sma_slow=3,
    )
    kwargs.update(overrides)
    return TwoTrancheParams(**kwargs)


def test_live_presets_match_exact_share_splits_stops_triggers_and_floors():
    for preset in (TECL_LIVE_PRESET, TQQQ_LIVE_PRESET):
        preset.validate()
    assert TECL_LIVE_PRESET.symbol == "TECL"
    assert TECL_LIVE_PRESET.tranche_a_weight == pytest.approx(700.0 / 1253.0)
    assert TECL_LIVE_PRESET.tranche_b_weight == pytest.approx(553.0 / 1253.0)
    assert TECL_LIVE_PRESET.stop_a_pct == pytest.approx(1.0 - 75.00 / 89.00)
    assert TECL_LIVE_PRESET.stop_b_pct == pytest.approx(1.0 - 74.50 / 89.00)
    assert TECL_LIVE_PRESET.target_pct == pytest.approx(113.14 / 89.00 - 1.0)
    assert TECL_LIVE_PRESET.trail_pct == pytest.approx(0.20)

    assert TQQQ_LIVE_PRESET.symbol == "TQQQ"
    assert TQQQ_LIVE_PRESET.tranche_a_weight == pytest.approx(1000.0 / 2003.0)
    assert TQQQ_LIVE_PRESET.tranche_b_weight == pytest.approx(1003.0 / 2003.0)
    assert TQQQ_LIVE_PRESET.stop_a_pct == pytest.approx(1.0 - 42.50 / 51.44)
    assert TQQQ_LIVE_PRESET.stop_b_pct == pytest.approx(1.0 - 42.40 / 51.44)
    assert TQQQ_LIVE_PRESET.target_pct == pytest.approx(65.39 / 51.44 - 1.0)
    assert TQQQ_LIVE_PRESET.trail_pct == pytest.approx(0.20)

    # Reference entry prices decode to the exact live dollar prices.
    tecl_entry = 89.00
    assert tecl_entry * (1.0 - TECL_LIVE_PRESET.stop_a_pct) == pytest.approx(75.00)
    assert tecl_entry * (1.0 - TECL_LIVE_PRESET.stop_b_pct) == pytest.approx(74.50)
    tecl_trigger = tecl_entry * (1.0 + TECL_LIVE_PRESET.target_pct)
    assert tecl_trigger == pytest.approx(113.14)
    assert round(tecl_trigger * (1.0 - TECL_LIVE_PRESET.trail_pct), 2) == 90.51

    tqqq_entry = 51.44
    assert tqqq_entry * (1.0 - TQQQ_LIVE_PRESET.stop_a_pct) == pytest.approx(42.50)
    assert tqqq_entry * (1.0 - TQQQ_LIVE_PRESET.stop_b_pct) == pytest.approx(42.40)
    tqqq_trigger = tqqq_entry * (1.0 + TQQQ_LIVE_PRESET.target_pct)
    assert tqqq_trigger == pytest.approx(65.39)
    assert round(tqqq_trigger * (1.0 - TQQQ_LIVE_PRESET.trail_pct), 2) == 52.31

    with pytest.raises(ValueError, match="must equal 1.0"):
        TwoTrancheParams(
            symbol="BAD", tranche_a_weight=0.6, tranche_b_weight=0.5
        ).validate()
    with pytest.raises(ValueError, match="stop percentages"):
        TwoTrancheParams(symbol="BAD", stop_a_pct=0.0).validate()
    with pytest.raises(ValueError, match="target_pct"):
        TwoTrancheParams(symbol="BAD", target_pct=0.0).validate()
    with pytest.raises(ValueError, match="trail_pct"):
        TwoTrancheParams(symbol="BAD", trail_pct=1.0).validate()


def test_gap_down_open_fills_both_tranches_at_open():
    bars = _bars(
        [
            (100.0, 100.0, 100.0, 100.0),
            (85.0, 86.0, 84.0, 85.0),
        ]
    )
    result = run_intrabar_backtest(bars, _params(), fixed_entry_price=100.0)
    trade = result["trades"].iloc[0]
    assert trade["tranche_a_reason"] == "tranche_a_gap_stop"
    assert trade["tranche_b_reason"] == "tranche_b_initial_gap_stop"
    assert trade["tranche_a_exit"] == pytest.approx(85.0)
    assert trade["tranche_b_exit"] == pytest.approx(85.0)
    assert trade["blended_return_pct"] == pytest.approx(-15.0)


def test_same_bar_stop_and_target_resolves_stop_first():
    bars = _bars(
        [
            (100.0, 100.0, 100.0, 100.0),
            (95.0, 125.0, 88.0, 120.0),
        ]
    )
    result = run_intrabar_backtest(bars, _params(), fixed_entry_price=100.0)
    trade = result["trades"].iloc[0]
    assert trade["tranche_a_reason"] == "tranche_a_stop"
    assert trade["tranche_a_exit"] == pytest.approx(90.0)
    assert trade["tranche_b_reason"] == "tranche_b_initial_stop"
    assert trade["tranche_b_exit"] == pytest.approx(89.0)
    assert bool(trade["tranche_b_triggered_trail"]) is False


def test_profit_target_then_trailing_stop_ratchets_from_peak():
    bars = _bars(
        [
            (100.0, 100.0, 100.0, 100.0),
            (105.0, 122.0, 99.0, 121.0),
            (110.0, 115.0, 97.0, 100.0),
        ]
    )
    result = run_intrabar_backtest(bars, _params(), fixed_entry_price=100.0)
    trade = result["trades"].iloc[0]
    assert trade["tranche_a_reason"] == "tranche_a_profit_target"
    assert trade["tranche_a_exit"] == pytest.approx(120.0)
    assert bool(trade["tranche_b_triggered_trail"]) is True
    assert trade["tranche_b_reason"] == "tranche_b_trail_stop"
    assert trade["tranche_b_exit"] == pytest.approx(122.0 * 0.8)
    # A: +20% * 0.6, B: (97.6/100 - 1) * 0.4.
    assert trade["blended_return_pct"] == pytest.approx(11.04)


def test_trigger_bar_can_exit_runner_on_same_bar_trailing_floor():
    bars = _bars(
        [
            (100.0, 100.0, 100.0, 100.0),
            (105.0, 122.0, 95.0, 110.0),
        ]
    )
    result = run_intrabar_backtest(bars, _params(), fixed_entry_price=100.0)
    trade = result["trades"].iloc[0]
    assert trade["tranche_a_reason"] == "tranche_a_profit_target"
    assert bool(trade["tranche_b_triggered_trail"]) is True
    assert trade["tranche_b_reason"] == "tranche_b_trail_stop_same_bar"
    assert trade["tranche_b_exit"] == pytest.approx(122.0 * 0.8)


def test_gap_up_target_fills_at_open_and_marks_open_runner_at_last_close():
    bars = _bars(
        [
            (100.0, 100.0, 100.0, 100.0),
            (130.0, 135.0, 128.0, 132.0),
        ]
    )
    result = run_intrabar_backtest(bars, _params(), fixed_entry_price=100.0)
    trade = result["trades"].iloc[0]
    assert trade["tranche_a_reason"] == "tranche_a_gap_target"
    assert trade["tranche_a_exit"] == pytest.approx(130.0)
    assert bool(trade["tranche_b_triggered_trail"]) is True
    assert trade["tranche_b_reason"] == "open_mark_to_market"
    assert trade["tranche_b_exit"] == pytest.approx(132.0)


def test_slippage_applies_to_stop_fills_only():
    bars = _bars(
        [
            (100.0, 100.0, 100.0, 100.0),
            (85.0, 86.0, 84.0, 85.0),
        ]
    )
    result = run_intrabar_backtest(
        bars, _params(slippage_bps=100.0), fixed_entry_price=100.0
    )
    trade = result["trades"].iloc[0]
    assert trade["tranche_a_exit"] == pytest.approx(85.0 * 0.99)
    assert trade["tranche_b_exit"] == pytest.approx(85.0 * 0.99)


def test_strategy_matches_contracts_and_emits_entry_exit_signals():
    closes = [100.0] * 10 + [101.0, 128.0, 100.0, 106.0]
    rows = [(c, c, c, c) for c in closes]
    bars = _bars(rows)
    strategy = TwoTrancheAdjustableStopStrategy(_params())
    assert isinstance(strategy, BaseStrategy)
    assert isinstance(strategy, PortfolioStrategy)

    signals = strategy.generate_signals(bars)
    assert {"open", "high", "low", "close", "signal", "target_weight"} <= set(
        signals.columns
    )
    entries = signals.index[signals["signal"] == 1].tolist()
    exits = signals.index[signals["signal"] == -1].tolist()
    assert len(entries) == 1
    assert len(exits) == 1
    assert exits[0] > entries[0]
    entry_idx = signals.index.get_loc(entries[0])
    assert signals["target_weight"].iloc[entry_idx] == pytest.approx(1.0)
    # After the gap-up target the A tranche is gone; B remains open briefly.
    assert signals["target_weight"].iloc[entry_idx + 1] == pytest.approx(0.4)
    assert signals["target_weight"].iloc[entry_idx + 2] == pytest.approx(0.0)
    assert set(signals["signal"].unique()).issubset({-1, 0, 1})

    final_weights = strategy.target_weights(bars)
    assert final_weights == {"TEST": 0.0}
    validate_weights(final_weights)
    assert strategy.target_weights({"TEST": bars}) == final_weights
    assert strategy.target_weights({"OTHER": bars}) == {}

    # Truncate before the trailing exit: B is still open, so weight is 0.4.
    open_weights = strategy.target_weights(bars.iloc[: entry_idx + 2])
    assert open_weights.keys() == {"TEST"}
    assert open_weights["TEST"] == pytest.approx(0.4)


def test_open_runner_weight_is_reported_for_dataframe_and_mapping():
    rows = [(100.0, 100.0, 100.0, 100.0) for _ in range(10)]
    rows += [
        (101.0, 101.0, 101.0, 101.0),
        (105.0, 122.0, 99.0, 121.0),
    ]
    bars = _bars(rows)
    strategy = TwoTrancheAdjustableStopStrategy(_params())
    weights = strategy.target_weights(bars)
    assert weights["TEST"] == pytest.approx(0.4)
    assert strategy.target_weights({"test": bars}) == weights


def test_parameter_sweep_returns_sorted_grid_metrics():
    closes = (
        [100.0] * 30
        + [100.0 + 1.0 * step for step in range(1, 31)]
        + [130.0 - 1.0 * step for step in range(1, 31)]
    )
    rows = [(close - 0.2, close + 1.5, close - 1.5, close) for close in closes]
    bars = _bars(rows)
    sweep = run_parameter_sweep(
        bars,
        "TEST",
        stop_grid=(0.15, 0.20),
        trigger_grid=(0.15, 0.25),
        trail_grid=(0.15, 0.25),
    )
    assert len(sweep) == 8
    assert list(sweep.columns) == [
        "symbol",
        "stop_pct",
        "trigger_pct",
        "trail_pct",
        "num_trades",
        "win_rate_pct",
        "avg_blended_return_pct",
    ]
    assert set(sweep["symbol"]) == {"TEST"}
    assert set(sweep["stop_pct"]) == {15.0, 20.0}
    assert set(sweep["trigger_pct"]) == {15.0, 25.0}
    assert set(sweep["trail_pct"]) == {15.0, 25.0}
    assert sweep["avg_blended_return_pct"].is_monotonic_decreasing
    assert sweep["num_trades"].gt(0).any()


def test_step_bar_functions_are_deterministic_for_known_state():
    params = _params()
    strategy = TwoTrancheAdjustableStopStrategy(params)
    state = TrancheState(
        entry_time=pd.Timestamp("2025-01-02"), entry_price=100.0, b_peak=100.0
    )
    row = pd.Series({"open": 105.0, "high": 122.0, "low": 99.0, "close": 121.0})
    strategy._step_bar(state, pd.Timestamp("2025-01-03"), row)
    assert state.a_open is False
    assert state.a_exit_price == pytest.approx(120.0)
    assert state.a_exit_reason == "tranche_a_profit_target"
    assert state.b_open is True
    assert state.b_trailing is True
    assert state.b_peak == pytest.approx(122.0)


def test_tecl_distribution_table_has_2026_cash_credits():
    assert [(d.ex_date, d.amount_per_share) for d in TECL_DISTRIBUTIONS] == [
        (date(2026, 6, 23), 0.2093),
        (date(2026, 9, 22), 0.2093),
        (date(2026, 12, 10), 19.56162),
    ]
    assert CASH_DISTRIBUTIONS["TECL"] == TECL_DISTRIBUTIONS
    assert CASH_DISTRIBUTIONS["TQQQ"] == TQQQ_DISTRIBUTIONS
    assert [(d.ex_date, d.amount_per_share) for d in TQQQ_DISTRIBUTIONS] == [
        (date(2026, 3, 25), 0.071616),
        (date(2026, 6, 24), 0.171229),
        (date(2026, 9, 23), 0.156012),
        (date(2026, 12, 23), 0.194707),
    ]
    assert sum(d.amount_per_share for d in TQQQ_DISTRIBUTIONS) == pytest.approx(
        0.593564
    )
    with pytest.raises(ValueError, match="positive"):
        CashDistribution(ex_date=date(2026, 1, 2), amount_per_share=0.0).validate()
    with pytest.raises(ValueError, match="datetime.date"):
        CashDistribution(ex_date="2026-01-02", amount_per_share=1.0).validate()


def test_ex_date_gap_stop_triggers_on_raw_price_and_credits_distribution():
    distributions = (CashDistribution(ex_date=date(2025, 1, 3), amount_per_share=10.0),)
    bars = _bars(
        [
            (100.0, 100.0, 100.0, 100.0),
            (85.0, 86.0, 84.0, 85.0),
        ]
    )
    result = run_intrabar_backtest(
        bars,
        _params(),
        fixed_entry_price=100.0,
        distributions=distributions,
    )
    trade = result["trades"].iloc[0]
    assert trade["tranche_a_reason"] == "tranche_a_gap_stop"
    assert trade["tranche_b_reason"] == "tranche_b_initial_gap_stop"
    assert trade["tranche_a_exit"] == pytest.approx(85.0)
    assert trade["tranche_b_exit"] == pytest.approx(85.0)
    assert trade["tranche_a_distribution_per_share"] == pytest.approx(10.0)
    assert trade["tranche_b_distribution_per_share"] == pytest.approx(10.0)
    assert trade["cash_distribution_return_pct"] == pytest.approx(10.0)
    # Raw ex-date gap stop is -15%, but the $10 cash payout lifts total return.
    assert trade["blended_return_pct"] == pytest.approx(-5.0)


def test_entry_on_ex_date_does_not_receive_distribution():
    distributions = (CashDistribution(ex_date=date(2025, 1, 3), amount_per_share=10.0),)
    bars = _bars(
        [
            (100.0, 100.0, 100.0, 100.0),
            (98.0, 99.0, 97.0, 98.0),
            (98.0, 99.0, 97.0, 98.0),
        ]
    )
    result = run_intrabar_backtest(
        bars,
        _params(),
        fixed_entry_price=98.0,
        fixed_entry_date="2025-01-03",
        distributions=distributions,
    )
    trade = result["trades"].iloc[0]
    assert trade["tranche_a_distribution_per_share"] == 0.0
    assert trade["tranche_b_distribution_per_share"] == 0.0
    assert trade["blended_return_pct"] == pytest.approx(0.0)


def test_only_open_tranche_receives_ex_date_distribution():
    distributions = (CashDistribution(ex_date=date(2025, 1, 6), amount_per_share=10.0),)
    bars = _bars(
        [
            (100.0, 100.0, 100.0, 100.0),
            (105.0, 122.0, 99.0, 121.0),
            (110.0, 115.0, 108.0, 112.0),
            (110.0, 115.0, 108.0, 112.0),
        ]
    )
    result = run_intrabar_backtest(
        bars,
        _params(),
        fixed_entry_price=100.0,
        distributions=distributions,
    )
    trade = result["trades"].iloc[0]
    assert trade["tranche_a_reason"] == "tranche_a_profit_target"
    assert trade["tranche_a_exit"] == pytest.approx(120.0)
    assert trade["tranche_a_distribution_per_share"] == 0.0
    assert trade["tranche_b_distribution_per_share"] == pytest.approx(10.0)
    assert trade["cash_distribution_return_pct"] == pytest.approx(4.0)
    # A: +20% * 0.6; B: (112 + 10)/100 - 1 = 22% * 0.4.
    assert trade["blended_return_pct"] == pytest.approx(20.8)


def test_tecl_default_table_credits_december_distribution():
    bars = _bars(
        [
            (100.0, 100.0, 100.0, 100.0),
            (80.0, 85.0, 79.0, 85.0),
        ]
    )
    bars.index = pd.DatetimeIndex(["2026-12-09", "2026-12-10"])
    result = run_intrabar_backtest(
        bars,
        TECL_LIVE_PRESET,
        fixed_entry_price=100.0,
        fixed_entry_date="2026-12-09",
    )
    trade = result["trades"].iloc[0]
    assert trade["tranche_a_reason"] == "tranche_a_gap_stop"
    assert trade["tranche_a_distribution_per_share"] == pytest.approx(19.56162)
    assert trade["tranche_b_distribution_per_share"] == pytest.approx(19.56162)
    # 5 bps slippage on the $80 gap fill, plus the $19.56162 cash distribution.
    assert trade["tranche_a_exit"] == pytest.approx(80.0 * 0.9995)
    assert trade["blended_return_pct"] == pytest.approx(-0.48, abs=0.01)


def test_tqqq_default_table_credits_quarterly_distribution():
    bars = _bars(
        [
            (100.0, 100.0, 100.0, 100.0),
            (99.9, 101.0, 99.0, 100.5),
        ]
    )
    bars.index = pd.DatetimeIndex(["2026-06-23", "2026-06-24"])
    result = run_intrabar_backtest(
        bars,
        TQQQ_LIVE_PRESET,
        fixed_entry_price=100.0,
        fixed_entry_date="2026-06-23",
    )
    trade = result["trades"].iloc[0]
    assert trade["tranche_a_reason"] == "open_mark_to_market"
    assert trade["tranche_b_reason"] == "open_mark_to_market"
    assert trade["tranche_a_distribution_per_share"] == pytest.approx(0.171229)
    assert trade["tranche_b_distribution_per_share"] == pytest.approx(0.171229)
    assert trade["cash_distribution_return_pct"] == pytest.approx(0.1712)
    assert trade["blended_return_pct"] == pytest.approx(0.67)


def test_duplicate_distribution_dates_are_rejected():
    with pytest.raises(ValueError, match="Duplicate"):
        TwoTrancheAdjustableStopStrategy(
            _params(),
            distributions=(
                CashDistribution(ex_date=date(2025, 1, 3), amount_per_share=1.0),
                CashDistribution(ex_date=date(2025, 1, 3), amount_per_share=2.0),
            ),
        )
