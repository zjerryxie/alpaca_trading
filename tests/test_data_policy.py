"""Repository-wide data policy catalogue, validator and CLI tests."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from governance import data_policy as dp

ROOT = Path(__file__).resolve().parents[1]
GOVERNANCE = ROOT / "governance"
POLICY_PATH = GOVERNANCE / "data" / "policy.json"


def _load() -> dict:
    return copy.deepcopy(dp.load_data_policy(POLICY_PATH))


def test_data_policy_exists_and_is_valid():
    assert POLICY_PATH.is_file()
    data = dp.load_data_policy(POLICY_PATH)
    assert dp.validate_data_policy(data) == []
    assert data["name"] == "Data_policy"
    assert data["schema_version"] == 2
    assert data["status"] == "canonical"
    assert data["stage_order"] == list(dp.STAGE_ORDER)
    assert [stage["id"] for stage in data["stages"]] == list(dp.STAGE_ORDER)
    assert [stage["number"] for stage in data["stages"]] == [1, 2, 3, 4, 5, 6]
    assert [split["id"] for split in data["splits"]] == list(dp.SPLIT_IDS)
    assert [assignment["id"] for assignment in data["assignments"]] == [
        "calibration_fit",
        "validation_selection",
        "out_of_sample_final",
        "forward_paper",
        "live_production",
    ]
    assert data["assignment_rules"]


def test_data_policy_assignments_bind_partitions_to_stages_and_gates():
    data = _load()
    assignments = {item["id"]: item for item in data["assignments"]}
    calibration = assignments["calibration_fit"]
    validation = assignments["validation_selection"]
    oos = assignments["out_of_sample_final"]
    paper = assignments["forward_paper"]
    live = assignments["live_production"]

    assert calibration["partition"] == "calibration"
    assert "research" in calibration["assigned_stages"]
    assert calibration["may_feed_gate2_evidence"] is False
    assert "repeatable" in calibration["reuse"]

    assert validation["partition"] == "validation"
    assert validation["may_feed_gate2_evidence"] is False
    assert "single" in validation["reuse"]
    assert validation["requires_frozen_design"] is False
    assert any("not used for parameter fitting" in item for item in validation["preconditions"])

    assert oos["partition"] == "out_of_sample"
    assert oos["may_feed_gate2_evidence"] is True
    assert oos["requires_frozen_design"] is True
    assert "single_use" in oos["reuse"]
    assert oos["supports_gate"] == "Gate 2"

    assert paper["partition"] == "forward_paper"
    assert paper["may_feed_gate2_evidence"] is False
    assert paper["supports_gate"] == "Gate 3"
    assert paper["assigned_stages"] == ["paper"]

    assert live["partition"] == "live_production"
    assert live["may_feed_gate2_evidence"] is False
    assert live["supports_gate"].startswith("Gate 4")
    assert "Gate 5" in live["supports_gate"]
    assert live["assigned_stages"] == ["live", "live_production"]
    assert any("console_*" in rule for rule in data["security_rules"]) or any(
        "console_*" in rule for rule in data["storage_targets"][1].values()
    )


def test_data_policy_splits_define_uses_and_prohibitions():
    data = _load()
    splits = {split["id"]: split for split in data["splits"]}
    assert "calibration" in splits
    assert "validation" in splits
    assert "out_of_sample" in splits
    assert "OOS" in splits["out_of_sample"]["aliases"]
    assert splits["calibration"]["allowed_use"]
    assert splits["calibration"]["prohibited_use"]
    assert splits["validation"]["allowed_use"]
    assert splits["validation"]["prohibited_use"]
    assert splits["out_of_sample"]["prohibited_use"]
    for split in splits.values():
        assert split["purpose"]
        assert split["allowed_use"]
        assert split["prohibited_use"]


def test_data_policy_records_approved_sources_and_storage_targets():
    data = _load()
    sources = {source["id"]: source for source in data["approved_sources"]}
    assert sources["alpaca_iex"]["status"] == "approved_default"
    assert sources["alpaca_iex"]["feed"] == "IEX"
    assert sources["alpaca_iex"]["adjustment"] == "split"
    assert "alpaca_sip" in sources
    assert "external_macro_event" in sources
    targets = {target["id"]: target for target in data["storage_targets"]}
    assert targets["local_parquet_cache"]["status"] == "implemented"
    assert targets["mysql_redwood_alpaca_mirror"]["status"] == "implemented"
    assert targets["mysql_market_data_future"]["status"] == "future_not_implemented"
    # The existing MySQL boundary is explicit: only alpaca_* reporting tables.
    assert any("alpaca_" in rule and "console_*" in rule for rule in data["security_rules"])
    assert any("zxie24$Trading" in rule for rule in data["security_rules"])
    # Backup and secret-hygiene rules must be present.
    assert data["backup_rules"]
    assert any("restore" in rule.lower() for rule in data["backup_rules"])
    assert any("secret" in rule.lower() for rule in data["security_rules"])


def test_data_policy_rejects_bad_stage_order_and_numbers():
    data = _load()
    data["stage_order"] = ["collection", "cleaning"]
    errors = dp.validate_data_policy(data)
    assert any("stage_order must be exactly" in error for error in errors)

    data = _load()
    data["stages"][0]["number"] = 2
    errors = dp.validate_data_policy(data)
    assert any("number must be 1" in error for error in errors)

    data = _load()
    data["stages"][1], data["stages"][2] = data["stages"][2], data["stages"][1]
    errors = dp.validate_data_policy(data)
    assert any("stages must appear in order" in error for error in errors)


def test_data_policy_rejects_missing_fields_and_bad_split_order():
    data = _load()
    data["stages"][0].pop("required_controls")
    errors = dp.validate_data_policy(data)
    assert any("missing required field 'required_controls'" in error for error in errors)

    data = _load()
    data["stages"][0]["required_controls"] = []
    errors = dp.validate_data_policy(data)
    assert any("required_controls must be a non-empty list" in error for error in errors)

    data = _load()
    data["splits"][1], data["splits"][2] = data["splits"][2], data["splits"][1]
    errors = dp.validate_data_policy(data)
    assert any("splits must appear in order" in error for error in errors)

    data = _load()
    data["splits"][0]["prohibited_use"] = []
    errors = dp.validate_data_policy(data)
    assert any("prohibited_use must be a non-empty list" in error for error in errors)


def test_data_policy_rejects_duplicate_sources_and_targets_and_bad_root():
    assert dp.validate_data_policy([]) == [
        "Data policy root must be a JSON object."
    ]

    data = _load()
    data["approved_sources"][1]["id"] = data["approved_sources"][0]["id"]
    errors = dp.validate_data_policy(data)
    assert any("duplicate source id" in error for error in errors)

    data = _load()
    data["storage_targets"][1]["id"] = data["storage_targets"][0]["id"]
    errors = dp.validate_data_policy(data)
    assert any("duplicate storage target id" in error for error in errors)

    data = _load()
    data["backup_rules"] = []
    errors = dp.validate_data_policy(data)
    assert "backup_rules must be a non-empty list of strings." in errors

    data = _load()
    data.pop("splits")
    errors = dp.validate_data_policy(data)
    assert "splits must be a non-empty list." in errors


def test_data_policy_rejects_bad_assignments():
    data = _load()
    data.pop("assignments")
    errors = dp.validate_data_policy(data)
    assert "assignments must be a non-empty list." in errors

    data = _load()
    data["assignments"][1]["may_feed_gate2_evidence"] = True
    errors = dp.validate_data_policy(data)
    assert any("only out_of_sample may feed Gate 2 evidence" in error for error in errors)

    data = _load()
    data["assignments"][2]["requires_frozen_design"] = False
    errors = dp.validate_data_policy(data)
    assert any("must require frozen design" in error for error in errors)

    data = _load()
    data["assignments"][2]["reuse"] = "repeatable"
    errors = dp.validate_data_policy(data)
    assert any("must be single-use" in error for error in errors)

    data = _load()
    data["assignments"][1]["id"] = data["assignments"][0]["id"]
    errors = dp.validate_data_policy(data)
    assert any("duplicate assignment id" in error for error in errors)

    data = _load()
    data["assignments"][3]["partition"] = "unknown_partition"
    errors = dp.validate_data_policy(data)
    assert any("unknown assignment partition" in error for error in errors)
    assert any("missing data-usage assignment for partition 'forward_paper'" in error for error in errors)

    data = _load()
    data["assignments"] = [item for item in data["assignments"] if item["partition"] != "validation"]
    errors = dp.validate_data_policy(data)
    assert any("missing data-usage assignment for partition 'validation'" in error for error in errors)

    data = _load()
    data["assignments"][0].pop("post_use_action")
    errors = dp.validate_data_policy(data)
    assert any("missing required field 'post_use_action'" in error for error in errors)


def test_data_policy_get_item_and_cli(capsys):
    data = _load()
    assert dp.get_item(data, "collection")["number"] == 1
    assert dp.get_item(data, "out_of_sample")["id"] == "out_of_sample"
    assert dp.get_item(data, "out_of_sample_final")["partition"] == "out_of_sample"
    assert dp.get_item(data, "forward_paper")["partition"] == "forward_paper"
    with pytest.raises(KeyError):
        dp.get_item(data, "missing_item")

    assert dp.main(["validate"]) == 0
    assert "OK:" in capsys.readouterr().out
    assert dp.main(["list"]) == 0
    out = capsys.readouterr().out
    assert "collection" in out
    assert "cleaning" in out
    assert "normalization" in out
    assert "split" in out
    assert "backup" in out
    assert "storage" in out
    assert "calibration" in out
    assert "validation" in out
    assert "out_of_sample" in out
    assert "Assignments:" in out
    assert "out_of_sample_final" in out
    assert dp.main(["assignments"]) == 0
    assignments_out = capsys.readouterr().out
    assert "out_of_sample_final" in assignments_out
    assert "Gate 2" in assignments_out
    assert "Gate 3" in assignments_out
    assert "Gate 4" in assignments_out
    assert "Gate 5" in assignments_out
    assert dp.main(["show", "out_of_sample"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["id"] == "out_of_sample"
    assert dp.main(["show", "out_of_sample_final"]) == 0
    shown_assignment = json.loads(capsys.readouterr().out)
    assert shown_assignment["may_feed_gate2_evidence"] is True
    assert dp.main(["show", "missing_item"]) == 1


def test_data_policy_docs_and_decision_are_linked():
    assert (ROOT / "docs" / "decisions" / "0011-data-policy.md").is_file()
    decision_0012 = ROOT / "docs" / "decisions" / "0012-data-usage-assignments.md"
    assert decision_0012.is_file()
    decision_text = decision_0012.read_text(encoding="utf-8")
    for marker in (
        "Data-usage assignments",
        "calibration_fit",
        "validation_selection",
        "out_of_sample_final",
        "forward_paper",
        "live_production",
        "Gate 2 only",
        "schema version moves from 1 to 2",
    ):
        assert marker in decision_text
    policy_doc = (GOVERNANCE / "data-policy.md").read_text(encoding="utf-8")
    for marker in (
        "Data Policy",
        "Data collection (data source)",
        "Data cleaning",
        "Data normalization",
        "Data split",
        "Data backup",
        "Data storage (MySQL",
        "Calibration",
        "Validation",
        "Out-of-sample",
        "Data-usage assignment",
        "calibration_fit",
        "validation_selection",
        "out_of_sample_final",
        "forward_paper",
        "live_production",
        "Gate 2 only",
        "python -m governance.data_policy validate",
        "python -m governance.data_policy assignments",
        "console_*",
        "zxie24$Trading",
        "verify restore",
        "split_oos",
    ):
        assert marker in policy_doc

    data_doc = (ROOT / "docs" / "data.md").read_text(encoding="utf-8")
    assert "governance/data-policy.md" in data_doc
    assert "python -m governance.data_policy validate" in data_doc
    assert "python -m governance.data_policy assignments" in data_doc
    assert "calibration" in data_doc
    assert "out-of-sample" in data_doc.lower()
    assert "data-usage assignment" in data_doc.lower()
    assert "out_of_sample_final" in data_doc

    index = (ROOT / "docs" / "index.md").read_text(encoding="utf-8")
    assert "data-policy.md" in index
    assert "data/policy.json" in index
    assert "0011-data-policy.md" in index
    assert "0012-data-usage-assignments.md" in index

    governance_readme = (GOVERNANCE / "README.md").read_text(encoding="utf-8")
    gates = (GOVERNANCE / "validation-gates.md").read_text(encoding="utf-8")
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    architecture = (ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
    runbook = (ROOT / "docs" / "runbook.md").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    evidence = (ROOT / "docs" / "backtest-evidence.md").read_text(encoding="utf-8")
    troubleshooting = (ROOT / "docs" / "troubleshooting.md").read_text(
        encoding="utf-8"
    )

    for text in (governance_readme, gates, agents, readme):
        assert "data-policy.md" in text
        assert "data/policy.json" in text
    assert "python -m governance.data_policy validate" in gates
    assert "python -m governance.data_policy assignments" in gates
    assert "python -m governance.data_policy validate" in runbook
    assert "python -m governance.data_policy assignments" in runbook
    assert "data-policy.md" in architecture
    assert "data/policy.json" in architecture
    assert "data-policy.md" in evidence
    assert "data-policy.md" in troubleshooting
    assert "0012-data-usage-assignments.md" in troubleshooting
    for text in (agents, readme, gates):
        assert "out_of_sample_final" in text or "out-of-sample" in text.lower()
