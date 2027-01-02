"""Central pipeline registry policy, schema and CLI tests."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from core.universes import DEFAULT_UNIVERSE
from governance import pipeline_registry as pr

ROOT = Path(__file__).resolve().parents[1]
GOVERNANCE = ROOT / "governance"


def _load() -> dict:
    return copy.deepcopy(pr.load_registry())


def _errors(registry: dict) -> list[str]:
    return pr.validate_registry(registry, check_paths=False)


def test_central_registry_exists_and_is_valid():
    path = GOVERNANCE / "pipelines" / "registry.json"
    assert path.is_file()
    registry = pr.load_registry(path)
    assert pr.validate_registry(registry) == []
    assert registry["schema_version"] == 4
    assert registry["stages"] == list(pr.STAGES)
    assert "live_production" in pr.STAGES
    ids = {pipeline["id"] for pipeline in registry["pipelines"]}
    assert ids == {
        "two_tranche_adjustable_stop",
        "spy_mean_reversion",
        "vwma_volume_breakdown",
    }


def test_registry_defaults_set_policy_band_and_universe():
    registry = _load()
    defaults = registry["defaults"]
    assert defaults["asset_allocation_policy"] == "balanced_70_10_20"
    assert defaults["allocation_tolerance_band_pct_points"] == 5
    assert defaults["allocation_tolerance_status"] == "pending_approval"
    assert defaults["investment_universe"] == "ETF_universe"
    policies = json.loads(
        (GOVERNANCE / "allocations" / "policies.json").read_text(encoding="utf-8")
    )["policies"]
    assert policies["balanced_70_10_20"]["target_weights_pct"] == {
        "equity": 70,
        "fixed_income": 10,
        "cash": 20,
    }


def test_pipeline_registration_uses_defaults_when_fields_are_omitted():
    registry = _load()
    pipeline = pr.get_pipeline(registry, "two_tranche_adjustable_stop")
    for field in (
        "asset_allocation_policy",
        "allocation_tolerance_band_pct_points",
        "allocation_tolerance_status",
    ):
        pipeline.pop(field)
    pipeline["scope"].pop("universe")
    assert _errors(registry) == []
    effective = pr.resolve_pipeline_defaults(pipeline, registry)
    assert effective["asset_allocation_policy"] == "balanced_70_10_20"
    assert effective["allocation_tolerance_band_pct_points"] == 5
    assert effective["allocation_tolerance_status"] == "pending_approval"
    assert effective["scope"]["universe"] == "ETF_universe"


def test_pipeline_scope_itself_defaults_to_shared_universe():
    registry = _load()
    pipeline = pr.get_pipeline(registry, "two_tranche_adjustable_stop")
    pipeline.pop("scope")
    assert _errors(registry) == []
    effective = pr.resolve_pipeline_defaults(pipeline, registry)
    assert effective["scope"] == {"universe": "ETF_universe"}


def test_pipeline_explicit_allocation_overrides_defaults():
    registry = _load()
    pipeline = pr.get_pipeline(registry, "two_tranche_adjustable_stop")
    effective = pr.resolve_pipeline_defaults(pipeline, registry)
    assert effective["asset_allocation_policy"] == "single_equity_etf_tactical_cash"
    assert effective["scope"]["universe"] == "ETF_universe"


def test_every_pipeline_declares_registered_strategy_families():
    registry = _load()
    valid = set(pr.load_strategy_universe().get("families", [])[0].keys())
    assert "id" in valid
    family_ids = {
        family["id"]
        for family in pr.load_strategy_universe()["families"]
    }
    for pipeline in registry["pipelines"]:
        families = pipeline.get("strategy_families")
        assert isinstance(families, list) and families
        assert all(family in family_ids for family in families)


def test_registry_rejects_missing_unknown_or_duplicate_strategy_family():
    registry = _load()
    pr.get_pipeline(registry, "two_tranche_adjustable_stop").pop("strategy_families")
    errors = _errors(registry)
    assert any("missing required field 'strategy_families'" in error for error in errors)

    registry = _load()
    pr.get_pipeline(registry, "two_tranche_adjustable_stop")["strategy_families"] = ["unregistered"]
    errors = _errors(registry)
    assert any("unknown strategy family 'unregistered'" in error for error in errors)

    registry = _load()
    pr.get_pipeline(registry, "two_tranche_adjustable_stop")["strategy_families"] = [
        "two_tranche_adjustable_stop",
        "two_tranche_adjustable_stop",
    ]
    errors = _errors(registry)
    assert any(
        "duplicate strategy family 'two_tranche_adjustable_stop'" in error
        for error in errors
    )

    registry = _load()
    pr.get_pipeline(registry, "two_tranche_adjustable_stop")["strategy_families"] = []
    errors = _errors(registry)
    assert any("strategy_families must be a non-empty list" in error for error in errors)


def test_two_tranche_pipeline_stays_in_research_with_pending_approvals():
    pipeline = pr.get_pipeline(_load(), "two_tranche_adjustable_stop")
    assert pipeline["lifecycle_status"] == "active"
    assert pipeline["current_stage"] == "research"
    assert pipeline["strategy_families"] == ["two_tranche_adjustable_stop"]
    assert pipeline["scope"]["universe"] == "ETF_universe"
    assert pipeline["scope"]["symbols"] == ["TECL", "TQQQ"]
    risk = pipeline["risk_limits"]
    assert risk["status"] == "pending_approval"
    assert risk["capital_budget_usd"] == 100000
    assert risk["capital_sleeves"] == {"TECL": 50000, "TQQQ": 50000}
    assert risk["daily_var"]["measure"] == "expected_shortfall"
    assert risk["daily_var"]["method"] == "historical"
    assert risk["daily_var"]["confidence_pct"] == 99
    assert risk["daily_var"]["horizon_trading_days"] == 1
    assert risk["daily_var"]["lookback_trading_days"] == 504
    assert risk["daily_var"]["max_loss_pct_capital"] is None
    assert risk["max_drawdown"]["limit_pct_allocated_capital"] == 20
    assert risk["max_drawdown"]["limit_usd_per_symbol"] == 10000
    assert risk["exposure_limits"]["max_gross_exposure_pct"] == 100
    assert risk["exposure_limits"]["max_single_security_exposure_pct"] == 50
    assert pipeline["allocation_tolerance_status"] == "pending_approval"
    assert pipeline["instrument_risk_profile"]["leveraged"] is True
    assert pipeline["instrument_risk_profile"]["max_leverage"] == 3.0
    assert pipeline["instrument_risk_profile"]["status"] == "pending_assessment"
    assert set(pipeline["instrument_risk_profile"]["stress_scenarios"]) == {
        "2020_covid_crash",
        "2022_bear",
    }
    assert pipeline["stages"]["research"]["gate"]["status"] == "not_evaluated"
    assert pipeline["stages"]["backtest"]["status"] == "not_started"
    assert "docs/profiles/two-tranche-adjustable-stop-2026-12-31.md" in pipeline["stages"]["research"]["performance"]["report_paths"]


def test_registry_validates_expected_shortfall_sleeves_and_max_drawdown():
    registry = _load()
    risk = pr.get_pipeline(registry, "two_tranche_adjustable_stop")["risk_limits"]
    risk["daily_var"]["measure"] = "cvar_typo"
    errors = _errors(registry)
    assert any("daily_var.measure must be one of" in error for error in errors)

    registry = _load()
    risk = pr.get_pipeline(registry, "two_tranche_adjustable_stop")["risk_limits"]
    risk["capital_sleeves"]["TECL"] = 60000
    errors = _errors(registry)
    assert any("capital_sleeves total must not" in error for error in errors)

    registry = _load()
    risk = pr.get_pipeline(registry, "two_tranche_adjustable_stop")["risk_limits"]
    risk["max_drawdown"]["limit_pct_allocated_capital"] = 0
    risk["exposure_limits"]["max_single_security_exposure_pct"] = 150
    errors = _errors(registry)
    assert any("limit_pct_allocated_capital must be" in error for error in errors)
    assert any("max_single_security_exposure_pct must be in" in error for error in errors)


def test_approved_risk_limits_accept_fixed_max_drawdown_limit():
    registry = _load()
    pipeline = _approved_pipeline(registry)
    pipeline["risk_limits"]["rolling_drawdown"]["max_loss_pct_capital"] = None
    assert _errors(registry) == []


def test_strategy_family_numbers_are_exposed_and_validated():
    numbers = pr.family_numbers()
    assert numbers["two_tranche_adjustable_stop"] == 1
    assert numbers["mean_reversion"] == 2
    assert numbers["vwma_volume_breakdown"] == 3
    assert len(numbers) == 3
    assert pr.main(["list"]) == 0


def test_registry_default_universe_matches_shared_loader():
    assert _load()["defaults"]["investment_universe"] == DEFAULT_UNIVERSE


def test_registry_requires_valid_defaults():
    registry = _load()
    registry.pop("defaults")
    errors = _errors(registry)
    assert "defaults must be an object." in errors


def test_every_pipeline_has_all_stages_and_known_statuses():
    registry = _load()
    for pipeline in registry["pipelines"]:
        assert pipeline["lifecycle_status"] in pr.LIFECYCLE_STATUSES
        assert pipeline["current_stage"] in pr.STAGES
        assert list(pipeline["stages"].keys()) == list(pr.STAGES)
        for stage in pipeline["stages"].values():
            assert stage["status"] in pr.STAGE_STATUSES
            assert stage["gate"]["status"] in pr.GATE_STATUSES
            assert "metrics" in stage["performance"]
            assert "report_paths" in stage["performance"]


def test_two_tranche_pipeline_records_exploratory_research_only():
    pipeline = pr.get_pipeline(_load(), "two_tranche_adjustable_stop")
    research = pipeline["stages"]["research"]
    assert research["status"] == "active"
    assert research["gate"]["status"] == "not_evaluated"
    assert research["performance"]["metrics"]["fixed_entry_tecl_blended_return_pct"] == 32.64
    assert research["performance"]["metrics"]["fixed_entry_tqqq_blended_return_pct"] == -17.52
    assert pipeline["stages"]["paper"]["status"] == "not_started"
    assert pipeline["stages"]["live"]["status"] == "not_started"
    assert pipeline["stages"]["live_production"]["status"] == "not_started"


def test_spy_mean_reversion_is_registered_as_active_research_without_gate1():
    pipeline = pr.get_pipeline(_load(), "spy_mean_reversion")
    assert pipeline["lifecycle_status"] == "active"
    assert pipeline["current_stage"] == "research"
    assert pipeline["strategy_families"] == ["mean_reversion"]
    assert pipeline["scope"]["universe"] == "ETF_universe"
    assert pipeline["scope"]["symbols"] == ["SPY"]
    assert pipeline["scope"]["benchmark"] == "SPY"
    assert pipeline["allocation_tolerance_status"] == "pending_approval"
    assert pipeline["risk_limits"]["status"] == "pending_approval"
    assert pipeline["risk_limits"]["capital_budget_usd"] is None
    assert pipeline["instrument_risk_profile"]["leveraged"] is False
    assert pipeline["instrument_risk_profile"]["status"] == "pending_assessment"
    assert pipeline["stages"]["research"]["status"] == "active"
    assert pipeline["stages"]["research"]["gate"]["status"] == "not_evaluated"
    assert pipeline["stages"]["research"]["performance"]["metrics"] == {}
    assert pipeline["stages"]["backtest"]["status"] == "not_started"
    assert pipeline["stages"]["paper"]["status"] == "not_started"


def test_vwma_volume_breakdown_is_registered_as_active_research_overlay():
    pipeline = pr.get_pipeline(_load(), "vwma_volume_breakdown")
    assert pipeline["lifecycle_status"] == "active"
    assert pipeline["current_stage"] == "research"
    assert pipeline["strategy_families"] == ["vwma_volume_breakdown"]
    assert pipeline["scope"]["universe"] == "ETF_universe"
    assert pipeline["scope"]["symbols"] == ["TECL", "TQQQ"]
    assert pipeline["scope"]["benchmark"] == "SPY"
    assert pipeline["allocation_tolerance_status"] == "pending_approval"
    assert pipeline["risk_limits"]["status"] == "pending_approval"
    assert pipeline["risk_limits"]["capital_budget_usd"] is None
    assert pipeline["instrument_risk_profile"]["leveraged"] is True
    assert pipeline["instrument_risk_profile"]["max_leverage"] == 3.0
    assert pipeline["instrument_risk_profile"]["status"] == "pending_assessment"
    assert set(pipeline["instrument_risk_profile"]["stress_scenarios"]) == {
        "2020_covid_crash",
        "2022_bear",
    }
    assert pipeline["stages"]["research"]["status"] == "active"
    assert pipeline["stages"]["research"]["gate"]["status"] == "not_evaluated"
    assert pipeline["stages"]["backtest"]["status"] == "not_started"
    assert pipeline["stages"]["paper"]["status"] == "not_started"
    assert "research/vwma_monitor.py" in pipeline["source_paths"]
    assert (
        "docs/profiles/vwma-volume-breakdown-2027-01-01.md"
        in pipeline["stages"]["research"]["performance"]["report_paths"]
    )
    assert "Session VWAP" in pipeline["research_design"]["strategy_model"]["specification"]
    assert "EXPMA" in pipeline["research_design"]["strategy_model"]["specification"]
    assert "KDJ(9,3,3)" in pipeline["research_design"]["strategy_model"]["specification"]
    assert "Tier 2 confirmed breakdown" in pipeline["research_design"]["strategy_model"]["specification"]
    assert "Tier 3" not in pipeline["summary"]
    assert "persistence" not in pipeline["summary"]
    assert "Tier 2 alert" in pipeline["instrument_risk_profile"]["overnight_gap_and_stop_slippage"]


def test_registry_rejects_duplicate_pipeline_ids():
    registry = _load()
    duplicate = copy.deepcopy(registry["pipelines"][0])
    registry["pipelines"].append(duplicate)
    errors = _errors(registry)
    assert any("duplicate pipeline id" in error for error in errors)


def test_registry_rejects_invalid_lifecycle_and_stage_statuses():
    registry = _load()
    pipeline = registry["pipelines"][0]
    pipeline["lifecycle_status"] = "running"
    pipeline["stages"]["research"]["status"] = "blocked"
    errors = _errors(registry)
    assert any("invalid lifecycle_status" in error for error in errors)
    assert any("invalid stage status" in error for error in errors)


def test_registry_rejects_stage_skipping():
    registry = _load()
    pipeline = pr.get_pipeline(registry, "two_tranche_adjustable_stop")
    pipeline["current_stage"] = "paper"
    errors = _errors(registry)
    assert any("stage before current_stage" in error for error in errors)

    registry = _load()
    pipeline = pr.get_pipeline(registry, "two_tranche_adjustable_stop")
    pipeline["stages"]["backtest"]["status"] = "active"
    errors = _errors(registry)
    assert any("stages after current_stage must be not_started" in error for error in errors)


def test_registry_rejects_passed_gate_without_decision_record():
    registry = _load()
    pipeline = _approved_pipeline(registry)
    _pass_gate(pipeline["stages"]["research"], "research")
    gate = pipeline["stages"]["research"]["gate"]
    gate["decision_id"] = None
    gate["decision_path"] = None
    errors = _errors(registry)
    assert any("passed gate requires decision_id" in error for error in errors)
    assert any("passed gate requires decision_path" in error for error in errors)


def test_registry_rejects_completed_before_live_production():
    registry = _load()
    pr.get_pipeline(registry, "two_tranche_adjustable_stop")["lifecycle_status"] = "completed"
    errors = _errors(registry)
    assert any("completed pipeline must be at live_production stage" in error for error in errors)


def test_registry_rejects_active_pipeline_with_high_open_issue():
    registry = _load()
    pipeline = pr.get_pipeline(registry, "two_tranche_adjustable_stop")
    pipeline["stages"]["research"]["issues"].append(
        {
            "id": "high-risk",
            "severity": "high",
            "status": "open",
            "summary": "Something material is unresolved.",
            "opened_at": "2026-12-25",
            "resolved_at": None,
        }
    )
    errors = _errors(registry)
    assert any("open high/critical issues" in error for error in errors)


def test_registry_rejects_closed_issue_without_resolved_date():
    registry = _load()
    pipeline = pr.get_pipeline(registry, "two_tranche_adjustable_stop")
    pipeline["stages"]["research"]["issues"].append(
        {
            "id": "closed-without-date",
            "severity": "low",
            "status": "closed",
            "summary": "Closed but missing a date.",
            "opened_at": "2026-12-25",
            "resolved_at": None,
        }
    )
    errors = _errors(registry)
    assert any("closed issue requires resolved_at" in error for error in errors)


def test_registry_rejects_performance_on_later_stage():
    registry = _load()
    pipeline = pr.get_pipeline(registry, "two_tranche_adjustable_stop")
    pipeline["stages"]["paper"]["performance"]["metrics"] = {"sharpe": 1.0}
    errors = _errors(registry)
    assert any("later stage cannot contain performance" in error for error in errors)


def test_registry_requires_known_allocation_policy_and_valid_tolerance():
    registry = _load()
    pipeline = pr.get_pipeline(registry, "two_tranche_adjustable_stop")
    pipeline["asset_allocation_policy"] = "missing_policy"
    pipeline["allocation_tolerance_band_pct_points"]["equity_etf"] = 101
    errors = _errors(registry)
    assert any("unknown asset_allocation_policy" in error for error in errors)
    assert any("tolerance bands must be between" in error for error in errors)


def test_new_gate_cannot_pass_with_unapproved_risk_or_allocation_policy():
    registry = _load()
    pipeline = _approved_pipeline(registry)
    _pass_gate(pipeline["stages"]["research"], "research")
    pipeline["risk_limits"]["status"] = "pending_approval"
    pipeline["allocation_tolerance_status"] = "pending_approval"
    errors = _errors(registry)
    assert any("passing a gate requires approved risk limits" in error for error in errors)
    assert any("passing a gate requires approved allocation tolerance" in error for error in errors)


def test_approved_risk_limits_require_explicit_budget_and_thresholds():
    registry = _load()
    pipeline = pr.get_pipeline(registry, "two_tranche_adjustable_stop")
    pipeline["risk_limits"]["status"] = "approved"
    errors = _errors(registry)
    assert any("approved risk_limits require" in error for error in errors)


def test_oos_requires_completed_frozen_calibration():
    registry = _load()
    pipeline = pr.get_pipeline(registry, "two_tranche_adjustable_stop")
    substages = pipeline["stages"]["backtest"]["sub_stages"]
    substages["calibration"]["status"] = "completed"
    substages["calibration"]["parameters_frozen"] = False
    substages["calibration"]["risk_assessment_status"] = "not_run"
    substages["oos_validation"]["status"] = "active"
    substages["oos_validation"]["parameters_frozen"] = True
    errors = _errors(registry)
    assert any("OOS validation requires completed calibration and frozen parameters" in error for error in errors)


def test_risk_breach_requires_alert_delivery_and_review_record():
    registry = _load()
    pipeline = pr.get_pipeline(registry, "two_tranche_adjustable_stop")
    pipeline["stages"]["backtest"]["sub_stages"]["oos_validation"]["risk_events"] = [
        {"event_id": "risk-1", "occurred_at": "2026-12-26T16:00:00Z", "metric": "daily_var", "threshold": 2.0, "observed": 2.4, "alert_message": "Daily VaR threshold exceeded.", "alert_status": "sent", "review_status": "pending"}
    ]
    errors = _errors(registry)
    assert any("missing required field 'alert_channel'" in error for error in errors)


def test_registry_checks_existing_source_paths():
    registry = _load()
    pipeline = pr.get_pipeline(registry, "two_tranche_adjustable_stop")
    pipeline["source_paths"] = ["research/strategies/does_not_exist"]
    errors = pr.validate_registry(registry, check_paths=True)
    assert any("source path does not exist" in error for error in errors)


def test_registry_cli_validate_list_and_show(capsys):
    assert pr.main(["validate"]) == 0
    assert "OK:" in capsys.readouterr().out
    assert pr.main(["list"]) == 0
    out = capsys.readouterr().out
    assert "two_tranche_adjustable_stop" in out
    assert pr.main(["show", "two_tranche_adjustable_stop"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["id"] == "two_tranche_adjustable_stop"
    assert pr.main(["show", "missing_pipeline"]) == 1


def _approved_pipeline(registry: dict, pipeline_id: str = "two_tranche_adjustable_stop") -> dict:
    pipeline = pr.get_pipeline(registry, pipeline_id)
    risk = pipeline["risk_limits"]
    risk["status"] = "approved"
    risk["capital_budget_usd"] = 100000.0
    risk["daily_var"]["max_loss_pct_capital"] = 2.0
    risk["rolling_drawdown"]["max_loss_pct_capital"] = 5.0
    risk["exposure_limits"]["max_gross_exposure_pct"] = 100.0
    risk["exposure_limits"]["max_single_security_exposure_pct"] = 100.0
    risk["legacy_gate_exemptions"] = []
    pipeline["allocation_tolerance_status"] = "approved"
    pipeline["instrument_risk_profile"].update(
        status="assessed",
        overnight_gap_and_stop_slippage="Pre-registered conservative gap/stop-slippage model.",
        ex_distribution_gap_handling="Backfilled split-adjusted distributions with ex-date gap check.",
        volatility_decay_and_financing_modeled=True,
    )
    pipeline["research_design"]["trial_accounting"].update(
        pre_registered_trials=3,
        actual_trials=2,
        adjustment_method="deflated_sharpe",
        adjusted_significance=0.04,
        notes="Two of three pre-registered trials completed.",
    )
    pipeline["live_monitoring"].update(
        status="configured",
        review_cadence="monthly",
        parity_metric="signal_match_pct",
        slippage_drift_threshold_bps=10.0,
        drawdown_breach_limit_pct=20.0,
        alpha_decay_trigger="rolling_12m_sharpe_below_0.5",
        data_ops_incident_threshold="one_unresolved_incident",
        kill_switch={
            "mode": "manual",
            "owner": "pipeline owner",
            "procedure": "Halt new entries and cancel resting limit orders; manual review.",
            "auto_rebalance": False,
        },
    )
    for stage in pipeline["stages"].values():
        stage["issues"] = []
    return pipeline


def _pass_gate(stage: dict, stage_name: str) -> None:
    stage["status"] = "gate_passed"
    stage["gate"].update(
        status="passed",
        outcome="go",
        decided_at="2027-01-01",
        decision_id="0014",
        decision_path="docs/decisions/0014-gate-5-production-monitoring-leverage-and-trial-accounting.md",
        summary=f"Gate passed for test at {stage_name}.",
    )


def _promote_to(registry: dict, target_stage: str, pipeline_id: str = "two_tranche_adjustable_stop") -> dict:
    pipeline = _approved_pipeline(registry, pipeline_id)
    stages = list(pr.STAGES)
    target_index = stages.index(target_stage)
    for stage_name in stages[: target_index + 1]:
        _pass_gate(pipeline["stages"][stage_name], stage_name)
    pipeline["current_stage"] = target_stage
    pipeline["lifecycle_status"] = "active"
    pipeline["stages"][target_stage]["status"] = "gate_passed"
    return pipeline


def test_leveraged_profile_requires_required_stress_scenarios():
    registry = _load()
    pipeline = _approved_pipeline(registry)
    pipeline["instrument_risk_profile"]["stress_scenarios"] = ["2022_bear"]
    errors = _errors(registry)
    assert any("leveraged profile must include stress scenarios" in error for error in errors)


def test_leveraged_gate_pass_requires_assessed_profile_and_decay_model():
    registry = _load()
    pipeline = _promote_to(registry, "backtest")
    registry_for_assert = registry
    assert _errors(registry_for_assert) == []
    pipeline["instrument_risk_profile"]["status"] = "pending_assessment"
    errors = _errors(registry)
    assert any("leveraged pipeline requires an assessed instrument_risk_profile" in error for error in errors)

    registry = _load()
    pipeline = _promote_to(registry, "backtest")
    pipeline["instrument_risk_profile"]["volatility_decay_and_financing_modeled"] = False
    errors = _errors(registry)
    assert any("leveraged pipeline requires modeled volatility decay and financing costs" in error for error in errors)


def test_gate2_pass_and_formal_oos_require_trial_accounting_disclosure():
    registry = _load()
    pipeline = _promote_to(registry, "backtest")
    pipeline["research_design"]["trial_accounting"].update(
        pre_registered_trials=None,
        actual_trials=None,
        adjustment_method="not_set",
        adjusted_significance=None,
        notes="not disclosed",
    )
    errors = _errors(registry)
    assert any("Gate 2+ pass requires pre-registered and actual trial counts" in error for error in errors)


def test_trial_accounting_adjustment_requires_significance_and_reason():
    registry = _load()
    pipeline = _approved_pipeline(registry)
    pipeline["research_design"]["trial_accounting"]["adjustment_method"] = "deflated_sharpe"
    pipeline["research_design"]["trial_accounting"]["adjusted_significance"] = None
    errors = _errors(registry)
    assert any("requires adjusted_significance" in error for error in errors)

    registry = _load()
    pipeline = _approved_pipeline(registry)
    pipeline["research_design"]["trial_accounting"].update(
        adjustment_method="not_applicable",
        adjusted_significance=None,
        notes="",
    )
    errors = _errors(registry)
    assert any("not_applicable adjustment requires a reason" in error for error in errors)


def test_live_monitoring_rejects_auto_rebalance_and_incomplete_configuration():
    registry = _load()
    pipeline = _approved_pipeline(registry)
    pipeline["live_monitoring"]["kill_switch"]["auto_rebalance"] = True
    errors = _errors(registry)
    assert any("auto_rebalance must be false" in error for error in errors)

    registry = _load()
    pipeline = _approved_pipeline(registry)
    pipeline["live_monitoring"].update(
        status="configured",
        review_cadence=None,
        slippage_drift_threshold_bps=None,
    )
    pipeline["live_monitoring"]["kill_switch"]["owner"] = None
    errors = _errors(registry)
    assert any("configured monitoring requires non-empty review_cadence" in error for error in errors)
    assert any("configured monitoring requires positive slippage_drift_threshold_bps" in error for error in errors)
    assert any("configured monitoring requires non-empty owner" in error for error in errors)


def test_gate4_and_gate5_require_configured_live_monitoring():
    registry = _load()
    pipeline = _promote_to(registry, "live")
    assert _errors(registry) == []
    pipeline["live_monitoring"]["status"] = "not_configured"
    errors = _errors(registry)
    assert any("Gate 4/5 requires configured live_monitoring" in error for error in errors)

    registry = _load()
    pipeline = _promote_to(registry, "live_production")
    assert _errors(registry) == []
    assert pipeline["current_stage"] == "live_production"
    pipeline["live_monitoring"]["status"] = "not_configured"
    errors = _errors(registry)
    assert any("Gate 4/5 requires configured live_monitoring" in error for error in errors)


def test_gate5_requires_decision_record_and_prior_stage_gates():
    registry = _load()
    _promote_to(registry, "live_production")
    assert _errors(registry) == []
    pipeline = pr.get_pipeline(registry, "two_tranche_adjustable_stop")
    gate = pipeline["stages"]["live_production"]["gate"]
    gate["decision_id"] = None
    gate["decision_path"] = None
    errors = _errors(registry)
    assert any("passed gate requires decision_id" in error for error in errors)
    assert any("passed gate requires decision_path" in error for error in errors)


@pytest.mark.parametrize(
    "marker",
    [
        "research → backtest → paper → live",
        "governance/pipelines/registry.json",
        "active",
        "on_hold",
        "blocked",
        "completed",
        "retired",
        "issues",
        "performance",
        "next_step",
        "asset_allocation_policy",
        "allocation_tolerance_band_pct_points",
        "allocation_tolerance_status",
        "risk_limits",
        "security selection",
        "calibration",
        "oos_validation",
        "risk_events",
        "pending_manual",
        "allocation_events",
        "daily_var",
        "expected_shortfall",
        "Expected shortfall",
        "capital_sleeves",
        "max_drawdown",
        "Rolling drawdown",
        "Sortino ratio",
        "scheduled recurring portfolio rebalance review",
        "Registration defaults",
        "balanced_70_10_20",
        "investment_universe",
        "strategy universe",
        "strategy_families",
        "strategy_universe.json",
        "research_only",
        "Registration selection requirement",
        "strategy number",
        "live_production",
        "instrument_risk_profile",
        "trial_accounting",
        "live_monitoring",
        "2020_covid_crash",
        "2022_bear",
        "auto_rebalance",
        "Gate 5",
    ],
)
def test_pipeline_policy_documents_status_model(marker):
    policy = (GOVERNANCE / "pipelines.md").read_text(encoding="utf-8")
    assert marker in policy


def test_registry_is_linked_from_governance_and_entry_docs():
    governance_readme = (GOVERNANCE / "README.md").read_text(encoding="utf-8")
    gates = (GOVERNANCE / "validation-gates.md").read_text(encoding="utf-8")
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    index = (ROOT / "docs" / "index.md").read_text(encoding="utf-8")
    architecture = (ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
    runbook = (ROOT / "docs" / "runbook.md").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "pipelines.md" in governance_readme
    assert "pipelines/registry.json" in governance_readme
    assert "pipelines.md" in gates
    assert "pipelines/registry.json" in gates
    assert "pipelines/registry.json" in agents
    assert "pipelines.md" in agents
    assert "pipelines.md" in index
    assert "pipelines/registry.json" in index
    assert "pipelines/registry.json" in architecture
    assert "governance.pipeline_registry validate" in runbook
    assert "pipelines.md" in readme
    assert "pipelines/registry.json" in readme
    assert "strategy-universe.md" in governance_readme
    assert "strategies/strategy_universe.json" in governance_readme
    assert "strategy-universe.md" in gates
    assert "strategies/strategy_universe.json" in gates
    assert "strategies/strategy_universe.json" in agents
    assert "strategy-universe.md" in index
    assert "strategies/strategy_universe.json" in index
    assert "strategy-universe.md" in readme
    assert "strategies/strategy_universe.json" in readme
    assert "strategy_universe.json" in architecture
    assert "0014-gate-5-production-monitoring-leverage-and-trial-accounting.md" in governance_readme
    assert "0014-gate-5-production-monitoring-leverage-and-trial-accounting.md" in gates
    assert "0014-gate-5-production-monitoring-leverage-and-trial-accounting.md" in index


def test_strategy_universe_doc_covers_taxonomy_and_rules():
    doc = (GOVERNANCE / "strategy-universe.md").read_text(encoding="utf-8")
    for marker in (
        "Strategy universe",
        "strategy_families",
        "two_tranche_adjustable_stop",
        "high_frequency",
        "research_only",
        "Strategy numbers",
        "#1",
        "python -m governance.strategy_universe validate",
        "python -m governance.pipeline_registry validate",
    ):
        assert marker in doc


def test_strategy_universe_decisions_and_docs_are_linked():
    assert (ROOT / "docs" / "decisions" / "0010-strategy-universe.md").is_file()
    assert (ROOT / "docs" / "decisions" / "0016-cleanup-and-register-tecl-tqqq-two-tranche.md").is_file()
    strategies_doc = (ROOT / "docs" / "strategies.md").read_text(encoding="utf-8")
    universes_doc = (ROOT / "docs" / "universes.md").read_text(encoding="utf-8")
    runbook = (ROOT / "docs" / "runbook.md").read_text(encoding="utf-8")
    assert "strategy-universe.md" in strategies_doc
    assert "strategy_universe.json" in universes_doc
    assert "python -m governance.strategy_universe validate" in runbook
