from __future__ import annotations

from datetime import datetime, timezone
import json
import py_compile
from pathlib import Path
import re

from integrations.config import (
    IntegrationConfig,
    IntegrationError,
    parse_console_auth,
    parse_mysql_uri,
    resolve_mysql_target,
)
from integrations.mysql_store import TABLE_DDL
from integrations.publish import diff_local_files
from integrations.remote import local_webapp_dir
from integrations.snapshot import build_snapshot, summarize_snapshot


def test_parse_mysql_uri_and_console_auth():
    parsed = parse_mysql_uri("mysql://zxie24:secret$@host.example:3307/zxie24$redwood")
    assert parsed == {
        "user": "zxie24",
        "password": "secret$",
        "host": "host.example",
        "port": 3307,
        "database": "zxie24$redwood",
    }
    assert parse_console_auth("user: owner\npass: hunter2\n") == ("owner", "hunter2")
    try:
        parse_console_auth("no colon here\n")
    except IntegrationError:
        pass
    else:
        raise AssertionError("malformed console auth must fail")


def test_resolve_mysql_target_uses_env_and_skips_remote(monkeypatch):
    monkeypatch.delenv("MYSQL_URI", raising=False)
    cfg = IntegrationConfig(
        mysql_host="db.example",
        mysql_user="u",
        mysql_password="p",
        mysql_database="d",
        mysql_port=3306,
    )

    class BoomRemote:
        def read_text(self, _path):
            raise AssertionError("remote must not be called when env has credentials")

    target = resolve_mysql_target(cfg, BoomRemote())
    assert target["host"] == "db.example"
    assert target["database"] == "d"


def _make_fake_repo(root: Path) -> None:
    (root / "core" / "universes").mkdir(parents=True)
    (root / "core" / "universes" / "ETF_universe.json").write_text(
        json.dumps(
            {
                "name": "ETF Test",
                "description": "test universe",
                "count": 2,
                "symbols": ["AAA", "BBB"],
            }
        ),
        encoding="utf-8",
    )
    reports = root / "reports" / "paper_trading"
    reports.mkdir(parents=True)
    (reports / "20261228T000000Z_demo.json").write_text(
        json.dumps(
            {
                "kind": "paper_trading",
                "name": "demo",
                "title": "Paper Demo",
                "generated_at": "2026-12-28T00:00:00+00:00",
                "payload": {"mode": "strategy_1", "action": "hold"},
            }
        ),
        encoding="utf-8",
    )
    (reports / "20261228T000000Z_demo.md").write_text("# Demo\n", encoding="utf-8")

    logs = root / "logs"
    logs.mkdir(parents=True)
    (logs / "orders.jsonl").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "client_order_id": "cid-1",
                        "symbol": "AAA",
                        "side": "buy",
                        "qty": 2,
                        "limit_price": 10.5,
                        "time_in_force": "day",
                        "status": "pending_submit",
                        "updated_at": "2026-12-28T00:00:00+00:00",
                    }
                ),
                json.dumps(
                    {
                        "client_order_id": "cid-1",
                        "symbol": "AAA",
                        "side": "buy",
                        "qty": 2,
                        "limit_price": 10.5,
                        "time_in_force": "day",
                        "status": "filled",
                        "filled_qty": 2,
                        "filled_avg_price": 10.4,
                        "updated_at": "2026-12-28T00:01:00+00:00",
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    registry_dir = root / "governance" / "pipelines"
    registry_dir.mkdir(parents=True)
    (registry_dir / "registry.json").write_text(
        json.dumps(
            {
                "updated_at": "2026-12-28",
                "pipelines": [
                    {
                        "id": "demo_pipeline",
                        "name": "Demo pipeline",
                        "summary": "test",
                        "lifecycle_status": "active",
                        "current_stage": "research",
                        "next_step": "document",
                        "updated_at": "2026-12-28",
                        "stages": {
                            "research": {
                                "status": "active",
                                "gate": {"status": "not_evaluated"},
                                "issues": [{"status": "open"}],
                            }
                        },
                    }
                ],
            }
        ),
        encoding="utf-8",
    )


def test_build_snapshot_collects_reports_orders_and_pipelines(tmp_path):
    _make_fake_repo(tmp_path)
    snapshot = build_snapshot(
        tmp_path, generated_at=datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    )
    assert snapshot["schema_version"] == 1
    assert snapshot["generated_at"].startswith("2026-12-28T12:00:00")
    assert summarize_snapshot(snapshot) == {
        "reports": 1,
        "orders": 1,
        "pipelines": 1,
        "universe_symbols": 2,
    }
    report = snapshot["reports"][0]
    assert report["report_key"] == "paper_trading/20261228T000000Z_demo"
    assert report["payload"]["action"] == "hold"
    assert report["body"] == "# Demo\n"

    order = snapshot["orders"][0]
    assert order["client_order_id"] == "cid-1"
    assert order["status"] == "filled"
    assert order["filled_qty"] == 2.0
    assert order["filled_avg_price"] == 10.4

    pipeline = snapshot["pipelines"][0]
    assert pipeline["pipeline_id"] == "demo_pipeline"
    assert "research:not_evaluated" in pipeline["stages_summary"]
    assert pipeline["payload"]["id"] == "demo_pipeline"
    assert snapshot["environment"]["paper_default"] is True


def test_snapshot_rows_match_mysql_table_columns(tmp_path):
    _make_fake_repo(tmp_path)
    snapshot = build_snapshot(tmp_path)
    ddl_columns = {}
    for ddl in TABLE_DDL:
        table = re.search(r"CREATE TABLE IF NOT EXISTS `([^`]+)`", ddl).group(1)
        ddl_columns[table] = set(re.findall(r"^\s*`([^`]+)`", ddl, re.MULTILINE))
    report_keys = set(snapshot["reports"][0]) | {"updated"}
    assert report_keys <= ddl_columns["alpaca_report"]
    order_keys = (set(snapshot["orders"][0]) - {"updated_at"}) | {
        "journal_updated_at",
        "updated",
    }
    assert order_keys <= ddl_columns["alpaca_order"]
    pipeline_keys = (set(snapshot["pipelines"][0]) - {"updated_at"}) | {
        "pipeline_updated_at",
        "updated",
    }
    assert pipeline_keys <= ddl_columns["alpaca_pipeline"]


def test_webapp_files_compile_and_are_listed():
    files = diff_local_files()
    assert "controllers/alpaca.py" in files
    assert "models/zz_alpaca_db.py" in files
    assert "views/alpaca/index.html" in files
    view = (local_webapp_dir() / "views/alpaca/index.html").read_text(encoding="utf-8")
    # web2py ends a tag at the first "}}", so a dict literal cannot touch it.
    assert "{}}}" not in view
    model = (local_webapp_dir() / "models/zz_alpaca_db.py").read_text(encoding="utf-8")
    assert "migrate=False" in model
    for rel in files:
        if rel.endswith(".py"):
            py_compile.compile(str(local_webapp_dir() / rel), doraise=True)
