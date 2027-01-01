"""Central pipeline registry loader, validator and CLI.

The registry is the canonical machine-readable record of every strategy
pipeline moving through
``research -> backtest -> paper -> live -> live_production``. Policy lives
in ``governance/pipelines.md``; gate criteria live in
``governance/validation-gates.md``.
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from governance.strategy_universe import (
    StrategyUniverseError,
    family_numbers,
    load_strategy_universe,
    validate_strategy_universe,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REGISTRY_PATH = REPO_ROOT / "governance" / "pipelines" / "registry.json"
DEFAULT_ALLOCATION_POLICIES_PATH = REPO_ROOT / "governance" / "allocations" / "policies.json"

STAGES = ("research", "backtest", "paper", "live", "live_production")
SCHEMA_VERSION = 4
LEVERAGED_REQUIRED_STRESS_SCENARIOS = ("2020_covid_crash", "2022_bear")
TRIAL_ADJUSTMENT_METHODS = (
    "not_set",
    "not_disclosed_legacy",
    "not_applicable",
    "deflated_sharpe",
    "bonferroni",
    "benjamini_hochberg",
    "other",
)
DAILY_RISK_MEASURES = ("var", "expected_shortfall")
LIVE_MONITORING_STATUSES = ("not_configured", "configured")
KILL_SWITCH_MODES = ("manual", "automated")
DEMOTION_PATH = ("scale_down", "gate4_incubation", "gate3_paper")
LIFECYCLE_STATUSES = ("active", "on_hold", "blocked", "completed", "retired")
STAGE_STATUSES = (
    "not_started",
    "active",
    "on_hold",
    "gate_passed",
    "failed",
    "completed",
)
GATE_STATUSES = ("not_evaluated", "pending", "passed", "failed")
GATE_OUTCOMES = ("go", "no_go", "hold")
ISSUE_SEVERITIES = ("low", "medium", "high", "critical")
ISSUE_STATUSES = ("open", "mitigated", "closed")

_PIPELINE_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_PIPELINE_REQUIRED = (
    "id",
    "name",
    "summary",
    "lifecycle_status",
    "current_stage",
    "next_step",
    "registered_at",
    "updated_at",
    "strategy_families",
    "scope",
    "asset_allocation_policy",
    "allocation_tolerance_band_pct_points",
    "allocation_tolerance_status",
    "risk_limits",
    "allocation_events",
    "instrument_risk_profile",
    "live_monitoring",
    "research_design",
    "source_paths",
    "stages",
)
_STAGE_REQUIRED = ("status", "updated_at", "gate", "performance", "issues", "risk_events", "risk_assessment_status", "notes")
_GATE_REQUIRED = (
    "status",
    "outcome",
    "decided_at",
    "decision_id",
    "decision_path",
    "summary",
)
_ISSUE_REQUIRED = (
    "id",
    "severity",
    "status",
    "summary",
    "opened_at",
    "resolved_at",
)


_REGISTRY_DEFAULT_FIELDS = (
    "asset_allocation_policy",
    "allocation_tolerance_band_pct_points",
    "allocation_tolerance_status",
    "investment_universe",
)


class RegistryError(ValueError):
    """Raised when the pipeline registry cannot be loaded or validated."""


def resolve_pipeline_defaults(
    pipeline: dict[str, Any],
    registry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return a copy of *pipeline* with omitted registration fields defaulted.

    ``registry`` may be a full registry (with a top-level ``defaults`` object) or
    the defaults object itself. Explicit pipeline values always win. The resolved
    fields are allocation policy, allocation tolerance band/status, and the
    investment universe in ``scope``; scope is created when absent.
    """
    resolved = copy.deepcopy(pipeline)
    defaults: dict[str, Any] = {}
    if isinstance(registry, dict):
        candidate = registry.get("defaults", registry)
        if isinstance(candidate, dict):
            defaults = candidate

    if not resolved.get("asset_allocation_policy"):
        resolved["asset_allocation_policy"] = defaults.get("asset_allocation_policy")
    if resolved.get("allocation_tolerance_band_pct_points") is None:
        resolved["allocation_tolerance_band_pct_points"] = defaults.get(
            "allocation_tolerance_band_pct_points"
        )
    if not resolved.get("allocation_tolerance_status"):
        resolved["allocation_tolerance_status"] = defaults.get(
            "allocation_tolerance_status", "pending_approval"
        )
    scope = resolved.get("scope")
    if scope is None:
        scope = {}
        resolved["scope"] = scope
    if isinstance(scope, dict) and not scope.get("universe"):
        scope["universe"] = defaults.get("investment_universe")
    return resolved


