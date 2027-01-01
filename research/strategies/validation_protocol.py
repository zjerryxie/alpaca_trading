"""Chronological split and validation/OOS usage guards for research runs.

Pipeline roles: calibration is the assembly worker, validation is in-line QC
inside the iterative loop, and OOS is the single-use pre-shipment audit outside
the loop. In this repository an OOS pass clears Gate 2 evidence and advances to
paper trading; live promotion still requires the later gates.

This module turns the time-series validation rules into small, testable
helpers:

- partitions are strictly chronological: calibration -> validation -> OOS;
- each partition is a fixed date range of monthly-start sleeves;
- an embargo gap is required between the last sleeve end in one partition and
  the first sleeve start in the next partition;
- validation loops are logged with a configurable budget;
- after the discrete loop budget is exhausted, one continuous-search fallback
  is allowed inside ``4 < k < 12`` and ``0 <= w <= 1``;
- OOS consumption is recorded and blocked from reuse, and rejected experiments
  are blocked from OOS altogether.

The default split is tailored to the current daily-bar history
(2023-11-03 -> 2026-12-29) and the 3-month sleeve design. The OOS window starts
on 2027-01-01 and is not yet available in the local data, so it must remain
locked until fresh forward data arrives.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

DEFAULT_HOLDING_MONTHS = 3
DEFAULT_EMBARGO_MONTHS = 3
DEFAULT_VALIDATION_LOOP_BUDGET = 3
DEFAULT_CONTINUOUS_FALLBACK_BUDGET = 1
CONTINUOUS_K_MIN = 4.0
CONTINUOUS_K_MAX = 12.0
CONTINUOUS_W_MIN = 0.0
CONTINUOUS_W_MAX = 1.0
PROMOTE_DECISION = "promote_to_oos"
REJECT_DECISION = "reject_for_security"
DEFAULT_OOS_END = "2027-12-31"


@dataclass(frozen=True)
class SplitProtocol:
    """Fixed chronological date ranges for a sleeve-based research run."""

    name: str
    train_start: str
    train_end: str
    validation_start: str
    validation_end: str
    oos_start: str
    oos_end: str
    holding_months: int = DEFAULT_HOLDING_MONTHS
    embargo_months: int = DEFAULT_EMBARGO_MONTHS

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ContinuousSearchBounds:
    """Last-resort continuous search bounds for the blend stop parameters."""

    k_min: float = CONTINUOUS_K_MIN
    k_max: float = CONTINUOUS_K_MAX
    w_min: float = CONTINUOUS_W_MIN
    w_max: float = CONTINUOUS_W_MAX

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def validate(self) -> list[str]:
        errors: list[str] = []
        if self.k_min < 0.0:
            errors.append("k_min must be non-negative")
        if self.k_max <= self.k_min:
            errors.append("k_max must be greater than k_min")
        if self.w_min < 0.0 or self.w_max > 1.0:
            errors.append("w bounds must lie within [0, 1]")
        if self.w_max < self.w_min:
            errors.append("w_max must be on/after w_min")
        return errors

    def contains(self, k: float, w: float) -> bool:
        """Return True for ``k_min < k < k_max`` and ``w_min <= w <= w_max``."""
        return (
            self.k_min < float(k) < self.k_max
            and self.w_min <= float(w) <= self.w_max
        )


DEFAULT_CONTINUOUS_BOUNDS = ContinuousSearchBounds()


# Earliest usable sleeve is ~2024-05 after the 6-month VaR lookback from the
# 2023-11-03 data start. Validation is fixed through 2026-09; Oct-Dec 2026 is
# the post-validation embargo. Fresh OOS data starts 2027-01-01.
DEFAULT_SPLIT = SplitProtocol(
    name="research-3way-2024-05_to_2027-12",
    train_start="2024-05-01",
    train_end="2025-11-30",
    validation_start="2026-03-01",
    validation_end="2026-09-30",
    oos_start="2027-01-01",
    oos_end=DEFAULT_OOS_END,
)


def sleeve_periods(
    start_date: str,
    end_date: str,
    holding_months: int = DEFAULT_HOLDING_MONTHS,
) -> list[tuple[str, str]]:
    """Return monthly-start sleeve (start_period, end_period) pairs."""
    start = pd.Timestamp(start_date)
    end = pd.Timestamp(end_date)
    if end < start:
        return []
    max_period = end.to_period("M")
    periods: list[tuple[str, str]] = []
    for period in pd.period_range(start, end, freq="M"):
        end_period = period + (holding_months - 1)
        if end_period > max_period:
            continue
        periods.append((str(period), str(end_period)))
    return periods


def validate_split_protocol(
    split: SplitProtocol,
) -> list[str]:
    """Return split-contract errors; empty list means the split is valid."""
    errors: list[str] = []
    try:
        train_start = pd.Timestamp(split.train_start)
        train_end = pd.Timestamp(split.train_end)
        val_start = pd.Timestamp(split.validation_start)
        val_end = pd.Timestamp(split.validation_end)
        oos_start = pd.Timestamp(split.oos_start)
        oos_end = pd.Timestamp(split.oos_end)
    except Exception as exc:  # pragma: no cover - defensive date parse
        return [f"invalid date: {exc}"]
    if split.holding_months <= 0:
        errors.append("holding_months must be positive")
    if split.embargo_months < 0:
        errors.append("embargo_months must be non-negative")
    if not (train_start <= train_end):
        errors.append("training start must be on/before training end")
    if not (val_start <= val_end):
        errors.append("validation start must be on/before validation end")
    if not (oos_start <= oos_end):
        errors.append("OOS start must be on/before OOS end")
    if not (train_end < val_start):
        errors.append("validation must start after training data ends")
    if not (val_end < oos_start):
        errors.append("OOS must start after validation data ends")

    train_sleeves = sleeve_periods(
        split.train_start, split.train_end, split.holding_months
    )
    val_sleeves = sleeve_periods(
        split.validation_start, split.validation_end, split.holding_months
    )
    oos_sleeves = sleeve_periods(
        split.oos_start, split.oos_end, split.holding_months
    )
    if not train_sleeves:
        errors.append("training has no full sleeves")
    if not val_sleeves:
        errors.append("validation has no full sleeves")
    if not oos_sleeves:
        errors.append("OOS has no full sleeves")

    def _gap_months(end_period: str, next_start_period: str) -> int:
        end_p = pd.Period(end_period, freq="M")
        next_p = pd.Period(next_start_period, freq="M")
        # Full calendar months strictly between the sleeve end month and the
        # next partition's first start month.
        return (next_p - end_p).n - 1

    if train_sleeves and val_sleeves:
        gap = _gap_months(train_sleeves[-1][1], val_sleeves[0][0])
        if gap < split.embargo_months:
            errors.append(
                f"training->validation embargo too short: {gap} months < "
                f"{split.embargo_months}"
            )
    if val_sleeves and oos_sleeves:
        gap = _gap_months(val_sleeves[-1][1], oos_sleeves[0][0])
        if gap < split.embargo_months:
            errors.append(
                f"validation->OOS embargo too short: {gap} months < "
                f"{split.embargo_months}"
            )
    return errors


def protocol_summary(split: SplitProtocol = DEFAULT_SPLIT) -> dict[str, Any]:
    """Return sleeve counts and embargo checks for the protocol."""
    train = sleeve_periods(split.train_start, split.train_end, split.holding_months)
    val = sleeve_periods(
        split.validation_start, split.validation_end, split.holding_months
    )
    oos = sleeve_periods(split.oos_start, split.oos_end, split.holding_months)
    return {
        "split": split.to_dict(),
        "errors": validate_split_protocol(split),
        "calibration_sleeves": train,
        "validation_sleeves": val,
        "oos_sleeves": oos,
        "continuous_fallback": {
            "bounds": DEFAULT_CONTINUOUS_BOUNDS.to_dict(),
            "budget": DEFAULT_CONTINUOUS_FALLBACK_BUDGET,
        },
        "reject_rule": (
            "After the last-resort continuous calibration, reject the strategy "
            "for that security if validation fails to beat buy-and-hold or has "
            "a negative mean return; do not open OOS."
        ),
    }


def _default_state(
    budget: int = DEFAULT_VALIDATION_LOOP_BUDGET,
    continuous_budget: int = DEFAULT_CONTINUOUS_FALLBACK_BUDGET,
) -> dict[str, Any]:
    return {
        "validation_loop_budget": int(budget),
        "continuous_fallback_budget": int(continuous_budget),
        "experiments": {},
    }


def _experiment(state: dict[str, Any], experiment_id: str) -> dict[str, Any]:
    exp = state.setdefault("experiments", {}).setdefault(
        experiment_id,
        {
            "validation_trials": [],
            "continuous_trials": [],
            "oos_consumed": False,
            "oos_trials": [],
            "decision": None,
            "next_step_blocked": False,
        },
    )
    exp.setdefault("validation_trials", [])
    exp.setdefault("continuous_trials", [])
    exp.setdefault("oos_consumed", False)
    exp.setdefault("oos_trials", [])
    exp.setdefault("decision", None)
    exp.setdefault("next_step_blocked", False)
    return exp


def load_state(path: str | Path) -> dict[str, Any]:
    state_path = Path(path)
    if not state_path.exists():
        return _default_state()
    state = json.loads(state_path.read_text())
    state.setdefault("validation_loop_budget", DEFAULT_VALIDATION_LOOP_BUDGET)
    state.setdefault(
        "continuous_fallback_budget", DEFAULT_CONTINUOUS_FALLBACK_BUDGET
    )
    state.setdefault("experiments", {})
    return state


def _save_state(path: str | Path, state: dict[str, Any]) -> None:
    state_path = Path(path)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")


def _now_utc() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def record_validation_trial(
    path: str | Path,
    *,
    experiment_id: str,
    design_id: str,
    split_name: str,
    metrics: dict[str, Any],
    notes: str = "",
    budget: int = DEFAULT_VALIDATION_LOOP_BUDGET,
) -> int:
    """Log one validation-loop iteration; return the loop number.

    The validation window stays fixed; the loop budget limits how many times
    design/rule changes may be compared against it during exploratory research.
    """
    state_path = Path(path)
    state = load_state(state_path) if state_path.exists() else _default_state(budget)
    state.setdefault("validation_loop_budget", int(budget))
    exp = _experiment(state, experiment_id)
    if exp.get("next_step_blocked"):
        raise ValueError(
            f"Experiment {experiment_id} is rejected for this security; "
            "start a new design/security instead."
        )
    used = len(exp["validation_trials"])
    limit = int(state.get("validation_loop_budget", budget))
    if used >= limit:
        raise ValueError(
            f"Validation loop budget exhausted for {experiment_id}: "
            f"{used}/{limit} used. Use continuous fallback or freeze/reject."
        )
    trial_no = used + 1
    exp["validation_trials"].append(
        {
            "trial": trial_no,
            "timestamp_utc": _now_utc(),
            "design_id": design_id,
            "split_name": split_name,
            "metrics": metrics,
            "notes": notes,
        }
    )
    _save_state(path, state)
    return trial_no


def record_continuous_fallback(
    path: str | Path,
    *,
    experiment_id: str,
    design_id: str,
    split_name: str,
    k: float,
    w: float,
    metrics: dict[str, Any],
    notes: str = "",
    bounds: ContinuousSearchBounds = DEFAULT_CONTINUOUS_BOUNDS,
    budget: int = DEFAULT_CONTINUOUS_FALLBACK_BUDGET,
) -> int:
    """Log the last-resort continuous-search trial after the discrete loop.

    The search bounds default to ``4 < k < 12`` and ``0 <= w <= 1``.
    """
    errors = bounds.validate()
    if errors:
        raise ValueError("Invalid continuous bounds: " + "; ".join(errors))
    if not bounds.contains(k, w):
        raise ValueError(
            f"Continuous candidate (k={k}, w={w}) is outside bounds "
            f"k_min={bounds.k_min}, k_max={bounds.k_max}, "
            f"w_min={bounds.w_min}, w_max={bounds.w_max}."
        )
    state_path = Path(path)
    state = (
        load_state(state_path)
        if state_path.exists()
        else _default_state(DEFAULT_VALIDATION_LOOP_BUDGET, budget)
    )
    state.setdefault("continuous_fallback_budget", int(budget))
    exp = _experiment(state, experiment_id)
    if exp.get("next_step_blocked"):
        raise ValueError(
            f"Experiment {experiment_id} is rejected for this security; "
            "start a new design/security instead."
        )
    discrete_limit = int(
        state.get("validation_loop_budget", DEFAULT_VALIDATION_LOOP_BUDGET)
    )
    if len(exp["validation_trials"]) < discrete_limit:
        raise ValueError(
            "Continuous fallback is a last resort: exhaust the discrete "
            f"validation loop first ({len(exp['validation_trials'])}/"
            f"{discrete_limit} used)."
        )
    used = len(exp["continuous_trials"])
    limit = int(state.get("continuous_fallback_budget", budget))
    if used >= limit:
        raise ValueError(
            f"Continuous fallback budget exhausted for {experiment_id}: "
            f"{used}/{limit} used. Reject the strategy or use a new security/"
            "design."
        )
    trial_no = used + 1
    exp["continuous_trials"].append(
        {
            "trial": trial_no,
            "timestamp_utc": _now_utc(),
            "stage": "continuous_fallback",
            "design_id": design_id,
            "split_name": split_name,
            "k": float(k),
            "w": float(w),
            "metrics": metrics,
            "notes": notes,
        }
    )
    _save_state(path, state)
    return trial_no


def evaluate_validation_gate(
    metrics: dict[str, Any],
    *,
    min_excess_pp: float = 0.0,
    min_return_pct: float = 0.0,
) -> dict[str, Any]:
    """Evaluate the post-validation gate.

    Promote only if the validation mean excess return beats buy-and-hold
    (``> min_excess_pp``) and the mean validation return is not a loss
    (``>= min_return_pct``). Otherwise reject for this security.
    """
    if "mean_excess_pp" not in metrics or "mean_return_pct" not in metrics:
        raise ValueError(
            "metrics must include mean_excess_pp and mean_return_pct"
        )
    excess = float(metrics["mean_excess_pp"])
    mean_return = float(metrics["mean_return_pct"])
    reasons: list[str] = []
    if excess <= min_excess_pp:
        reasons.append(
            f"validation does not beat buy-and-hold: "
            f"excess={excess:+.3f}pp <= {min_excess_pp:+.3f}pp"
        )
    if mean_return < min_return_pct:
        reasons.append(
            f"validation mean return is a loss: "
            f"{mean_return:+.3f}% < {min_return_pct:+.3f}%"
        )
    passed = len(reasons) == 0
    return {
        "passed": passed,
        "decision": PROMOTE_DECISION if passed else REJECT_DECISION,
        "reasons": reasons,
    }


def record_validation_decision(
    path: str | Path,
    *,
    experiment_id: str,
    metrics: dict[str, Any],
    notes: str = "",
    min_excess_pp: float = 0.0,
    min_return_pct: float = 0.0,
) -> dict[str, Any]:
    """Apply and persist the validation gate decision for an experiment."""
    gate = evaluate_validation_gate(
        metrics,
        min_excess_pp=min_excess_pp,
        min_return_pct=min_return_pct,
    )
    state_path = Path(path)
    state = load_state(state_path) if state_path.exists() else _default_state()
    exp = _experiment(state, experiment_id)
    exp["decision"] = gate["decision"]
    exp["next_step_blocked"] = not gate["passed"]
    exp["decision_metrics"] = dict(metrics)
    exp["decision_reasons"] = gate["reasons"]
    exp["decision_notes"] = notes
    exp["decision_timestamp_utc"] = _now_utc()
    _save_state(path, state)
    return gate


def consume_oos(
    path: str | Path,
    *,
    experiment_id: str,
    design_id: str,
    split_name: str,
    metrics: dict[str, Any],
    notes: str = "",
) -> None:
    """Record the single permitted OOS evaluation for an experiment."""
    state = load_state(path)
    exp = _experiment(state, experiment_id)
    if exp.get("next_step_blocked") or exp.get("decision") == REJECT_DECISION:
        raise ValueError(
            f"Experiment {experiment_id} was rejected for this security; "
            "OOS is locked and the strategy must not proceed."
        )
    if exp.get("decision") != PROMOTE_DECISION:
        raise ValueError(
            f"OOS locked for {experiment_id}: record a promote decision after "
            "the calibration-validation loop passes."
        )
    if exp.get("oos_consumed"):
        raise ValueError(
            f"OOS already consumed for {experiment_id}; it is a one-way door. "
            "Use fresh forward OOS data for any revised design."
        )
    exp["oos_consumed"] = True
    exp["oos_trials"].append(
        {
            "timestamp_utc": _now_utc(),
            "design_id": design_id,
            "split_name": split_name,
            "metrics": metrics,
            "notes": notes,
        }
    )
    _save_state(path, state)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--state", default="reports/research/validation_state.json"
    )
    args = parser.parse_args()
    summary = protocol_summary()
    print(json.dumps(summary, indent=2))
    if summary["errors"]:
        print("PROTOCOL INVALID")
        return 1
    print("PROTOCOL VALID")
    print(f"state path: {args.state}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
