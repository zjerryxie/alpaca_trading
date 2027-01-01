"""Collect local workspace artifacts into one publishable snapshot.

Reads only safe, non-secret artifacts:

* reports under ``reports/paper_trading/`` and ``reports/backtest/``
* order journals under ``logs/**/*.jsonl``
* the central governance pipeline registry
* the shared ETF universe definition
* frozen non-secret configuration defaults

The result is a plain JSON-serialisable dict that can be stored in MySQL and
rendered by the read-only web page.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
REPORT_KINDS = ("paper_trading", "backtest")
SCHEMA_VERSION = 1


def _utc_iso(now: datetime | None = None) -> str:
    value = now or datetime.now(timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _load_universe(repo_root: Path) -> dict[str, Any]:
    path = repo_root / "core" / "universes" / "ETF_universe.json"
    doc = _load_json(path)
    if not isinstance(doc, dict):
        return {"name": "ETF_universe", "description": "", "count": 0, "symbols": []}
    symbols = doc.get("symbols") or []
    if not isinstance(symbols, list):
        symbols = []
    return {
        "name": str(doc.get("name") or "ETF_universe"),
        "description": str(doc.get("description") or ""),
        "count": len(symbols),
        "symbols": [str(s) for s in symbols],
        "constituents": doc.get("constituents") or [],
    }


def _collect_reports(
    repo_root: Path, *, max_reports: int = 100, max_body_chars: int = 200_000
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    reports_dir = repo_root / "reports"
    for kind in REPORT_KINDS:
        block_dir = reports_dir / kind
        if not block_dir.is_dir():
            continue
        candidates = sorted(
            block_dir.glob("*.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for json_path in candidates:
            doc = _load_json(json_path)
            if not isinstance(doc, dict):
                continue
            body_path = json_path.with_suffix(".md")
            try:
                body = body_path.read_text(encoding="utf-8")[:max_body_chars]
            except OSError:
                body = ""
            report_key = f"{kind}/{json_path.stem}"
            rows.append(
                {
                    "report_key": report_key,
                    "kind": str(doc.get("kind") or kind),
                    "name": str(doc.get("name") or json_path.stem),
                    "title": str(doc.get("title") or json_path.stem),
                    "generated_at": str(doc.get("generated_at") or ""),
                    "body": body,
                    "payload": doc.get("payload") if isinstance(doc.get("payload"), dict) else {},
                }
            )
            if len(rows) >= max_reports:
                return rows
    return rows


def _collect_pipelines(repo_root: Path) -> list[dict[str, Any]]:
    registry = _load_json(repo_root / "governance" / "pipelines" / "registry.json")
    if not isinstance(registry, dict):
        return []
    rows: list[dict[str, Any]] = []
    for pipeline in registry.get("pipelines") or []:
        if not isinstance(pipeline, dict):
            continue
        stages = pipeline.get("stages") or {}
        summary_parts: list[str] = []
        for stage_name in ("research", "backtest", "paper", "live"):
            stage = stages.get(stage_name) or {}
            gate = (stage.get("gate") or {}).get("status") if isinstance(stage, dict) else None
            status = gate or (stage.get("status") if isinstance(stage, dict) else None) or "not_started"
            summary_parts.append(f"{stage_name}:{status}")
        rows.append(
            {
                "pipeline_id": str(pipeline.get("id") or ""),
                "name": str(pipeline.get("name") or pipeline.get("id") or ""),
                "summary": str(pipeline.get("summary") or ""),
                "lifecycle_status": str(pipeline.get("lifecycle_status") or ""),
                "current_stage": str(pipeline.get("current_stage") or ""),
                "next_step": str(pipeline.get("next_step") or ""),
                "updated_at": str(pipeline.get("updated_at") or ""),
                "stages_summary": " · ".join(summary_parts),
                "payload": pipeline,
            }
        )
    return rows


def _as_float(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _collect_orders(repo_root: Path, *, max_orders: int = 500) -> list[dict[str, Any]]:
    logs_dir = repo_root / "logs"
    if not logs_dir.is_dir():
        return []
    latest: dict[str, dict[str, Any]] = {}
    for path in sorted(logs_dir.rglob("*.jsonl")):
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict) or not row.get("client_order_id"):
                continue
            client_id = str(row["client_order_id"])
            latest[client_id] = row
    rows: list[dict[str, Any]] = []
    for row in latest.values():
        rows.append(
            {
                "client_order_id": str(row.get("client_order_id") or ""),
                "symbol": str(row.get("symbol") or ""),
                "side": str(row.get("side") or ""),
                "qty": _as_float(row.get("qty")),
                "limit_price": _as_float(row.get("limit_price")),
                "time_in_force": str(row.get("time_in_force") or ""),
                "order_id": row.get("order_id"),
                "status": str(row.get("status") or ""),
                "filled_qty": _as_float(row.get("filled_qty")) or 0.0,
                "filled_avg_price": _as_float(row.get("filled_avg_price")),
                "submitted_at": str(row.get("submitted_at") or ""),
                "updated_at": str(row.get("updated_at") or ""),
                "note": str(row.get("note") or ""),
                "payload": row,
            }
        )
    rows.sort(key=lambda r: r.get("updated_at") or r.get("submitted_at") or "", reverse=True)
    return rows[:max_orders]


def _environment(repo_root: Path) -> dict[str, Any]:
    from core.strategy_1_config import Strategy1Config

    strategy1 = Strategy1Config()
    return {
        "paper_default": os.getenv("ALPACA_PAPER", "true").strip().lower() == "true",
        "universe": "ETF_universe",
        "max_order_dollar_value": _as_float(os.getenv("MAX_ORDER_DOLLAR_VALUE", "5000")),
        "max_position_dollar_value": _as_float(
            os.getenv("MAX_POSITION_DOLLAR_VALUE", "15000")
        ),
        "limit_offset_bps": _as_float(os.getenv("LIMIT_OFFSET_BPS", "5")),
        "benchmark_symbol": os.getenv("BENCHMARK_SYMBOL", "SPY"),
        "cash_buffer_weight": _as_float(os.getenv("CASH_BUFFER_WEIGHT", "0.05")),
        "oos_split_ratio": _as_float(os.getenv("OOS_SPLIT_RATIO", "0.3")),
        "strategy_1": {
            "symbol": strategy1.symbol,
            "benchmark_symbol": strategy1.benchmark_symbol,
            "fast_window": strategy1.fast_window,
            "slow_window": strategy1.slow_window,
            "slippage_bps": strategy1.slippage_bps,
            "max_order_dollar_value": strategy1.max_order_dollar_value,
        },
        "generated_from": str(repo_root),
    }


def build_snapshot(
    repo_root: str | Path | None = None, *, generated_at: datetime | None = None
) -> dict[str, Any]:
    """Build the full publishable snapshot from the local repository."""
    root = Path(repo_root).resolve() if repo_root is not None else REPO_ROOT
    reports = _collect_reports(root)
    orders = _collect_orders(root)
    pipelines = _collect_pipelines(root)
    universe = _load_universe(root)
    environment = _environment(root)
    registry = _load_json(root / "governance" / "pipelines" / "registry.json")
    paper_reports = sum(1 for r in reports if r["kind"] == "paper_trading")
    backtest_reports = sum(1 for r in reports if r["kind"] == "backtest")
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": _utc_iso(generated_at),
        "project": "alpaca_trading",
        "source": "local-workspace",
        "environment": environment,
        "summary": {
            "reports": len(reports),
            "paper_reports": paper_reports,
            "backtest_reports": backtest_reports,
            "orders": len(orders),
            "pipelines": len(pipelines),
            "universe_symbols": universe["count"],
            "registry_updated_at": (
                str(registry.get("updated_at"))
                if isinstance(registry, dict) and registry.get("updated_at")
                else ""
            ),
        },
        "universe": universe,
        "pipelines": pipelines,
        "reports": reports,
        "orders": orders,
    }


def summarize_snapshot(snapshot: dict[str, Any]) -> dict[str, int]:
    """Return compact counts for CLI output/tests."""
    return {
        "reports": len(snapshot.get("reports") or []),
        "orders": len(snapshot.get("orders") or []),
        "pipelines": len(snapshot.get("pipelines") or []),
        "universe_symbols": int(
            (snapshot.get("universe") or {}).get("count") or 0
        ),
    }