def load_registry(path: str | Path | None = None) -> dict[str, Any]:
    """Load the JSON pipeline registry from *path* (default: central registry)."""
    registry_path = Path(path) if path is not None else DEFAULT_REGISTRY_PATH
    try:
        raw = registry_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RegistryError(f"Cannot read registry {registry_path}: {exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RegistryError(f"Registry {registry_path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise RegistryError(f"Registry {registry_path} must be a JSON object.")
    return data


def get_pipeline(registry: dict[str, Any], pipeline_id: str) -> dict[str, Any]:
    """Return one pipeline record by id."""
    for pipeline in registry.get("pipelines", []):
        if isinstance(pipeline, dict) and pipeline.get("id") == pipeline_id:
            return pipeline
    raise KeyError(f"Unknown pipeline id: {pipeline_id}")


def _is_date(value: Any) -> bool:
    if not isinstance(value, str) or not _DATE_RE.fullmatch(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def _is_nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _path_exists(repo_root: Path, rel_path: str) -> bool:
    candidate = Path(rel_path)
    if candidate.is_absolute():
        return False
    return (repo_root / candidate).exists()


def _validate_gate(
    gate: Any,
    where: str,
    errors: list[str],
    repo_root: Path,
    check_paths: bool,
) -> None:
    if not isinstance(gate, dict):
        errors.append(f"{where}: gate must be an object.")
        return
    for field in _GATE_REQUIRED:
        if field not in gate:
            errors.append(f"{where}: gate missing required field '{field}'.")
    status = gate.get("status")
    outcome = gate.get("outcome")
    if status not in GATE_STATUSES:
        errors.append(f"{where}: invalid gate.status {status!r}.")
        return
    if outcome is not None and outcome not in GATE_OUTCOMES:
        errors.append(f"{where}: invalid gate.outcome {outcome!r}.")
    decided_at = gate.get("decided_at")
    if decided_at is not None and not _is_date(decided_at):
        errors.append(f"{where}: gate.decided_at must be YYYY-MM-DD or null.")
    decision_id = gate.get("decision_id")
    decision_path = gate.get("decision_path")
    if decision_id is not None and not _is_nonempty_str(decision_id):
        errors.append(f"{where}: gate.decision_id must be a non-empty string or null.")
    if decision_path is not None and not _is_nonempty_str(decision_path):
        errors.append(f"{where}: gate.decision_path must be a non-empty string or null.")
    if not _is_nonempty_str(gate.get("summary")):
        errors.append(f"{where}: gate.summary must be a non-empty string.")

    if status == "passed":
        if outcome != "go":
            errors.append(f"{where}: passed gate requires outcome 'go'.")
        if not _is_date(decided_at):
            errors.append(f"{where}: passed gate requires decided_at date.")
        if not _is_nonempty_str(decision_id):
            errors.append(f"{where}: passed gate requires decision_id.")
        if not _is_nonempty_str(decision_path):
            errors.append(f"{where}: passed gate requires decision_path.")
        else:
            if not decision_path.startswith("docs/decisions/"):
                errors.append(
                    f"{where}: passed gate decision_path must live under docs/decisions/."
                )
            if check_paths and not _path_exists(repo_root, decision_path):
                errors.append(f"{where}: decision_path does not exist: {decision_path}.")
    elif status == "failed":
        if outcome != "no_go":
            errors.append(f"{where}: failed gate requires outcome 'no_go'.")
        if decided_at is not None and not _is_date(decided_at):
            errors.append(f"{where}: failed gate decided_at must be a date.")
    elif status == "pending":
        if outcome not in (None, "hold"):
            errors.append(f"{where}: pending gate outcome must be null or 'hold'.")
    elif status == "not_evaluated":
        if outcome is not None:
            errors.append(f"{where}: not_evaluated gate outcome must be null.")

    if _is_nonempty_str(decision_path) and check_paths:
        if not _path_exists(repo_root, decision_path):
            errors.append(f"{where}: decision_path does not exist: {decision_path}.")


def _validate_stage(
    stage: Any,
    stage_name: str,
    where: str,
    errors: list[str],
    repo_root: Path,
    check_paths: bool,
    seen_issue_ids: set[str],
) -> None:
    if not isinstance(stage, dict):
        errors.append(f"{where}: stage must be an object.")
        return
    for field in _STAGE_REQUIRED:
        if field not in stage:
            errors.append(f"{where}: missing required field '{field}'.")
    status = stage.get("status")
    if status not in STAGE_STATUSES:
        errors.append(f"{where}: invalid stage status {status!r}.")
    if not _is_date(stage.get("updated_at")):
        errors.append(f"{where}: updated_at must be YYYY-MM-DD.")
    if stage.get("risk_assessment_status") not in ("not_run", "assessed", "not_assessed_legacy"):
        errors.append(f"{where}: invalid risk_assessment_status.")
    if stage.get("risk_assessment_status") == "not_assessed_legacy" and stage_name not in ("backtest", "paper"):
        errors.append(f"{where}: legacy risk assessment is only valid for historical backtest/paper stages.")
    if stage.get("risk_assessment_status") == "assessed" and not isinstance(stage.get("risk_events"), list):
        errors.append(f"{where}: assessed risk requires risk_events list.")

    gate = stage.get("gate")
    _validate_gate(gate, where, errors, repo_root, check_paths)
    gate_status = gate.get("status") if isinstance(gate, dict) else None

    if status == "not_started" and gate_status != "not_evaluated":
        errors.append(f"{where}: not_started stage must have a not_evaluated gate.")
    if status in ("gate_passed", "completed") and gate_status != "passed":
        errors.append(f"{where}: stage status {status!r} requires a passed gate.")
    if status == "failed" and gate_status != "failed":
        errors.append(f"{where}: failed stage requires a failed gate.")
    if gate_status == "passed" and status not in ("gate_passed", "completed"):
        errors.append(
            f"{where}: passed gate requires stage status gate_passed or completed."
        )
    if status in ("active", "on_hold") and gate_status not in ("not_evaluated", "pending"):
        errors.append(
            f"{where}: stage status {status!r} requires a not_evaluated or pending gate."
        )

    performance = stage.get("performance")
    if not isinstance(performance, dict):
        errors.append(f"{where}: performance must be an object.")
    else:
        for field in ("metrics", "report_paths", "notes"):
            if field not in performance:
                errors.append(f"{where}: performance missing '{field}'.")
        if not isinstance(performance.get("metrics"), dict):
            errors.append(f"{where}: performance.metrics must be an object.")
        report_paths = performance.get("report_paths")
        if not isinstance(report_paths, list) or not all(
            _is_nonempty_str(item) for item in report_paths
        ):
            errors.append(f"{where}: performance.report_paths must be a list of strings.")
        if not isinstance(performance.get("notes"), str):
            errors.append(f"{where}: performance.notes must be a string.")

    issues = stage.get("issues")
    if not isinstance(issues, list):
        errors.append(f"{where}: issues must be a list.")
    else:
        for idx, issue in enumerate(issues):
            issue_where = f"{where}.issues[{idx}]"
            if not isinstance(issue, dict):
                errors.append(f"{issue_where}: issue must be an object.")
                continue
            for field in _ISSUE_REQUIRED:
                if field not in issue:
                    errors.append(f"{issue_where}: missing required field '{field}'.")
            issue_id = issue.get("id")
            if not _is_nonempty_str(issue_id):
                errors.append(f"{issue_where}: id must be a non-empty string.")
            elif issue_id in seen_issue_ids:
                errors.append(f"{issue_where}: duplicate issue id '{issue_id}'.")
            else:
                seen_issue_ids.add(issue_id)
            if issue.get("severity") not in ISSUE_SEVERITIES:
                errors.append(f"{issue_where}: invalid severity {issue.get('severity')!r}.")
            issue_status = issue.get("status")
            if issue_status not in ISSUE_STATUSES:
                errors.append(f"{issue_where}: invalid status {issue_status!r}.")
            if not _is_nonempty_str(issue.get("summary")):
                errors.append(f"{issue_where}: summary must be a non-empty string.")
            if not _is_date(issue.get("opened_at")):
                errors.append(f"{issue_where}: opened_at must be YYYY-MM-DD.")
            resolved_at = issue.get("resolved_at")
            if issue_status == "closed":
                if not _is_date(resolved_at):
                    errors.append(f"{issue_where}: closed issue requires resolved_at date.")
            elif resolved_at is not None:
                errors.append(f"{issue_where}: non-closed issue must have null resolved_at.")

    if not isinstance(stage.get("notes"), str):
        errors.append(f"{where}: notes must be a string.")


def _validate_risk_limits(risk_limits: Any, where: str, errors: list[str]) -> None:
    if not isinstance(risk_limits, dict):
        errors.append(f"{where}: risk_limits must be an object.")
        return
    if risk_limits.get("status") not in ("pending_approval", "approved"):
        errors.append(f"{where}: risk_limits.status must be pending_approval or approved.")
    budget = risk_limits.get("capital_budget_usd")
    if budget is not None and (not _is_number(budget) or budget <= 0):
        errors.append(f"{where}: capital_budget_usd must be positive or null.")
    sleeves = risk_limits.get("capital_sleeves")
    if sleeves is not None:
        if not isinstance(sleeves, dict) or not sleeves:
            errors.append(f"{where}: capital_sleeves must be a non-empty object.")
        else:
            sleeve_total = 0.0
            sleeve_total_valid = True
            for symbol, amount in sleeves.items():
                if not _is_nonempty_str(symbol):
                    errors.append(f"{where}: capital_sleeves keys must be non-empty symbols.")
                if not _is_number(amount) or amount <= 0:
                    errors.append(
                        f"{where}: capital_sleeves[{symbol!r}] must be a positive number."
                    )
                    sleeve_total_valid = False
                else:
                    sleeve_total += float(amount)
            if (
                _is_number(budget)
                and sleeve_total_valid
                and sleeve_total > float(budget) + 1e-9
            ):
                errors.append(
                    f"{where}: capital_sleeves total must not exceed capital_budget_usd."
                )
    daily_var = risk_limits.get("daily_var")
    if not isinstance(daily_var, dict):
        errors.append(f"{where}: daily_var must be an object.")
    else:
        measure = daily_var.get("measure", "var")
        if measure not in DAILY_RISK_MEASURES:
            errors.append(
                f"{where}: daily_var.measure must be one of {list(DAILY_RISK_MEASURES)}."
            )
        if daily_var.get("method") not in ("historical", "parametric", "monte_carlo"):
            errors.append(f"{where}: daily_var.method is invalid.")
        confidence = daily_var.get("confidence_pct")
        if not _is_number(confidence) or not 0 < confidence < 100:
            errors.append(f"{where}: daily_var.confidence_pct must be between 0 and 100.")
        if daily_var.get("horizon_trading_days") != 1:
            errors.append(f"{where}: daily_var.horizon_trading_days must be 1.")
        lookback = daily_var.get("lookback_trading_days")
        if not _is_number(lookback) or lookback < 60:
            errors.append(f"{where}: daily_var lookback must be at least 60 trading days.")
        limit = daily_var.get("max_loss_pct_capital")
        if limit is not None and (not _is_number(limit) or not 0 < limit <= 100):
            errors.append(f"{where}: daily risk limit must be a positive percentage or null.")
    drawdown = risk_limits.get("rolling_drawdown")
    if not isinstance(drawdown, dict):
        errors.append(f"{where}: rolling_drawdown must be an object.")
    else:
        if drawdown.get("window_trading_days") != 21:
            errors.append(f"{where}: rolling_drawdown window must be 21 trading days.")
        limit = drawdown.get("max_loss_pct_capital")
        if limit is not None and (not _is_number(limit) or not 0 < limit <= 100):
            errors.append(f"{where}: rolling drawdown limit must be a positive percentage or null.")
    max_drawdown = risk_limits.get("max_drawdown")
    if max_drawdown is not None:
        if not isinstance(max_drawdown, dict):
            errors.append(f"{where}: max_drawdown must be an object.")
        else:
            pct_limit = max_drawdown.get("limit_pct_allocated_capital")
            usd_limit = max_drawdown.get("limit_usd_per_symbol")
            if pct_limit is None and usd_limit is None:
                errors.append(
                    f"{where}: max_drawdown must set limit_pct_allocated_capital "
                    "or limit_usd_per_symbol."
                )
            if pct_limit is not None and (
                not _is_number(pct_limit) or not 0 < pct_limit <= 100
            ):
                errors.append(
                    f"{where}: max_drawdown.limit_pct_allocated_capital must be a "
                    "positive percentage or null."
                )
            if usd_limit is not None and (
                not _is_number(usd_limit) or usd_limit <= 0
            ):
                errors.append(
                    f"{where}: max_drawdown.limit_usd_per_symbol must be a positive number or null."
                )
            for field in ("scope", "basis"):
                value = max_drawdown.get(field)
                if value is not None and not _is_nonempty_str(value):
                    errors.append(f"{where}: max_drawdown.{field} must be a non-empty string.")
    exposure = risk_limits.get("exposure_limits")
    if not isinstance(exposure, dict):
        errors.append(f"{where}: exposure_limits must be an object.")
    else:
        for field in (
            "max_gross_exposure_pct",
            "max_single_security_exposure_pct",
            "max_single_issuer_exposure_pct",
        ):
            value = exposure.get(field)
            if value is not None and (not _is_number(value) or not 0 < value <= 100):
                errors.append(f"{where}: {field} must be in (0, 100] or null.")


def _validate_risk_events(events: Any, where: str, errors: list[str]) -> None:
    if not isinstance(events, list):
        errors.append(f"{where}: risk_events must be a list.")
        return
    required = ("event_id", "occurred_at", "metric", "threshold", "observed", "alert_message", "alert_status", "alert_channel", "review_status")
    for index, event in enumerate(events):
        event_where = f"{where}[{index}]"
        if not isinstance(event, dict):
            errors.append(f"{event_where}: risk event must be an object.")
            continue
        for field in required:
            if field not in event:
                errors.append(f"{event_where}: missing required field '{field}'.")
        if not _is_nonempty_str(event.get("event_id")) or not _is_nonempty_str(event.get("metric")):
            errors.append(f"{event_where}: event_id and metric must be non-empty strings.")
        if not _is_nonempty_str(event.get("occurred_at")):
            errors.append(f"{event_where}: occurred_at must be a timestamp/string.")
        if not _is_nonempty_str(event.get("alert_message")):
            errors.append(f"{event_where}: alert_message must be recorded.")
        if event.get("alert_status") not in ("sent", "failed", "pending_manual"):
            errors.append(f"{event_where}: alert_status must record delivery outcome.")
        if event.get("review_status") not in ("pending", "reviewed", "resolved"):
            errors.append(f"{event_where}: invalid review_status.")


def _is_nonneg_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _validate_instrument_risk_profile(profile: Any, where: str, errors: list[str]) -> None:
    if not isinstance(profile, dict):
        errors.append(f"{where}: instrument_risk_profile must be an object.")
        return
    required = (
        "status",
        "leveraged",
        "max_leverage",
        "inverse",
        "stress_scenarios",
        "overnight_gap_and_stop_slippage",
        "ex_distribution_gap_handling",
        "volatility_decay_and_financing_modeled",
        "notes",
    )
    for field in required:
        if field not in profile:
            errors.append(f"{where}: missing required field '{field}'.")
    status = profile.get("status")
    if status not in ("pending_assessment", "assessed"):
        errors.append(f"{where}: status must be pending_assessment or assessed.")
    leveraged = profile.get("leveraged")
    inverse = profile.get("inverse")
    if not isinstance(leveraged, bool):
        errors.append(f"{where}: leveraged must be boolean.")
    if not isinstance(inverse, bool):
        errors.append(f"{where}: inverse must be boolean.")
    max_leverage = profile.get("max_leverage")
    if not _is_number(max_leverage) or max_leverage <= 0:
        errors.append(f"{where}: max_leverage must be a positive number.")
    scenarios = profile.get("stress_scenarios")
    if not isinstance(scenarios, list) or not all(_is_nonempty_str(item) for item in scenarios):
        errors.append(f"{where}: stress_scenarios must be a list of strings.")
        scenarios = []
    if leveraged is True:
        if _is_number(max_leverage) and max_leverage <= 1:
            errors.append(f"{where}: leveraged profile requires max_leverage > 1.")
        missing_scenarios = [
            scenario
            for scenario in LEVERAGED_REQUIRED_STRESS_SCENARIOS
            if scenario not in scenarios
        ]
        if missing_scenarios:
            errors.append(
                f"{where}: leveraged profile must include stress scenarios "
                f"{list(LEVERAGED_REQUIRED_STRESS_SCENARIOS)} (missing {missing_scenarios})."
            )
    for field in (
        "overnight_gap_and_stop_slippage",
        "ex_distribution_gap_handling",
        "notes",
    ):
        if not isinstance(profile.get(field), str):
            errors.append(f"{where}: {field} must be a string.")
    if status == "assessed":
        for field in (
            "overnight_gap_and_stop_slippage",
            "ex_distribution_gap_handling",
        ):
            if not _is_nonempty_str(profile.get(field)):
                errors.append(f"{where}: assessed profile requires non-empty {field}.")
    modeled = profile.get("volatility_decay_and_financing_modeled")
    if not isinstance(modeled, bool):
        errors.append(f"{where}: volatility_decay_and_financing_modeled must be boolean.")


def _validate_trial_accounting(trial: Any, where: str, errors: list[str]) -> None:
    if not isinstance(trial, dict):
        errors.append(f"{where}: trial_accounting must be an object.")
        return
    required = (
        "pre_registered_trials",
        "actual_trials",
        "adjustment_method",
        "adjusted_significance",
        "notes",
    )
    for field in required:
        if field not in trial:
            errors.append(f"{where}: missing required field '{field}'.")
    for field in ("pre_registered_trials", "actual_trials"):
        value = trial.get(field)
        if value is not None and not _is_nonneg_int(value):
            errors.append(f"{where}: {field} must be a non-negative integer or null.")
    method = trial.get("adjustment_method")
    if method not in TRIAL_ADJUSTMENT_METHODS:
        errors.append(f"{where}: invalid adjustment_method {method!r}.")
    significance = trial.get("adjusted_significance")
    if significance is not None and not _is_number(significance):
        errors.append(f"{where}: adjusted_significance must be a number or null.")
    notes = trial.get("notes")
    if not isinstance(notes, str):
        errors.append(f"{where}: notes must be a string.")
    if method in ("deflated_sharpe", "bonferroni", "benjamini_hochberg") and significance is None:
        errors.append(f"{where}: adjustment_method {method!r} requires adjusted_significance.")
    if method == "not_applicable" and not _is_nonempty_str(notes):
        errors.append(f"{where}: not_applicable adjustment requires a reason in notes.")


def _trial_disclosure_complete(trial: Any) -> bool:
    if not isinstance(trial, dict):
        return False
    pre = trial.get("pre_registered_trials")
    actual = trial.get("actual_trials")
    method = trial.get("adjustment_method")
    if not _is_nonneg_int(pre) or pre < 1:
        return False
    if not _is_nonneg_int(actual) or actual < 1:
        return False
    if method in ("not_set", "not_disclosed_legacy"):
        return False
    if method not in TRIAL_ADJUSTMENT_METHODS:
        return False
    if method in ("deflated_sharpe", "bonferroni", "benjamini_hochberg"):
        return _is_number(trial.get("adjusted_significance"))
    if method == "not_applicable":
        return _is_nonempty_str(trial.get("notes"))
    return True


def _validate_live_monitoring(monitoring: Any, where: str, errors: list[str]) -> None:
    if not isinstance(monitoring, dict):
        errors.append(f"{where}: live_monitoring must be an object.")
        return
    required = (
        "status",
        "review_cadence",
        "parity_metric",
        "slippage_drift_threshold_bps",
        "drawdown_breach_limit_pct",
        "alpha_decay_trigger",
        "data_ops_incident_threshold",
        "demotion_path",
        "kill_switch",
        "notes",
    )
    for field in required:
        if field not in monitoring:
            errors.append(f"{where}: missing required field '{field}'.")
    status = monitoring.get("status")
    if status not in LIVE_MONITORING_STATUSES:
        errors.append(f"{where}: status must be not_configured or configured.")
    if monitoring.get("demotion_path") != list(DEMOTION_PATH):
        errors.append(f"{where}: demotion_path must be exactly {list(DEMOTION_PATH)}.")
    if not isinstance(monitoring.get("notes"), str):
        errors.append(f"{where}: notes must be a string.")
    kill_switch = monitoring.get("kill_switch")
    if not isinstance(kill_switch, dict):
        errors.append(f"{where}: kill_switch must be an object.")
    else:
        for field in ("mode", "owner", "procedure", "auto_rebalance"):
            if field not in kill_switch:
                errors.append(f"{where}.kill_switch: missing required field '{field}'.")
        if kill_switch.get("mode") not in KILL_SWITCH_MODES:
            errors.append(f"{where}.kill_switch: mode must be manual or automated.")
        if kill_switch.get("auto_rebalance") is not False:
            errors.append(
                f"{where}.kill_switch: auto_rebalance must be false; automatic "
                "rebalancing or liquidation requires separate approval."
            )
        for field in ("owner", "procedure"):
            value = kill_switch.get(field)
            if value is not None and not isinstance(value, str):
                errors.append(f"{where}.kill_switch: {field} must be a string or null.")
    if status == "configured":
        for field in (
            "review_cadence",
            "parity_metric",
            "alpha_decay_trigger",
            "data_ops_incident_threshold",
        ):
            if not _is_nonempty_str(monitoring.get(field)):
                errors.append(f"{where}: configured monitoring requires non-empty {field}.")
        for field in ("slippage_drift_threshold_bps", "drawdown_breach_limit_pct"):
            value = monitoring.get(field)
            if not _is_number(value) or value <= 0:
                errors.append(f"{where}: configured monitoring requires positive {field}.")
        if isinstance(kill_switch, dict):
            for field in ("owner", "procedure"):
                if not _is_nonempty_str(kill_switch.get(field)):
                    errors.append(
                        f"{where}.kill_switch: configured monitoring requires non-empty {field}."
                    )
    else:
        for field in (
            "review_cadence",
            "parity_metric",
            "alpha_decay_trigger",
            "data_ops_incident_threshold",
        ):
            value = monitoring.get(field)
            if value is not None and not isinstance(value, str):
                errors.append(f"{where}: {field} must be a string or null.")
        for field in ("slippage_drift_threshold_bps", "drawdown_breach_limit_pct"):
            value = monitoring.get(field)
            if value is not None and not _is_number(value):
                errors.append(f"{where}: {field} must be a number or null.")


def _validate_allocation_events(events: Any, where: str, errors: list[str]) -> None:
    if not isinstance(events, list):
        errors.append(f"{where}: allocation_events must be a list.")
        return
    required = ("event_id", "occurred_at", "asset_class", "target_pct", "actual_pct", "deviation_pct_points", "allowed_band_pct_points", "alert_message", "alert_status", "alert_channel", "review_status")
    for index, event in enumerate(events):
        event_where = f"{where}[{index}]"
        if not isinstance(event, dict):
            errors.append(f"{event_where}: allocation event must be an object.")
            continue
        for field in required:
            if field not in event:
                errors.append(f"{event_where}: missing required field '{field}'.")
        if event.get("alert_status") not in ("sent", "failed", "pending_manual"):
            errors.append(f"{event_where}: alert_status must record delivery outcome.")
        if event.get("review_status") not in ("pending", "reviewed", "resolved"):
            errors.append(f"{event_where}: invalid review_status.")


def _validate_backtest_substages(backtest: Any, where: str, errors: list[str]) -> None:
    if not isinstance(backtest, dict):
        return
    substages = backtest.get("sub_stages")
    if not isinstance(substages, dict) or set(substages) != {"calibration", "oos_validation"}:
        errors.append(f"{where}: backtest.sub_stages must contain calibration and oos_validation.")
        return
    for name, required_data_split in (("calibration", "in_sample_only"), ("oos_validation", "untouched_out_of_sample")):
        sub = substages[name]
        sub_where = f"{where}.sub_stages.{name}"
        if not isinstance(sub, dict):
            errors.append(f"{sub_where}: sub-stage must be an object.")
            continue
        if sub.get("status") not in ("not_started", "active", "on_hold", "completed", "failed"):
            errors.append(f"{sub_where}: invalid status.")
        if sub.get("data_split") != required_data_split:
            errors.append(f"{sub_where}: data_split must be {required_data_split}.")
        if not isinstance(sub.get("parameters_frozen"), bool):
            errors.append(f"{sub_where}: parameters_frozen must be boolean.")
        if not isinstance(sub.get("trial_log_paths"), list) or not isinstance(sub.get("report_paths"), list):
            errors.append(f"{sub_where}: trial_log_paths and report_paths must be lists.")
        if not isinstance(sub.get("metrics"), dict):
            errors.append(f"{sub_where}: metrics must be an object.")
        assessment = sub.get("risk_assessment_status")
        if assessment not in ("not_run", "assessed", "not_assessed_legacy"):
            errors.append(f"{sub_where}: invalid risk_assessment_status.")
        if sub.get("status") in ("completed", "failed") and assessment == "not_run":
            errors.append(f"{sub_where}: evaluated sub-stage must record its risk assessment status.")
        _validate_risk_events(sub.get("risk_events"), f"{sub_where}.risk_events", errors)
    calibration = substages["calibration"]
    oos = substages["oos_validation"]
    if isinstance(oos, dict) and oos.get("status") != "not_started":
        if not isinstance(calibration, dict) or calibration.get("status") != "completed" or calibration.get("parameters_frozen") is not True:
            errors.append(f"{where}: OOS validation requires completed calibration and frozen parameters.")
    if isinstance(oos, dict) and oos.get("status") in ("completed", "failed") and oos.get("parameters_frozen") is not True:
        errors.append(f"{where}: evaluated OOS must use frozen parameters.")


def _validate_pipeline_strategy_families(
    value: Any,
    where: str,
    errors: list[str],
    strategy_family_ids: set[str],
) -> None:
    if not isinstance(value, list) or not value:
        errors.append(f"{where}: strategy_families must be a non-empty list.")
        return
    seen: set[str] = set()
    for index, family_id in enumerate(value):
        if not _is_nonempty_str(family_id):
            errors.append(
                f"{where}[{index}]: strategy family id must be a non-empty string."
            )
            continue
        if family_id in seen:
            errors.append(f"{where}[{index}]: duplicate strategy family '{family_id}'.")
            continue
        seen.add(family_id)
        if family_id not in strategy_family_ids:
            errors.append(
                f"{where}[{index}]: unknown strategy family {family_id!r} "
                "(not registered in governance/strategies/strategy_universe.json)."
            )


def _validate_pipeline(
    pipeline: Any,
    index: int,
    errors: list[str],
    repo_root: Path,
    check_paths: bool,
    seen_pipeline_ids: set[str],
    allocation_policy_ids: set[str],
    strategy_family_ids: set[str],
    defaults: dict[str, Any],
) -> None:
    where = f"pipelines[{index}]"
    if not isinstance(pipeline, dict):
        errors.append(f"{where}: pipeline must be an object.")
        return
    pipeline = resolve_pipeline_defaults(pipeline, defaults)
    for field in _PIPELINE_REQUIRED:
        if field not in pipeline:
            errors.append(f"{where}: missing required field '{field}'.")
    pipeline_id = pipeline.get("id")
    if not _is_nonempty_str(pipeline_id) or not _PIPELINE_ID_RE.fullmatch(pipeline_id):
        errors.append(f"{where}: id must be lowercase snake_case.")
    else:
        where = f"pipelines[{pipeline_id}]"
        if pipeline_id in seen_pipeline_ids:
            errors.append(f"{where}: duplicate pipeline id.")
        seen_pipeline_ids.add(pipeline_id)

    for field in ("name", "summary", "next_step"):
        if not _is_nonempty_str(pipeline.get(field)):
            errors.append(f"{where}: {field} must be a non-empty string.")
    registered_at = pipeline.get("registered_at")
    updated_at = pipeline.get("updated_at")
    if not _is_date(registered_at):
        errors.append(f"{where}: registered_at must be YYYY-MM-DD.")
    if not _is_date(updated_at):
        errors.append(f"{where}: updated_at must be YYYY-MM-DD.")
    if _is_date(registered_at) and _is_date(updated_at) and updated_at < registered_at:
        errors.append(f"{where}: updated_at cannot precede registered_at.")

    lifecycle = pipeline.get("lifecycle_status")
    if lifecycle not in LIFECYCLE_STATUSES:
        errors.append(f"{where}: invalid lifecycle_status {lifecycle!r}.")
    current_stage = pipeline.get("current_stage")
    if current_stage not in STAGES:
        errors.append(f"{where}: invalid current_stage {current_stage!r}.")

    if not isinstance(pipeline.get("scope"), dict):
        errors.append(f"{where}: scope must be an object.")
    elif not _is_nonempty_str(pipeline["scope"].get("universe")):
        errors.append(f"{where}: scope.universe must be a non-empty string.")
    _validate_pipeline_strategy_families(
        pipeline.get("strategy_families"),
        f"{where}.strategy_families",
        errors,
        strategy_family_ids,
    )
    allocation_policy = pipeline.get("asset_allocation_policy")
    if allocation_policy not in allocation_policy_ids:
        errors.append(f"{where}: unknown asset_allocation_policy {allocation_policy!r}.")
    tolerance = pipeline.get("allocation_tolerance_band_pct_points")
    if isinstance(tolerance, bool):
        errors.append(f"{where}: allocation_tolerance_band_pct_points must be a number or object.")
    elif isinstance(tolerance, (int, float)):
        if not 0 <= tolerance <= 100:
            errors.append(f"{where}: allocation tolerance bands must be between 0 and 100 percentage points.")
    elif isinstance(tolerance, dict) and tolerance:
        if any(not isinstance(value, (int, float)) or not 0 <= value <= 100 for value in tolerance.values()):
            errors.append(f"{where}: allocation tolerance bands must be between 0 and 100 percentage points.")
        elif allocation_policy in allocation_policy_ids and set(tolerance) != allocation_policy_ids[allocation_policy]:
            errors.append(f"{where}: tolerance band keys must exactly match the allocation policy asset classes.")
    else:
        errors.append(f"{where}: allocation_tolerance_band_pct_points must be a number or non-empty object.")
    if pipeline.get("allocation_tolerance_status") not in ("pending_approval", "approved"):
        errors.append(f"{where}: allocation_tolerance_status must be pending_approval or approved.")
    _validate_risk_limits(pipeline.get("risk_limits"), f"{where}.risk_limits", errors)
    _validate_allocation_events(pipeline.get("allocation_events"), f"{where}.allocation_events", errors)
    _validate_instrument_risk_profile(
        pipeline.get("instrument_risk_profile"),
        f"{where}.instrument_risk_profile",
        errors,
    )
    _validate_live_monitoring(
        pipeline.get("live_monitoring"),
        f"{where}.live_monitoring",
        errors,
    )
    risk_limits = pipeline.get("risk_limits")
    if isinstance(risk_limits, dict) and risk_limits.get("status") == "approved":
        daily_var = risk_limits.get("daily_var")
        daily_limit = (
            daily_var.get("max_loss_pct_capital") if isinstance(daily_var, dict) else None
        )
        rolling_drawdown = risk_limits.get("rolling_drawdown")
        rolling_limit = (
            rolling_drawdown.get("max_loss_pct_capital")
            if isinstance(rolling_drawdown, dict)
            else None
        )
        max_drawdown = risk_limits.get("max_drawdown")
        fixed_drawdown_limit = (
            isinstance(max_drawdown, dict)
            and (
                max_drawdown.get("limit_pct_allocated_capital") is not None
                or max_drawdown.get("limit_usd_per_symbol") is not None
            )
        )
        exposure = risk_limits.get("exposure_limits")
        gross_limit = (
            exposure.get("max_gross_exposure_pct") if isinstance(exposure, dict) else None
        )
        single_limit = (
            exposure.get("max_single_security_exposure_pct")
            if isinstance(exposure, dict)
            else None
        )
        required_limits = [
            risk_limits.get("capital_budget_usd"),
            daily_limit,
            gross_limit,
            single_limit,
        ]
        if any(value is None for value in required_limits) or not (
            fixed_drawdown_limit or rolling_limit is not None
        ):
            errors.append(
                f"{where}: approved risk_limits require capital, daily tail-risk, "
                "drawdown and exposure thresholds."
            )
    research_design = pipeline.get("research_design")
    if not isinstance(research_design, dict):
        errors.append(f"{where}: research_design must be an object.")
    else:
        for field in ("security_selection", "strategy_model", "data_cost_model"):
            if not isinstance(research_design.get(field), dict):
                errors.append(f"{where}: research_design.{field} must be an object.")
        selection = research_design.get("security_selection", {})
        if isinstance(selection, dict):
            if selection.get("status") not in ("documented", "incomplete", "not_applicable"):
                errors.append(f"{where}: security_selection.status is invalid.")
            diagnostics = selection.get("diagnostics")
            if not isinstance(diagnostics, dict) or not isinstance(diagnostics.get("methods_used"), list):
                errors.append(f"{where}: security_selection.diagnostics.methods_used must be a list.")
        _validate_trial_accounting(
            research_design.get("trial_accounting"),
            f"{where}.research_design.trial_accounting",
            errors,
        )

    source_paths = pipeline.get("source_paths")
    if not isinstance(source_paths, list) or not source_paths:
        errors.append(f"{where}: source_paths must be a non-empty list.")
    else:
        for path in source_paths:
            if not _is_nonempty_str(path):
                errors.append(f"{where}: source_paths entries must be non-empty strings.")
            elif check_paths and not _path_exists(repo_root, path):
                errors.append(f"{where}: source path does not exist: {path}.")

    stages = pipeline.get("stages")
    if not isinstance(stages, dict):
        errors.append(f"{where}: stages must be an object.")
        return
    missing = [stage for stage in STAGES if stage not in stages]
    extra = [stage for stage in stages if stage not in STAGES]
    if missing:
        errors.append(f"{where}: missing stages {missing}.")
    if extra:
        errors.append(f"{where}: unknown stages {extra}.")

    seen_issue_ids: set[str] = set()
    for stage_name in STAGES:
        if stage_name in stages:
            _validate_stage(
                stages[stage_name],
                stage_name,
                f"{where}.stages.{stage_name}",
                errors,
                repo_root,
                check_paths,
                seen_issue_ids,
            )
            stage_record = stages[stage_name]
            if isinstance(stage_record, dict):
                _validate_risk_events(
                    stage_record.get("risk_events"),
                    f"{where}.stages.{stage_name}.risk_events",
                    errors,
                )
    _validate_backtest_substages(stages.get("backtest"), f"{where}.stages.backtest", errors)
    risk_config = pipeline.get("risk_limits") if isinstance(pipeline.get("risk_limits"), dict) else {}
    risk_is_approved = risk_config.get("status") == "approved"
    legacy_exemptions = set(risk_config.get("legacy_gate_exemptions", []))
    instrument_profile = (
        pipeline.get("instrument_risk_profile")
        if isinstance(pipeline.get("instrument_risk_profile"), dict)
        else {}
    )
    trial_accounting = (
        research_design.get("trial_accounting")
        if isinstance(research_design, dict)
        else {}
    )
    live_monitoring = (
        pipeline.get("live_monitoring")
        if isinstance(pipeline.get("live_monitoring"), dict)
        else {}
    )
    for gate_stage, record in stages.items():
        if not isinstance(record, dict):
            continue
        gate = record.get("gate") if isinstance(record.get("gate"), dict) else {}
        exemption_key = f"{gate_stage}:{gate.get('decision_id')}"
        if gate.get("status") == "passed" and exemption_key not in legacy_exemptions:
            if not risk_is_approved:
                errors.append(f"{where}.stages.{gate_stage}: passing a gate requires approved risk limits.")
            if pipeline.get("allocation_tolerance_status") != "approved":
                errors.append(f"{where}.stages.{gate_stage}: passing a gate requires approved allocation tolerance.")
            if instrument_profile.get("leveraged") is True:
                if instrument_profile.get("status") != "assessed":
                    errors.append(
                        f"{where}.stages.{gate_stage}: leveraged pipeline requires an "
                        "assessed instrument_risk_profile before passing a gate."
                    )
                if (
                    gate_stage in ("backtest", "paper", "live", "live_production")
                    and instrument_profile.get("volatility_decay_and_financing_modeled") is not True
                ):
                    errors.append(
                        f"{where}.stages.{gate_stage}: leveraged pipeline requires modeled "
                        "volatility decay and financing costs before passing this gate."
                    )
            if gate_stage in ("backtest", "paper", "live", "live_production"):
                if not _trial_disclosure_complete(trial_accounting):
                    errors.append(
                        f"{where}.stages.{gate_stage}: Gate 2+ pass requires pre-registered "
                        "and actual trial counts plus a multiple-testing adjustment method."
                    )
            if gate_stage in ("live", "live_production"):
                if live_monitoring.get("status") != "configured":
                    errors.append(
                        f"{where}.stages.{gate_stage}: Gate 4/5 requires configured "
                        "live_monitoring and kill switch."
                    )
    backtest_record = stages.get("backtest", {})
    sub_stages = backtest_record.get("sub_stages", {}) if isinstance(backtest_record, dict) else {}
    if isinstance(sub_stages, dict):
        legacy_assessment_exemptions = set(risk_config.get("legacy_assessment_exemptions", []))
        for name, sub in sub_stages.items():
            if isinstance(sub, dict) and sub.get("status") in ("completed", "failed"):
                if sub.get("risk_assessment_status") == "assessed" and not risk_is_approved:
                    errors.append(f"{where}.stages.backtest.sub_stages.{name}: risk assessment requires approved risk limits.")
                if sub.get("status") in ("active", "completed", "failed") and sub.get("risk_assessment_status") != "not_assessed_legacy" and pipeline.get("allocation_tolerance_status") != "approved":
                    errors.append(f"{where}.stages.backtest.sub_stages.{name}: formal backtest requires approved allocation tolerance.")
                if sub.get("risk_assessment_status") == "not_assessed_legacy" and f"backtest.{name}:legacy-2026-12-20" not in legacy_assessment_exemptions:
                    errors.append(f"{where}.stages.backtest.sub_stages.{name}: legacy risk assessment needs an explicit exemption record.")
        oos = sub_stages.get("oos_validation")
        if (
            isinstance(oos, dict)
            and oos.get("status") in ("completed", "failed")
            and oos.get("risk_assessment_status") != "not_assessed_legacy"
            and not _trial_disclosure_complete(trial_accounting)
        ):
            errors.append(
                f"{where}.stages.backtest.sub_stages.oos_validation: formal OOS requires "
                "pre-registered and actual trial counts plus a multiple-testing adjustment method."
            )
    if isinstance(backtest_record, dict) and backtest_record.get("risk_assessment_status") == "not_assessed_legacy" and "backtest.stage:legacy-2026-12-20" not in set(risk_config.get("legacy_assessment_exemptions", [])):
        errors.append(f"{where}.stages.backtest: legacy risk assessment needs an explicit exemption record.")
    if current_stage in ("paper", "live", "live_production") and not risk_is_approved:
        errors.append(f"{where}: paper/live requires approved risk limits.")
    if current_stage in ("paper", "live", "live_production") and pipeline.get("allocation_tolerance_status") != "approved":
        errors.append(f"{where}: paper/live requires approved allocation tolerance.")
    if current_stage in STAGES and STAGES.index(current_stage) < STAGES.index("backtest") and isinstance(sub_stages, dict):
        if any(isinstance(sub, dict) and sub.get("status") != "not_started" for sub in sub_stages.values()):
            errors.append(f"{where}: backtest sub-stages cannot start before the pipeline reaches backtest.")
    if missing or current_stage not in STAGES:
        return

    current_idx = STAGES.index(current_stage)
    stage_records = stages
    for offset, stage_name in enumerate(STAGES):
        stage = stage_records.get(stage_name)
        if not isinstance(stage, dict):
            continue
        status = stage.get("status")
        gate = stage.get("gate") if isinstance(stage.get("gate"), dict) else {}
        gate_status = gate.get("status")
        performance = (
            stage.get("performance") if isinstance(stage.get("performance"), dict) else {}
        )
        issues = stage.get("issues") if isinstance(stage.get("issues"), list) else []

        if offset < current_idx:
            if status not in ("gate_passed", "completed") or gate_status != "passed":
                errors.append(
                    f"{where}.stages.{stage_name}: stage before current_stage "
                    "must be gate_passed/completed with a passed gate."
                )
        elif offset == current_idx:
            if status == "not_started":
                errors.append(
                    f"{where}.stages.{stage_name}: current stage cannot be not_started."
                )
        else:
            if status != "not_started":
                errors.append(
                    f"{where}.stages.{stage_name}: stages after current_stage must be not_started."
                )
            if gate_status != "not_evaluated":
                errors.append(
                    f"{where}.stages.{stage_name}: stages after current_stage must have a not_evaluated gate."
                )
            if performance.get("metrics") or performance.get("report_paths"):
                errors.append(
                    f"{where}.stages.{stage_name}: later stage cannot contain performance yet."
                )
            if issues:
                errors.append(
                    f"{where}.stages.{stage_name}: later stage cannot contain issues yet."
                )

    current_record = stage_records.get(current_stage)
    if not isinstance(current_record, dict):
        return
    current_status = current_record.get("status")
    current_gate = current_record.get("gate")
    current_gate_status = current_gate.get("status") if isinstance(current_gate, dict) else None
    all_issues: list[Any] = []
    for stage in stage_records.values():
        if isinstance(stage, dict) and isinstance(stage.get("issues"), list):
            all_issues.extend(stage["issues"])
    open_high_critical = [
        issue
        for issue in all_issues
        if isinstance(issue, dict)
        and issue.get("status") == "open"
        and issue.get("severity") in ("high", "critical")
    ]

    if lifecycle == "active":
        if current_status not in ("active", "gate_passed"):
            errors.append(
                f"{where}: active pipeline requires current stage active or gate_passed."
            )
        if open_high_critical:
            errors.append(
                f"{where}: active pipeline cannot have open high/critical issues; "
                "use blocked or on_hold."
            )
    elif lifecycle == "on_hold":
        if current_status != "on_hold":
            errors.append(f"{where}: on_hold pipeline requires current stage on_hold.")
    elif lifecycle == "blocked":
        if current_status != "failed" and not open_high_critical:
            errors.append(
                f"{where}: blocked pipeline requires a failed current stage or an "
                "open high/critical issue."
            )
    elif lifecycle == "completed":
        if current_stage != "live_production":
            errors.append(f"{where}: completed pipeline must be at live_production stage.")
        if current_status != "completed" or current_gate_status != "passed":
            errors.append(
                f"{where}: completed pipeline requires live_production stage completed with a passed gate."
            )
    elif lifecycle == "retired" and current_gate_status == "passed" and current_status == "completed":
        errors.append(f"{where}: retired pipeline cannot also be completed.")


def _load_allocation_policy_ids(repo_root: Path, errors: list[str]) -> dict[str, set[str]]:
    path = repo_root / "governance" / "allocations" / "policies.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"Cannot load allocation policy catalog {path}: {exc}.")
        return {}
    policies = data.get("policies") if isinstance(data, dict) else None
    if not isinstance(policies, dict) or not policies:
        errors.append("Allocation policy catalog must contain a non-empty policies object.")
        return {}
    policy_classes: dict[str, set[str]] = {}
    for policy_id, policy in policies.items():
        if not isinstance(policy, dict):
            errors.append(f"Allocation policy {policy_id!r} must be an object.")
            continue
        weights = policy.get("target_weights_pct")
        if not isinstance(weights, dict) or not weights:
            errors.append(f"Allocation policy {policy_id!r} needs target_weights_pct.")
            continue
        if any(not isinstance(value, (int, float)) or value < 0 or value > 100 for value in weights.values()):
            errors.append(f"Allocation policy {policy_id!r} weights must be between 0 and 100.")
        elif abs(sum(weights.values()) - 100) > 0.01:
            errors.append(f"Allocation policy {policy_id!r} weights must sum to 100%.")
        policy_classes[policy_id] = set(weights)
    return policy_classes


def _load_strategy_family_ids(repo_root: Path, errors: list[str]) -> set[str]:
    path = repo_root / "governance" / "strategies" / "strategy_universe.json"
    try:
        data = load_strategy_universe(path)
    except StrategyUniverseError as exc:
        errors.append(f"Cannot load strategy universe {path}: {exc}.")
        return set()
    for error in validate_strategy_universe(data):
        errors.append(f"strategy universe: {error}")
    families = data.get("families", []) if isinstance(data, dict) else []
    ids = {
        family["id"]
        for family in families
        if isinstance(family, dict) and _is_nonempty_str(family.get("id"))
    }
    if not ids:
        errors.append("Strategy universe must define at least one family id.")
    return ids


def _validate_registry_defaults(
    defaults: Any,
    allocation_policy_ids: dict[str, set[str]],
    errors: list[str],
    repo_root: Path,
    check_paths: bool,
) -> None:
    if not isinstance(defaults, dict):
        errors.append("defaults must be an object.")
        return
    for field in _REGISTRY_DEFAULT_FIELDS:
        if field not in defaults:
            errors.append(f"defaults: missing required field '{field}'.")
    policy = defaults.get("asset_allocation_policy")
    if policy not in allocation_policy_ids:
        errors.append(f"defaults: unknown asset_allocation_policy {policy!r}.")
    band = defaults.get("allocation_tolerance_band_pct_points")
    if isinstance(band, bool) or not isinstance(band, (int, float)) or not 0 <= band <= 100:
        errors.append(
            "defaults: allocation_tolerance_band_pct_points must be a number between 0 and 100."
        )
    status = defaults.get("allocation_tolerance_status")
    if status not in ("pending_approval", "approved"):
        errors.append(
            "defaults: allocation_tolerance_status must be pending_approval or approved."
        )
    universe = defaults.get("investment_universe")
    if not _is_nonempty_str(universe) or Path(universe).name != universe:
        errors.append("defaults: investment_universe must be a non-empty universe name.")
    elif check_paths and not _path_exists(
        repo_root, f"core/universes/{universe}.json"
    ):
        errors.append(
            f"defaults: investment_universe does not exist: core/universes/{universe}.json."
        )


def validate_registry(
    registry: Any,
    *,
    repo_root: str | Path | None = None,
    check_paths: bool = True,
) -> list[str]:
    """Return a list of validation errors; an empty list means valid."""
    root = Path(repo_root) if repo_root is not None else REPO_ROOT
    errors: list[str] = []
    if not isinstance(registry, dict):
        return ["Registry root must be a JSON object."]
    if registry.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version must be {SCHEMA_VERSION}.")
    if not _is_date(registry.get("updated_at")):
        errors.append("updated_at must be YYYY-MM-DD.")
    if registry.get("stages") != list(STAGES):
        errors.append(f"stages must be exactly {list(STAGES)}.")
    allocation_policy_ids = _load_allocation_policy_ids(root, errors)
    strategy_family_ids = _load_strategy_family_ids(root, errors)
    defaults = registry.get("defaults")
    _validate_registry_defaults(defaults, allocation_policy_ids, errors, root, check_paths)
    defaults_dict = defaults if isinstance(defaults, dict) else {}
    pipelines = registry.get("pipelines")
    if not isinstance(pipelines, list):
        errors.append("pipelines must be a list.")
        return errors
    seen_ids: set[str] = set()
    for idx, pipeline in enumerate(pipelines):
        _validate_pipeline(
            pipeline,
            idx,
            errors,
            root,
            check_paths,
            seen_ids,
            allocation_policy_ids,
            strategy_family_ids,
            defaults_dict,
        )
    return errors


def validate_registry_file(
    path: str | Path | None = None,
    *,
    repo_root: str | Path | None = None,
    check_paths: bool = True,
) -> list[str]:
    """Load and validate a registry file, returning validation errors."""
    return validate_registry(
        load_registry(path), repo_root=repo_root, check_paths=check_paths
    )


def _format_list(registry: dict[str, Any]) -> str:
    rows = [
        ("ID", "STAGE", "LIFECYCLE", "STAGE_STATUS", "STRATEGY", "ALLOCATION / BAND", "RISK", "NEXT_STEP"),
    ]
    try:
        numbers = family_numbers()
    except StrategyUniverseError:
        numbers = {}
    for pipeline in registry.get("pipelines", []):
        effective = resolve_pipeline_defaults(pipeline, registry)
        stage_name = effective.get("current_stage")
        stage = effective.get("stages", {}).get(stage_name, {})
        risk = effective.get("risk_limits", {})
        tolerance = effective.get("allocation_tolerance_band_pct_points")
        if isinstance(tolerance, (int, float)) and not isinstance(tolerance, bool):
            band = tolerance
        elif isinstance(tolerance, dict):
            band = max(tolerance.values(), default=0)
        else:
            band = 0
        strategy_families = effective.get("strategy_families", [])
        if isinstance(strategy_families, list):
            strategy_label = ",".join(
                f"#{numbers.get(str(item), '?')} {item}"
                if str(item) in numbers
                else str(item)
                for item in strategy_families
            )
        else:
            strategy_label = str(strategy_families)
        rows.append(
            (
                effective.get("id", ""),
                stage_name or "",
                effective.get("lifecycle_status", ""),
                stage.get("status", ""),
                strategy_label,
                f"{effective.get('asset_allocation_policy', '')} ±{band}pp ({effective.get('allocation_tolerance_status', '')})",
                risk.get("status", ""),
                effective.get("next_step", ""),
            )
        )
    widths = [max(len(str(row[i])) for row in rows) for i in range(7)]
    lines = []
    for row in rows:
        line = "  ".join(str(row[i]).ljust(widths[i]) for i in range(7))
        lines.append(f"{line}  {row[7]}".rstrip())
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m governance.pipeline_registry",
        description="Inspect and validate the central pipeline registry.",
    )
    parser.add_argument(
        "--registry",
        default=str(DEFAULT_REGISTRY_PATH),
        help="Path to registry JSON (default: governance/pipelines/registry.json).",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("validate", help="Validate registry schema and invariants.")
    subparsers.add_parser("list", help="List registered pipelines and status.")
    show_parser = subparsers.add_parser("show", help="Show one pipeline as JSON.")
    show_parser.add_argument("pipeline_id")

    args = parser.parse_args(argv)
    try:
        registry = load_registry(args.registry)
    except RegistryError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    errors = validate_registry(registry)
    if args.command == "validate":
        if errors:
            for error in errors:
                print(f"ERROR: {error}", file=sys.stderr)
            return 1
        print(
            f"OK: {len(registry.get('pipelines', []))} pipelines valid "
            f"(schema version {registry.get('schema_version')})."
        )
        return 0

    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1

    if args.command == "list":
        print(_format_list(registry))
        return 0

    try:
        pipeline = get_pipeline(registry, args.pipeline_id)
    except KeyError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(resolve_pipeline_defaults(pipeline, registry), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
