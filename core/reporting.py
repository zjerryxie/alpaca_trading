"""Shared report artifacts for the paper_trading and backtest blocks.

Each executable block produces a human-readable Markdown report plus a JSON
sidecar under ``reports/<block>/`` unless a caller supplies another directory.
Reports are runtime artifacts and are gitignored.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REPORT_DIR = REPO_ROOT / "reports"


@dataclass(frozen=True)
class RunOutput:
    """Text plus structured data produced by one process run."""

    title: str
    body: str
    payload: dict[str, Any]


@dataclass(frozen=True)
class ReportArtifact:
    kind: str
    name: str
    generated_at: datetime
    markdown_path: Path
    json_path: Path


def _safe_name(value: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9_.-]+", "-", value.strip()).strip("-")
    return clean or "report"


def write_report(
    kind: str,
    name: str,
    output: RunOutput,
    *,
    report_dir: str | Path | None = None,
    generated_at: datetime | None = None,
) -> ReportArtifact:
    """Write a Markdown + JSON report and return the artifact paths."""
    now = generated_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    root = Path(report_dir) if report_dir is not None else DEFAULT_REPORT_DIR
    block_dir = root / _safe_name(kind)
    block_dir.mkdir(parents=True, exist_ok=True)

    stamp = now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    stem = f"{stamp}_{_safe_name(name)}"
    md_path = block_dir / f"{stem}.md"
    json_path = block_dir / f"{stem}.json"

    markdown = (
        f"# {output.title}\n\n"
        f"- Kind: `{kind}`\n"
        f"- Name: `{name}`\n"
        f"- Generated: `{now.astimezone(timezone.utc).isoformat()}`\n\n"
        f"{output.body.rstrip()}\n"
    )
    md_path.write_text(markdown, encoding="utf-8")
    payload = {
        "kind": kind,
        "name": name,
        "title": output.title,
        "generated_at": now.astimezone(timezone.utc).isoformat(),
        "payload": output.payload,
    }
    json_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    return ReportArtifact(kind, name, now, md_path, json_path)
