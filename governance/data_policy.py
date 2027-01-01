"""Loader, validator and CLI for the repository-wide data policy.

The machine-readable policy lives at ``governance/data/policy.json`` and defines
the required lifecycle: collection -> cleaning -> normalization -> split ->
backup -> storage, plus the calibration / validation / out-of-sample split
contract and the data-usage assignments binding each partition to allowed
stages, reuse rules and gate evidence roles. It is policy metadata, not an
ingestion or trading engine; it does not fetch data, write MySQL or place orders.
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
DEFAULT_DATA_POLICY_PATH = REPO_ROOT / "governance" / "data" / "policy.json"

STAGE_ORDER = (
    "collection",
    "cleaning",
    "normalization",
    "split",
    "backup",
    "storage",
)
SPLIT_IDS = ("calibration", "validation", "out_of_sample")
OPERATIONAL_PARTITION_IDS = ("forward_paper", "live_production")
ASSIGNMENT_PARTITION_IDS = SPLIT_IDS + OPERATIONAL_PARTITION_IDS

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class DataPolicyError(ValueError):
    """Raised when the data policy cannot be loaded or validated."""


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


def _is_nonempty_string_list(value: Any) -> bool:
    return (
        isinstance(value, list)
        and bool(value)
        and all(_is_nonempty_str(item) for item in value)
    )


def load_data_policy(path: str | Path | None = None) -> dict[str, Any]:
    """Load the data policy JSON from *path* (default: canonical policy)."""
    policy_path = Path(path) if path is not None else DEFAULT_DATA_POLICY_PATH
    try:
        raw = policy_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise DataPolicyError(f"Cannot read data policy {policy_path}: {exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise DataPolicyError(
            f"Data policy {policy_path} is not valid JSON: {exc}"
        ) from exc
    if not isinstance(data, dict):
        raise DataPolicyError(f"Data policy {policy_path} must be a JSON object.")
    return data


def validate_data_policy(data: Any) -> list[str]:
    """Return validation errors; an empty list means the policy is valid."""
    if not isinstance(data, dict):
        return ["Data policy root must be a JSON object."]

    errors: list[str] = []
    if data.get("schema_version") != 2:
        errors.append("schema_version must be 2.")
    if not _is_nonempty_str(data.get("name")):
        errors.append("name must be a non-empty string.")
    if data.get("status") != "canonical":
        errors.append("status must be 'canonical'.")
    if not _is_date(data.get("updated_at")):
        errors.append("updated_at must be YYYY-MM-DD.")
    if not _is_nonempty_str(data.get("description")):
        errors.append("description must be a non-empty string.")

    scope = data.get("scope")
    if not isinstance(scope, dict):
        errors.append("scope must be an object.")
    else:
        for field in ("applies_to", "principles"):
            if not _is_nonempty_string_list(scope.get(field)):
                errors.append(f"scope.{field} must be a non-empty list of strings.")

    stage_order = data.get("stage_order")
    if stage_order != list(STAGE_ORDER):
        errors.append(f"stage_order must be exactly {list(STAGE_ORDER)}.")

    stages = data.get("stages")
    if not isinstance(stages, list) or not stages:
        errors.append("stages must be a non-empty list.")
        stages = []
    seen_stages: set[str] = set()
    stage_ids: list[str] = []
    for index, stage in enumerate(stages):
        where = f"stages[{index}]"
        if not isinstance(stage, dict):
            errors.append(f"{where}: stage must be an object.")
            continue
        for field in ("id", "number", "name", "purpose", "required_controls", "outputs"):
            if field not in stage:
                errors.append(f"{where}: missing required field '{field}'.")
        stage_id = stage.get("id")
        if not _is_nonempty_str(stage_id):
            errors.append(f"{where}: id must be a non-empty string.")
        else:
            where = f"stages[{stage_id}]"
            stage_ids.append(stage_id)
            if stage_id in seen_stages:
                errors.append(f"{where}: duplicate stage id.")
            seen_stages.add(stage_id)
        number = stage.get("number")
        if not isinstance(number, int) or isinstance(number, bool) or number != index + 1:
            errors.append(f"{where}: number must be {index + 1}.")
        for field in ("name", "purpose"):
            if not _is_nonempty_str(stage.get(field)):
                errors.append(f"{where}: {field} must be a non-empty string.")
        for field in ("required_controls", "outputs"):
            if not _is_nonempty_string_list(stage.get(field)):
                errors.append(
                    f"{where}: {field} must be a non-empty list of strings."
                )
    if stages and stage_ids != list(STAGE_ORDER):
        errors.append(f"stages must appear in order {list(STAGE_ORDER)}.")

    splits = data.get("splits")
    if not isinstance(splits, list) or not splits:
        errors.append("splits must be a non-empty list.")
        splits = []
    seen_splits: set[str] = set()
    split_ids: list[str] = []
    for index, split in enumerate(splits):
        where = f"splits[{index}]"
        if not isinstance(split, dict):
            errors.append(f"{where}: split must be an object.")
            continue
        for field in (
            "id",
            "name",
            "aliases",
            "purpose",
            "allowed_use",
            "prohibited_use",
        ):
            if field not in split:
                errors.append(f"{where}: missing required field '{field}'.")
        split_id = split.get("id")
        if not _is_nonempty_str(split_id):
            errors.append(f"{where}: id must be a non-empty string.")
        else:
            where = f"splits[{split_id}]"
            split_ids.append(split_id)
            if split_id in seen_splits:
                errors.append(f"{where}: duplicate split id.")
            seen_splits.add(split_id)
        for field in ("name", "purpose"):
            if not _is_nonempty_str(split.get(field)):
                errors.append(f"{where}: {field} must be a non-empty string.")
        if not isinstance(split.get("aliases"), list) or not all(
            _is_nonempty_str(item) for item in split.get("aliases", [])
        ):
            errors.append(f"{where}: aliases must be a list of strings.")
        for field in ("allowed_use", "prohibited_use"):
            if not _is_nonempty_string_list(split.get(field)):
                errors.append(
                    f"{where}: {field} must be a non-empty list of strings."
                )
    if splits and split_ids != list(SPLIT_IDS):
        errors.append(f"splits must appear in order {list(SPLIT_IDS)}.")

    if not _is_nonempty_string_list(data.get("split_rules")):
        errors.append("split_rules must be a non-empty list of strings.")
    if not _is_nonempty_string_list(data.get("assignment_rules")):
        errors.append("assignment_rules must be a non-empty list of strings.")

    assignments = data.get("assignments")
    if not isinstance(assignments, list) or not assignments:
        errors.append("assignments must be a non-empty list.")
        assignments = []
    seen_assignment_ids: set[str] = set()
    assigned_partitions: set[str] = set()
    for index, assignment in enumerate(assignments):
        where = f"assignments[{index}]"
        if not isinstance(assignment, dict):
            errors.append(f"{where}: assignment must be an object.")
            continue
        required = (
            "id",
            "partition",
            "name",
            "assigned_stages",
            "role",
            "reuse",
            "requires_frozen_design",
            "preconditions",
            "supports_gate",
            "may_feed_gate2_evidence",
            "post_use_action",
        )
        for field in required:
            if field not in assignment:
                errors.append(f"{where}: missing required field '{field}'.")
        assignment_id = assignment.get("id")
        if _is_nonempty_str(assignment_id):
            where = f"assignments[{assignment_id}]"
            if assignment_id in seen_assignment_ids:
                errors.append(f"{where}: duplicate assignment id.")
            seen_assignment_ids.add(assignment_id)
        else:
            errors.append(f"{where}: id must be a non-empty string.")
        partition = assignment.get("partition")
        if not _is_nonempty_str(partition):
            errors.append(f"{where}: partition must be a non-empty string.")
        else:
            if partition not in ASSIGNMENT_PARTITION_IDS:
                errors.append(f"{where}: unknown assignment partition '{partition}'.")
            assigned_partitions.add(partition)
        for field in ("name", "role", "reuse", "supports_gate", "post_use_action"):
            if not _is_nonempty_str(assignment.get(field)):
                errors.append(f"{where}: {field} must be a non-empty string.")
        if not _is_nonempty_string_list(assignment.get("assigned_stages")):
            errors.append(f"{where}: assigned_stages must be a non-empty list of strings.")
        if not _is_nonempty_string_list(assignment.get("preconditions")):
            errors.append(f"{where}: preconditions must be a non-empty list of strings.")
        for field in ("requires_frozen_design", "may_feed_gate2_evidence"):
            if not isinstance(assignment.get(field), bool):
                errors.append(f"{where}: {field} must be true or false.")
        if assignment.get("may_feed_gate2_evidence") is True:
            if partition != "out_of_sample":
                errors.append(
                    f"{where}: only out_of_sample may feed Gate 2 evidence."
                )
            if assignment.get("requires_frozen_design") is not True:
                errors.append(
                    f"{where}: Gate 2 out_of_sample assignment must require frozen design."
                )
            reuse = assignment.get("reuse")
            if not _is_nonempty_str(reuse) or "single_use" not in reuse:
                errors.append(
                    f"{where}: Gate 2 out_of_sample assignment must be single-use."
                )
    for partition in ASSIGNMENT_PARTITION_IDS:
        if partition not in assigned_partitions:
            errors.append(
                f"assignments: missing data-usage assignment for partition '{partition}'."
            )
    if not any(
        isinstance(assignment, dict)
        and assignment.get("partition") == "out_of_sample"
        and assignment.get("may_feed_gate2_evidence") is True
        for assignment in assignments
    ):
        errors.append(
            "assignments: out_of_sample must have a Gate 2 evidence assignment."
        )

    if not _is_nonempty_string_list(data.get("backup_rules")):
        errors.append("backup_rules must be a non-empty list of strings.")
    if not _is_nonempty_string_list(data.get("security_rules")):
        errors.append("security_rules must be a non-empty list of strings.")

    sources = data.get("approved_sources")
    if not isinstance(sources, list) or not sources:
        errors.append("approved_sources must be a non-empty list.")
        sources = []
    seen_sources: set[str] = set()
    for index, source in enumerate(sources):
        where = f"approved_sources[{index}]"
        if not isinstance(source, dict):
            errors.append(f"{where}: source must be an object.")
            continue
        for field in (
            "id",
            "provider",
            "feed",
            "adjustment",
            "timeframes",
            "status",
            "notes",
        ):
            if field not in source:
                errors.append(f"{where}: missing required field '{field}'.")
        for field in ("id", "provider", "feed", "adjustment", "status", "notes"):
            if not _is_nonempty_str(source.get(field)):
                errors.append(f"{where}: {field} must be a non-empty string.")
        if not _is_nonempty_string_list(source.get("timeframes")):
            errors.append(f"{where}: timeframes must be a non-empty list of strings.")
        source_id = source.get("id")
        if _is_nonempty_str(source_id):
            if source_id in seen_sources:
                errors.append(f"{where}: duplicate source id '{source_id}'.")
            seen_sources.add(source_id)

    targets = data.get("storage_targets")
    if not isinstance(targets, list) or not targets:
        errors.append("storage_targets must be a non-empty list.")
        targets = []
    seen_targets: set[str] = set()
    for index, target in enumerate(targets):
        where = f"storage_targets[{index}]"
        if not isinstance(target, dict):
            errors.append(f"{where}: storage target must be an object.")
            continue
        for field in ("id", "name", "role", "status", "notes"):
            if not _is_nonempty_str(target.get(field)):
                errors.append(f"{where}: {field} must be a non-empty string.")
        target_id = target.get("id")
        if _is_nonempty_str(target_id):
            if target_id in seen_targets:
                errors.append(f"{where}: duplicate storage target id '{target_id}'.")
            seen_targets.add(target_id)
    return errors


def get_item(data: dict[str, Any], item_id: str) -> dict[str, Any]:
    """Return a stage, split or assignment record by id (or assignment partition)."""
    for key in ("stages", "splits", "assignments"):
        for item in data.get(key, []):
            if isinstance(item, dict) and item.get("id") == item_id:
                return item
    for assignment in data.get("assignments", []):
        if isinstance(assignment, dict) and assignment.get("partition") == item_id:
            return assignment
    raise KeyError(f"Unknown data policy stage, split or assignment id: {item_id}")


def _format_list(data: dict[str, Any]) -> str:
    lines = ["Stages:"]
    for stage in data.get("stages", []):
        if isinstance(stage, dict):
            lines.append(
                f"  {stage.get('number', '?')}. {stage.get('id', '')} — {stage.get('name', '')}"
            )
    lines.append("Splits:")
    for split in data.get("splits", []):
        if isinstance(split, dict):
            lines.append(f"  - {split.get('id', '')}: {split.get('name', '')}")
    lines.append("Assignments:")
    for assignment in data.get("assignments", []):
        if isinstance(assignment, dict):
            lines.append(
                f"  - {assignment.get('id', '')} [{assignment.get('partition', '')}]"
                f" -> {assignment.get('supports_gate', '')}"
            )
    return "\n".join(lines)


def _format_assignments(data: dict[str, Any]) -> str:
    rows = [("ID", "PARTITION", "STAGES", "GATE2", "REUSE", "SUPPORTS_GATE")]
    for assignment in data.get("assignments", []):
        if not isinstance(assignment, dict):
            continue
        stages = assignment.get("assigned_stages", [])
        stages_text = ",".join(str(item) for item in stages) if isinstance(stages, list) else str(stages)
        gate2 = "yes" if assignment.get("may_feed_gate2_evidence") is True else "no"
        rows.append(
            (
                str(assignment.get("id", "")),
                str(assignment.get("partition", "")),
                stages_text,
                gate2,
                str(assignment.get("reuse", "")),
                str(assignment.get("supports_gate", "")),
            )
        )
    if len(rows) == 1:
        return "No assignments."
    widths = [max(len(row[i]) for row in rows) for i in range(6)]
    return "\n".join(
        "  ".join(row[i].ljust(widths[i]) for i in range(6)).rstrip()
        for row in rows
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m governance.data_policy",
        description="Inspect and validate the repository-wide data policy.",
    )
    parser.add_argument(
        "--policy",
        default=str(DEFAULT_DATA_POLICY_PATH),
        help="Path to data policy JSON (default: governance/data/policy.json).",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("validate", help="Validate the data policy schema and order.")
    subparsers.add_parser("list", help="List policy stages, split partitions and assignments.")
    subparsers.add_parser(
        "assignments",
        help="Show the data-usage assignment matrix (partition -> stages/gates).",
    )
    show_parser = subparsers.add_parser(
        "show", help="Show one stage, split or assignment as JSON."
    )
    show_parser.add_argument(
        "item_id",
        help="Stage, split or assignment id (e.g. collection, out_of_sample, out_of_sample_final).",
    )

    args = parser.parse_args(argv)
    try:
        data = load_data_policy(args.policy)
    except DataPolicyError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    errors = validate_data_policy(data)
    if args.command == "validate":
        if errors:
            for error in errors:
                print(f"ERROR: {error}", file=sys.stderr)
            return 1
        print(
            f"OK: {len(data.get('stages', []))} data stages, "
            f"{len(data.get('splits', []))} splits and "
            f"{len(data.get('assignments', []))} assignments valid "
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

    if args.command == "assignments":
        print(_format_assignments(data))
        return 0

    try:
        item = get_item(data, args.item_id)
    except KeyError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(item, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
