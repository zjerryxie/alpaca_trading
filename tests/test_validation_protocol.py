"""Tests for the chronological research split and loop/OOS guards."""

from __future__ import annotations

import pytest

from research.strategies.validation_protocol import (
    DEFAULT_CONTINUOUS_BOUNDS,
    DEFAULT_SPLIT,
    REJECT_DECISION,
    ContinuousSearchBounds,
    SplitProtocol,
    consume_oos,
    evaluate_validation_gate,
    load_state,
    protocol_summary,
    record_continuous_fallback,
    record_validation_decision,
    record_validation_trial,
    sleeve_periods,
    validate_split_protocol,
)


def test_default_split_is_chronological_with_embargo():
    summary = protocol_summary()
    assert summary["errors"] == []
    split = DEFAULT_SPLIT
    assert split.train_end < split.validation_start
    assert split.validation_end < split.oos_start
    assert summary["calibration_sleeves"]
    assert summary["validation_sleeves"]
    assert summary["oos_sleeves"]

    train_end = summary["calibration_sleeves"][-1][1]
    val_start = summary["validation_sleeves"][0][0]
    assert train_end == "2025-11"
    assert val_start == "2026-03"
    assert summary["validation_sleeves"][-1][1] == "2026-09"
    assert summary["oos_sleeves"][0][0] == "2027-01"
    assert summary["continuous_fallback"]["bounds"] == {
        "k_min": 4.0,
        "k_max": 12.0,
        "w_min": 0.0,
        "w_max": 1.0,
    }
    assert summary["continuous_fallback"]["budget"] == 1
    assert "reject" in summary["reject_rule"].lower()


def test_overlapping_sleeves_are_rejected_by_embargo_check():
    overlapping = SplitProtocol(
        name="bad-overlap",
        train_start="2025-01-01",
        train_end="2026-06-30",
        validation_start="2026-07-01",
        validation_end="2026-09-30",
        oos_start="2026-10-01",
        oos_end="2026-12-31",
    )
    errors = validate_split_protocol(overlapping)
    assert any("embargo too short" in error for error in errors)
    # The last training sleeve ends 2026-06 and validation starts 2026-07:
    # adjacent, with no embargo month between them.
    train = sleeve_periods("2025-01-01", "2026-06-30")
    val = sleeve_periods("2026-07-01", "2026-09-30")
    assert train[-1][1] == "2026-06"
    assert val[0][0] == "2026-07"


def test_validation_loops_are_logged_and_budgeted(tmp_path):
    state_path = tmp_path / "validation_state.json"
    for trial in range(1, 3):
        result = record_validation_trial(
            state_path,
            experiment_id="mu-blend",
            design_id=f"design-v{trial}",
            split_name=DEFAULT_SPLIT.name,
            metrics={"excess_pp": float(trial)},
            budget=2,
        )
        assert result == trial

    with pytest.raises(ValueError, match="budget exhausted"):
        record_validation_trial(
            state_path,
            experiment_id="mu-blend",
            design_id="design-v3",
            split_name=DEFAULT_SPLIT.name,
            metrics={"excess_pp": 3.0},
            budget=2,
        )

    state = load_state(state_path)
    exp = state["experiments"]["mu-blend"]
    assert len(exp["validation_trials"]) == 2
    assert exp["oos_consumed"] is False


def test_oos_is_a_one_way_door(tmp_path):
    state_path = tmp_path / "validation_state.json"
    gate = record_validation_decision(
        state_path,
        experiment_id="mu-blend",
        metrics={"mean_excess_pp": 1.0, "mean_return_pct": 5.0},
    )
    assert gate["passed"] is True
    consume_oos(
        state_path,
        experiment_id="mu-blend",
        design_id="frozen-v1",
        split_name=DEFAULT_SPLIT.name,
        metrics={"excess_pp": 1.0},
    )
    with pytest.raises(ValueError, match="OOS already consumed"):
        consume_oos(
            state_path,
            experiment_id="mu-blend",
            design_id="revised-v2",
            split_name=DEFAULT_SPLIT.name,
            metrics={"excess_pp": 2.0},
        )
    state = load_state(state_path)
    assert state["experiments"]["mu-blend"]["oos_consumed"] is True
    assert len(state["experiments"]["mu-blend"]["oos_trials"]) == 1


