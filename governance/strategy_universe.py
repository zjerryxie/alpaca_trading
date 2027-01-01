"""Loader, validator and CLI for the focused strategy universe.

The strategy universe is the canonical catalogue of strategy families that
pipelines may reference. It mirrors the role of ``core/universes/`` for symbols:
only families registered in ``governance/strategies/strategy_universe.json`` may
be used by a pipeline in ``governance/pipelines/registry.json``.

Registration in this catalogue is taxonomy only. It never approves a strategy,
allocation, risk budget or stage gate.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STRATEGY_UNIVERSE_PATH = (
    REPO_ROOT / "governance" / "strategies" / "strategy_universe.json"
)

FIT_LEVELS = ("primary", "conditional", "research_only")

_FAMILY_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_FAMILY_REQUIRED = (
    "id",
    "number",
    "name",
    "aliases",
    "summary",
    "hypothesis",
    "signal_examples",
    "typical_horizon",
    "direction",
    "data_requirements",
    "execution_requirements",
    "evidence_focus",
    "fit",
    "fit_notes",
)

_STRING_LIST_FIELDS = (
    "aliases",
    "signal_examples",
    "data_requirements",
    "execution_requirements",
    "evidence_focus",
)


class StrategyUniverseError(ValueError):
    """Raised when the strategy universe cannot be loaded or validated."""


def _is_nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_date(value: Any) -> bool:
    if not isinstance(value, str) or not _DATE_RE.fullmatch(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def _is_string_list(value: Any) -> bool:
    return isinstance(value, list) and all(_is_nonempty_str(item) for item in value)


def _is_positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def load_strategy_universe(path: str | Path | None = None) -> dict[str, Any]:
    """Load the strategy universe JSON from *path* (default: canonical file)."""
    universe_path = (
        Path(path) if path is not None else DEFAULT_STRATEGY_UNIVERSE_PATH
    )
    try:
        raw = universe_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise StrategyUniverseError(
            f"Cannot read strategy universe {universe_path}: {exc}"
        ) from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise StrategyUniverseError(
            f"Strategy universe {universe_path} is not valid JSON: {exc}"
        ) from exc
    if not isinstance(data, dict):
        raise StrategyUniverseError(
            f"Strategy universe {universe_path} must be a JSON object."
        )
    return data


def validate_strategy_universe(data: Any) -> list[str]:
    """Return validation errors; an empty list means the catalogue is valid."""
    if not isinstance(data, dict):
        return ["Strategy universe root must be a JSON object."]

    errors: list[str] = []
    if data.get("schema_version") != 1:
        errors.append("schema_version must be 1.")
    if not _is_nonempty_str(data.get("name")):
        errors.append("name must be a non-empty string.")
    if data.get("status") != "canonical":
        errors.append("status must be 'canonical'.")
    if not _is_date(data.get("updated_at")):
        errors.append("updated_at must be YYYY-MM-DD.")
    if not _is_nonempty_str(data.get("description")):
        errors.append("description must be a non-empty string.")

    policy = data.get("policy")
    if not isinstance(policy, dict):
        errors.append("policy must be an object.")
    else:
        for field in ("registration_rule", "focus_rule", "promotion_rule", "llm_rule"):
            if not _is_nonempty_str(policy.get(field)):
                errors.append(f"policy.{field} must be a non-empty string.")

    families = data.get("families")
    if not isinstance(families, list) or not families:
        errors.append("families must be a non-empty list.")
        families = []

    seen_ids: set[str] = set()
    seen_numbers: set[int] = set()
    for index, family in enumerate(families):
        where = f"families[{index}]"
        if not isinstance(family, dict):
            errors.append(f"{where}: family must be an object.")
            continue
        for field in _FAMILY_REQUIRED:
            if field not in family:
                errors.append(f"{where}: missing required field '{field}'.")
        family_id = family.get("id")
        if not _is_nonempty_str(family_id) or not _FAMILY_ID_RE.fullmatch(family_id):
            errors.append(f"{where}: id must be lowercase snake_case.")
        else:
            where = f"families[{family_id}]"
            if family_id in seen_ids:
                errors.append(f"{where}: duplicate family id.")
            seen_ids.add(family_id)
        number = family.get("number")
        if not _is_positive_int(number):
            errors.append(f"{where}: number must be a positive integer.")
        elif number in seen_numbers:
            errors.append(f"{where}: duplicate strategy number {number}.")
        else:
            seen_numbers.add(number)
        for field in (
            "name",
            "summary",
            "hypothesis",
            "typical_horizon",
            "direction",
            "fit_notes",
        ):
            if not _is_nonempty_str(family.get(field)):
                errors.append(f"{where}: {field} must be a non-empty string.")
        if family.get("fit") not in FIT_LEVELS:
            errors.append(
                f"{where}: fit must be one of {', '.join(FIT_LEVELS)}."
            )
        for field in _STRING_LIST_FIELDS:
            value = family.get(field)
            if not isinstance(value, list) or not all(
                _is_nonempty_str(item) for item in value
            ):
                errors.append(f"{where}: {field} must be a list of non-empty strings.")
            elif field != "aliases" and not value:
                errors.append(f"{where}: {field} must not be empty.")

    excluded = data.get("excluded", [])
    if not isinstance(excluded, list):
        errors.append("excluded must be a list.")
        excluded = []
    excluded_ids: set[str] = set()
    for index, item in enumerate(excluded):
        where = f"excluded[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{where}: excluded entry must be an object.")
            continue
        for field in ("id", "name", "reason"):
            if not _is_nonempty_str(item.get(field)):
                errors.append(f"{where}: {field} must be a non-empty string.")
        excluded_id = item.get("id")
        if _is_nonempty_str(excluded_id):
            if excluded_id in excluded_ids:
                errors.append(f"{where}: duplicate excluded id '{excluded_id}'.")
            excluded_ids.add(excluded_id)
            if excluded_id in seen_ids:
                errors.append(
                    f"{where}: '{excluded_id}' cannot be both registered and excluded."
                )
    return errors


def available_family_ids(data: dict[str, Any] | None = None) -> tuple[str, ...]:
    """Return registered strategy family ids in catalogue order."""
    universe = data if data is not None else load_strategy_universe()
    families = universe.get("families", []) if isinstance(universe, dict) else []
    return tuple(
        family["id"]
        for family in families
        if isinstance(family, dict) and _is_nonempty_str(family.get("id"))
    )


def family_numbers(data: dict[str, Any] | None = None) -> dict[str, int]:
    """Return a mapping of registered family id -> convenience strategy number."""
    universe = data if data is not None else load_strategy_universe()
    families = universe.get("families", []) if isinstance(universe, dict) else []
    return {
        family["id"]: family["number"]
        for family in families
        if isinstance(family, dict)
        and _is_nonempty_str(family.get("id"))
        and _is_positive_int(family.get("number"))
    }


def get_family(data: dict[str, Any], reference: str | int) -> dict[str, Any]:
    """Return one registered family by stable id or convenience number.

    ``reference`` may be a family id (``"two_tranche_adjustable_stop"``), an
    integer (``1``), or a display-style string (``"#1"`` / ``"1"``). The registry JSON
    always stores stable family ids; numbers are a convenience shorthand.
    """
    if isinstance(reference, bool):
        raise KeyError(f"Unknown strategy family reference: {reference}")
    if isinstance(reference, int):
        wanted_number = reference
        wanted_id = None
    else:
        raw = str(reference).strip()
        clean = raw[1:].strip() if raw.startswith("#") else raw
        if clean.isdigit():
            wanted_number = int(clean)
            wanted_id = None
        else:
            wanted_number = None
            wanted_id = raw
    for family in data.get("families", []):
        if not isinstance(family, dict):
            continue
        if wanted_id is not None and family.get("id") == wanted_id:
            return family
        if wanted_number is not None and family.get("number") == wanted_number:
            return family
    raise KeyError(f"Unknown strategy family id or number: {reference}")


def _format_list(data: dict[str, Any]) -> str:
    rows = [("NO", "ID", "NAME", "FIT", "HORIZON")]
    for family in data.get("families", []):
        if not isinstance(family, dict):
            continue
        number = family.get("number")
        rows.append(
            (
                f"#{number}" if _is_positive_int(number) else "",
                str(family.get("id", "")),
                str(family.get("name", "")),
                str(family.get("fit", "")),
                str(family.get("typical_horizon", "")),
            )
        )
    widths = [max(len(row[i]) for row in rows) for i in range(5)]
    lines = [
        "  ".join(row[i].ljust(widths[i]) for i in range(5)).rstrip()
        for row in rows
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m governance.strategy_universe",
        description="Inspect and validate the focused strategy universe catalogue.",
    )
    parser.add_argument(
        "--universe",
        default=str(DEFAULT_STRATEGY_UNIVERSE_PATH),
        help=(
            "Path to strategy universe JSON "
            "(default: governance/strategies/strategy_universe.json)."
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("validate", help="Validate the strategy universe schema.")
    subparsers.add_parser("list", help="List registered strategy families.")
    show_parser = subparsers.add_parser("show", help="Show one family as JSON.")
    show_parser.add_argument(
        "family",
        help="Family id, number, or #number (for example two_tranche_adjustable_stop, 1, #1).",
    )

    args = parser.parse_args(argv)
    try:
        data = load_strategy_universe(args.universe)
    except StrategyUniverseError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    errors = validate_strategy_universe(data)
    if args.command == "validate":
        if errors:
            for error in errors:
                print(f"ERROR: {error}", file=sys.stderr)
            return 1
        print(
            f"OK: {len(data.get('families', []))} strategy families valid "
            f"(schema version {data.get('schema_version')})."
        )
        return 0

    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1

    if args.command == "list":
        print(_format_list(data))
        return 0

    try:
        family = get_family(data, args.family)
    except KeyError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(family, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
