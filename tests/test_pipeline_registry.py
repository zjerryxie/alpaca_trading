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
    assert registry["schema_version"] == 2
    ids = {pipeline["id"] for pipeline in registry["pipelines"]}
    assert ids == {
        "strategy_1",
        "adaptive_trading",
        "hybrid_sma_rsi",
        "mtf_rsi_pullback",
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
    pipeline = pr.get_pipeline(registry, "hybrid_sma_rsi")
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
    pipeline = pr.get_pipeline(registry, "hybrid_sma_rsi")
    pipeline.pop("scope")
    assert _errors(registry) == []
    effective = pr.resolve_pipeline_defaults(pipeline, registry)
    assert effective["scope"] == {"universe": "ETF_universe"}


def test_pipeline_explicit_allocation_overrides_defaults():
    registry = _load()
    pipeline = pr.get_pipeline(registry, "strategy_1")
    effective = pr.resolve_pipeline_defaults(pipeline, registry)
    assert effective["asset_allocation_policy"] == "single_equity_etf_tactical_cash"
    assert effective["scope"]["universe"] == "ETF_universe"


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


def test_strategy_1_blocks_on_failed_backtest_gate():
    pipeline = pr.get_pipeline(_load(), "strategy_1")
    assert pipeline["lifecycle_status"] == "blocked"
    assert pipeline["current_stage"] == "backtest"
    assert pipeline["stages"]["research"]["gate"]["status"] == "passed"
    assert pipeline["stages"]["backtest"]["gate"]["status"] == "failed"
    assert pipeline["stages"]["paper"]["status"] == "not_started"
    assert any(
        issue["status"] == "open" and issue["severity"] == "high"
        for issue in pipeline["stages"]["backtest"]["issues"]
    )


def test_registry_rejects_duplicate_pipeline_ids():
    registry = _load()
    registry["pipelines"][1]["id"] = registry["pipelines"][0]["id"]
    errors = _errors(registry)
    assert any("duplicate pipeline id" in error for error in errors)


def test_registry_rejects_invalid_lifecycle_and_stage_statuses():
    registry = _load()
    registry["pipelines"][0]["lifecycle_status"] = "running"
    registry["pipelines"][1]["stages"]["research"]["status"] = "blocked"
    errors = _errors(registry)
    assert any("invalid lifecycle_status" in error for error in errors)
    assert any("invalid stage status" in error for error in errors)


def test_registry_rejects_stage_skipping():
    registry = _load()
    pipeline = pr.get_pipeline(registry, "hybrid_sma_rsi")
    pipeline["current_stage"] = "paper"
    errors = _errors(registry)
    assert any("stage before current_stage" in error for error in errors)

    registry = _load()
    pipeline = pr.get_pipeline(registry, "hybrid_sma_rsi")
    pipeline["stages"]["backtest"]["status"] = "active"
    errors = _errors(registry)
    assert any("stages after current_stage must be not_started" in error for error in errors)


def test_registry_rejects_passed_gate_without_decision_record():
    registry = _load()
    gate = pr.get_pipeline(registry, "strategy_1")["stages"]["research"]["gate"]
    gate["decision_id"] = None
    gate["decision_path"] = None
    errors = _errors(registry)
    assert any("passed gate requires decision_id" in error for error in errors)
    assert any("passed gate requires decision_path" in error for error in errors)


def test_registry_rejects_completed_before_live():
    registry = _load()
    pr.get_pipeline(registry, "strategy_1")["lifecycle_status"] = "completed"
    errors = _errors(registry)
    assert any("completed pipeline must be at live stage" in error for error in errors)


def test_registry_rejects_active_pipeline_with_high_open_issue():
    registry = _load()
    pipeline = pr.get_pipeline(registry, "hybrid_sma_rsi")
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
    pipeline = pr.get_pipeline(registry, "hybrid_sma_rsi")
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
    pipeline = pr.get_pipeline(registry, "hybrid_sma_rsi")
    pipeline["stages"]["paper"]["performance"]["metrics"] = {"sharpe": 1.0}
    errors = _errors(registry)
    assert any("later stage cannot contain performance" in error for error in errors)


def test_registry_requires_known_allocation_policy_and_valid_tolerance():
    registry = _load()
    pipeline = pr.get_pipeline(registry, "hybrid_sma_rsi")
    pipeline["asset_allocation_policy"] = "missing_policy"
    pipeline["allocation_tolerance_band_pct_points"]["equity_etf"] = 101
    errors = _errors(registry)
    assert any("unknown asset_allocation_policy" in error for error in errors)
    assert any("tolerance bands must be between" in error for error in errors)


def test_new_gate_cannot_pass_with_unapproved_risk_or_allocation_policy():
    registry = _load()
    pipeline = pr.get_pipeline(registry, "strategy_1")
    pipeline["risk_limits"]["legacy_gate_exemptions"] = []
    errors = _errors(registry)
    assert any("passing a gate requires approved risk limits" in error for error in errors)
    assert any("passing a gate requires approved allocation tolerance" in error for error in errors)


def test_approved_risk_limits_require_explicit_budget_and_thresholds():
    registry = _load()
    pipeline = pr.get_pipeline(registry, "hybrid_sma_rsi")
    pipeline["risk_limits"]["status"] = "approved"
    errors = _errors(registry)
    assert any("approved risk_limits require" in error for error in errors)


def test_oos_requires_completed_frozen_calibration():
    registry = _load()
    pipeline = pr.get_pipeline(registry, "strategy_1")
    pipeline["stages"]["backtest"]["sub_stages"]["calibration"]["parameters_frozen"] = False
    errors = _errors(registry)
    assert any("OOS validation requires completed calibration and frozen parameters" in error for error in errors)


def test_risk_breach_requires_alert_delivery_and_review_record():
    registry = _load()
    pipeline = pr.get_pipeline(registry, "hybrid_sma_rsi")
    pipeline["stages"]["backtest"]["sub_stages"]["oos_validation"]["risk_events"] = [
        {"event_id": "risk-1", "occurred_at": "2026-12-26T16:00:00Z", "metric": "daily_var", "threshold": 2.0, "observed": 2.4, "alert_message": "Daily VaR threshold exceeded.", "alert_status": "sent", "review_status": "pending"}
    ]
    errors = _errors(registry)
    assert any("missing required field 'alert_channel'" in error for error in errors)


def test_registry_checks_existing_source_paths():
    registry = _load()
    pipeline = pr.get_pipeline(registry, "hybrid_sma_rsi")
    pipeline["source_paths"] = ["research/strategies/does_not_exist"]
    errors = pr.validate_registry(registry, check_paths=True)
    assert any("source path does not exist" in error for error in errors)


def test_registry_cli_validate_list_and_show(capsys):
    assert pr.main(["validate"]) == 0
    assert "OK:" in capsys.readouterr().out
    assert pr.main(["list"]) == 0
    out = capsys.readouterr().out
    for pipeline_id in (
        "strategy_1",
        "adaptive_trading",
        "hybrid_sma_rsi",
        "mtf_rsi_pullback",
    ):
        assert pipeline_id in out
    assert pr.main(["show", "strategy_1"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["id"] == "strategy_1"
    assert pr.main(["show", "missing_pipeline"]) == 1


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
        "Rolling drawdown",
        "Sortino ratio",
        "scheduled recurring portfolio rebalance review",
        "Registration defaults",
        "balanced_70_10_20",
        "investment_universe",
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
