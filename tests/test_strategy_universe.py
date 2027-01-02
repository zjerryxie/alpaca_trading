"""Focused strategy universe catalogue, validator and CLI tests."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from governance import strategy_universe as su

ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = (
    ROOT / "governance" / "strategies" / "strategy_universe.json"
)


def _load() -> dict:
    return copy.deepcopy(su.load_strategy_universe(CATALOG_PATH))


def test_strategy_universe_exists_and_is_valid():
    assert CATALOG_PATH.is_file()
    data = su.load_strategy_universe(CATALOG_PATH)
    assert su.validate_strategy_universe(data) == []
    assert data["name"] == "Strategy_universe"
    assert data["schema_version"] == 1
    assert su.available_family_ids(data) == (
        "two_tranche_adjustable_stop",
        "mean_reversion",
        "vwma_volume_breakdown",
    )
    assert [family["number"] for family in data["families"]] == [1, 2, 3]
    assert su.family_numbers(data)["two_tranche_adjustable_stop"] == 1
    assert su.family_numbers(data)["mean_reversion"] == 2
    assert su.family_numbers(data)["vwma_volume_breakdown"] == 3
    excluded_ids = {item["id"] for item in data["excluded"]}
    assert "high_frequency" in excluded_ids
    assert "market_making" in excluded_ids
    assert not excluded_ids.intersection(su.available_family_ids(data))


def test_fit_levels_cover_initial_focus_set():
    data = _load()
    fits = {family["id"]: family["fit"] for family in data["families"]}
    assert set(fits.values()) <= set(su.FIT_LEVELS)
    assert fits["two_tranche_adjustable_stop"] == "conditional"
    assert fits["mean_reversion"] == "primary"
    assert fits["vwma_volume_breakdown"] == "conditional"


def test_strategy_universe_rejects_duplicate_family_and_bad_fit():
    data = _load()
    data["families"].append(copy.deepcopy(data["families"][0]))
    data["families"][1]["number"] = 2
    errors = su.validate_strategy_universe(data)
    assert any("duplicate family id" in error for error in errors)

    data = _load()
    data["families"][0]["fit"] = "guaranteed"
    errors = su.validate_strategy_universe(data)
    assert any("fit must be one of" in error for error in errors)


def test_strategy_universe_rejects_duplicate_or_invalid_numbers():
    data = _load()
    second = copy.deepcopy(data["families"][0])
    second["id"] = "second_family"
    second["number"] = data["families"][0]["number"]
    data["families"].append(second)
    errors = su.validate_strategy_universe(data)
    assert any("duplicate strategy number 1" in error for error in errors)

    data = _load()
    data["families"][0]["number"] = 0
    errors = su.validate_strategy_universe(data)
    assert any("number must be a positive integer" in error for error in errors)

    data = _load()
    data["families"][0].pop("number")
    errors = su.validate_strategy_universe(data)
    assert any("missing required field 'number'" in error for error in errors)


def test_get_family_resolves_id_or_number():
    data = _load()
    assert su.get_family(data, "two_tranche_adjustable_stop")["number"] == 1
    assert su.get_family(data, 1)["id"] == "two_tranche_adjustable_stop"
    assert su.get_family(data, "#1")["id"] == "two_tranche_adjustable_stop"
    assert su.get_family(data, "1")["id"] == "two_tranche_adjustable_stop"
    assert su.get_family(data, 2)["id"] == "mean_reversion"
    assert su.get_family(data, "#2")["id"] == "mean_reversion"
    assert su.get_family(data, 3)["id"] == "vwma_volume_breakdown"
    assert su.get_family(data, "#3")["id"] == "vwma_volume_breakdown"
    with pytest.raises(KeyError):
        su.get_family(data, 4)
    with pytest.raises(KeyError):
        su.get_family(data, 99)


def test_strategy_universe_rejects_missing_fields_and_excluded_collision():
    data = _load()
    data["families"][0].pop("evidence_focus")
    errors = su.validate_strategy_universe(data)
    assert any("missing required field 'evidence_focus'" in error for error in errors)

    data = _load()
    data["excluded"].append(
        {
            "id": data["families"][0]["id"],
            "name": "collision",
            "reason": "not allowed",
        }
    )
    errors = su.validate_strategy_universe(data)
    assert any("cannot be both registered and excluded" in error for error in errors)


def test_strategy_universe_rejects_missing_required_catalogue_sections():
    assert su.validate_strategy_universe([]) == [
        "Strategy universe root must be a JSON object."
    ]
    data = _load()
    data.pop("families")
    errors = su.validate_strategy_universe(data)
    assert "families must be a non-empty list." in errors


def test_strategy_universe_cli_validate_list_and_show(capsys):
    assert su.main(["validate"]) == 0
    assert "OK:" in capsys.readouterr().out
    assert su.main(["list"]) == 0
    out = capsys.readouterr().out
    assert "two_tranche_adjustable_stop" in out
    assert "#1" in out
    assert su.main(["show", "two_tranche_adjustable_stop"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["id"] == "two_tranche_adjustable_stop"
    assert shown["number"] == 1
    assert su.main(["show", "#1"]) == 0
    assert json.loads(capsys.readouterr().out)["id"] == "two_tranche_adjustable_stop"
    assert su.main(["show", "1"]) == 0
    assert json.loads(capsys.readouterr().out)["id"] == "two_tranche_adjustable_stop"
    assert su.main(["show", "#2"]) == 0
    assert json.loads(capsys.readouterr().out)["id"] == "mean_reversion"
    assert su.main(["show", "#3"]) == 0
    assert json.loads(capsys.readouterr().out)["id"] == "vwma_volume_breakdown"
    assert su.main(["show", "missing_family"]) == 1