def test_continuous_fallback_bounds_are_strict_for_k_and_inclusive_for_w():
    assert DEFAULT_CONTINUOUS_BOUNDS.validate() == []
    assert DEFAULT_CONTINUOUS_BOUNDS.contains(4.01, 0.0)
    assert DEFAULT_CONTINUOUS_BOUNDS.contains(11.99, 1.0)
    assert not DEFAULT_CONTINUOUS_BOUNDS.contains(4.0, 0.5)
    assert not DEFAULT_CONTINUOUS_BOUNDS.contains(12.0, 0.5)
    assert not DEFAULT_CONTINUOUS_BOUNDS.contains(8.0, -0.01)
    assert not DEFAULT_CONTINUOUS_BOUNDS.contains(8.0, 1.01)
    bad = ContinuousSearchBounds(k_min=12.0, k_max=4.0)
    assert any("k_max" in error for error in bad.validate())


def test_continuous_fallback_is_last_resort_and_budgeted(tmp_path):
    state_path = tmp_path / "validation_state.json"
    with pytest.raises(ValueError, match="last resort"):
        record_continuous_fallback(
            state_path,
            experiment_id="mu-blend",
            design_id="continuous-v1",
            split_name=DEFAULT_SPLIT.name,
            k=8.0,
            w=0.5,
            metrics={},
            budget=1,
        )

    record_validation_trial(
        state_path,
        experiment_id="mu-blend",
        design_id="discrete-v1",
        split_name=DEFAULT_SPLIT.name,
        metrics={},
        budget=1,
    )
    with pytest.raises(ValueError, match="outside bounds"):
        record_continuous_fallback(
            state_path,
            experiment_id="mu-blend",
            design_id="continuous-out-of-bounds",
            split_name=DEFAULT_SPLIT.name,
            k=4.0,
            w=0.5,
            metrics={},
            budget=1,
        )
    assert (
        record_continuous_fallback(
            state_path,
            experiment_id="mu-blend",
            design_id="continuous-v1",
            split_name=DEFAULT_SPLIT.name,
            k=8.0,
            w=0.5,
            metrics={"val_excess_pp": 0.1},
            budget=1,
        )
        == 1
    )
    with pytest.raises(ValueError, match="Continuous fallback budget exhausted"):
        record_continuous_fallback(
            state_path,
            experiment_id="mu-blend",
            design_id="continuous-v2",
            split_name=DEFAULT_SPLIT.name,
            k=9.0,
            w=0.5,
            metrics={},
            budget=1,
        )


def test_validation_gate_rejects_weak_result_and_blocks_oos(tmp_path):
    reject_excess = evaluate_validation_gate(
        {"mean_excess_pp": 0.0, "mean_return_pct": 5.0}
    )
    assert reject_excess["passed"] is False
    assert reject_excess["decision"] == REJECT_DECISION
    assert any("does not beat" in reason for reason in reject_excess["reasons"])

    reject_loss = evaluate_validation_gate(
        {"mean_excess_pp": 1.0, "mean_return_pct": -0.1}
    )
    assert reject_loss["passed"] is False
    assert any("is a loss" in reason for reason in reject_loss["reasons"])

    state_path = tmp_path / "validation_state.json"
    gate = record_validation_decision(
        state_path,
        experiment_id="mu-blend",
        metrics={"mean_excess_pp": -1.0, "mean_return_pct": 4.0},
    )
    assert gate["decision"] == REJECT_DECISION
    with pytest.raises(ValueError, match="rejected for this security"):
        consume_oos(
            state_path,
            experiment_id="mu-blend",
            design_id="frozen-v1",
            split_name=DEFAULT_SPLIT.name,
            metrics={},
        )
    state = load_state(state_path)
    assert state["experiments"]["mu-blend"]["next_step_blocked"] is True
