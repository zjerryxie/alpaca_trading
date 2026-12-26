"""Central pipeline registry loader, validator and CLI.

The registry is the canonical machine-readable record of every strategy
pipeline moving through ``research -> backtest -> paper -> live``. Policy lives
in ``governance/pipelines.md``; gate criteria live in
``governance/validation-gates.md``.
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
DEFAULT_REGISTRY_PATH = REPO_ROOT / "governance" / "pipelines" / "registry.json"

STAGES = ("research", "backtest", "paper", "live")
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
    "scope",
    "source_paths",
    "stages",
)
_STAGE_REQUIRED = ("status", "updated_at", "gate", "performance", "issues", "notes")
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


class RegistryError(ValueError):
    """Raised when the pipeline registry cannot be loaded or validated."""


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


def _validate_pipeline(
    pipeline: Any,
    index: int,
    errors: list[str],
    repo_root: Path,
    check_paths: bool,
    seen_pipeline_ids: set[str],
) -> None:
    where = f"pipelines[{index}]"
    if not isinstance(pipeline, dict):
        errors.append(f"{where}: pipeline must be an object.")
        return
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
        if current_stage != "live":
            errors.append(f"{where}: completed pipeline must be at live stage.")
        if current_status != "completed" or current_gate_status != "passed":
            errors.append(
                f"{where}: completed pipeline requires live stage completed with a passed gate."
            )
    elif lifecycle == "retired" and current_gate_status == "passed" and current_status == "completed":
        errors.append(f"{where}: retired pipeline cannot also be completed.")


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
    if registry.get("schema_version") != 1:
        errors.append("schema_version must be 1.")
    if not _is_date(registry.get("updated_at")):
        errors.append("updated_at must be YYYY-MM-DD.")
    if registry.get("stages") != list(STAGES):
        errors.append(f"stages must be exactly {list(STAGES)}.")
    pipelines = registry.get("pipelines")
    if not isinstance(pipelines, list):
        errors.append("pipelines must be a list.")
        return errors
    seen_ids: set[str] = set()
    for idx, pipeline in enumerate(pipelines):
        _validate_pipeline(
            pipeline, idx, errors, root, check_paths, seen_ids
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
        ("ID", "STAGE", "LIFECYCLE", "STAGE_STATUS", "NEXT_STEP"),
    ]
    for pipeline in registry.get("pipelines", []):
        stage_name = pipeline.get("current_stage")
        stage = pipeline.get("stages", {}).get(stage_name, {})
        rows.append(
            (
                pipeline.get("id", ""),
                stage_name or "",
                pipeline.get("lifecycle_status", ""),
                stage.get("status", ""),
                pipeline.get("next_step", ""),
            )
        )
    widths = [
        max(len(str(row[i])) for row in rows[:-1] or rows)
        for i in range(4)
    ]
    lines = []
    for row in rows:
        line = "  ".join(str(row[i]).ljust(widths[i]) for i in range(4))
        lines.append(f"{line}  {row[4]}".rstrip())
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
    print(json.dumps(pipeline, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
