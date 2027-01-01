"""MySQL persistence for published snapshots.

The local machine cannot reach the PythonAnywhere MySQL port directly, so the
default connection path opens an SSH tunnel through ``ssh.pythonanywhere.com``
using the same account password as deployment. Tables are created idempotently
(``CREATE TABLE IF NOT EXISTS``) and mirror the Pydal model deployed in the
web2py app (``integrations/webapp/models/zz_alpaca_db.py``).
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from typing import Any, Iterator

from .config import IntegrationConfig

TABLE_DDL = (
    """
    CREATE TABLE IF NOT EXISTS `alpaca_report` (
      `id` int NOT NULL AUTO_INCREMENT,
      `report_key` varchar(128) NOT NULL,
      `kind` varchar(40) DEFAULT NULL,
      `name` varchar(160) DEFAULT NULL,
      `title` varchar(400) DEFAULT NULL,
      `generated_at` varchar(40) DEFAULT NULL,
      `body` longtext,
      `payload` longtext,
      `updated` datetime DEFAULT NULL,
      PRIMARY KEY (`id`),
      UNIQUE KEY `alpaca_report_report_key` (`report_key`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS `alpaca_order` (
      `id` int NOT NULL AUTO_INCREMENT,
      `client_order_id` varchar(120) NOT NULL,
      `symbol` varchar(16) DEFAULT NULL,
      `side` varchar(8) DEFAULT NULL,
      `qty` double DEFAULT NULL,
      `limit_price` double DEFAULT NULL,
      `time_in_force` varchar(16) DEFAULT NULL,
      `order_id` varchar(120) DEFAULT NULL,
      `status` varchar(32) DEFAULT NULL,
      `filled_qty` double DEFAULT NULL,
      `filled_avg_price` double DEFAULT NULL,
      `submitted_at` varchar(40) DEFAULT NULL,
      `journal_updated_at` varchar(40) DEFAULT NULL,
      `note` text,
      `payload` longtext,
      `updated` datetime DEFAULT NULL,
      PRIMARY KEY (`id`),
      UNIQUE KEY `alpaca_order_client_order_id` (`client_order_id`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS `alpaca_pipeline` (
      `id` int NOT NULL AUTO_INCREMENT,
      `pipeline_id` varchar(64) NOT NULL,
      `name` varchar(240) DEFAULT NULL,
      `summary` text,
      `lifecycle_status` varchar(24) DEFAULT NULL,
      `current_stage` varchar(24) DEFAULT NULL,
      `next_step` text,
      `stages_summary` varchar(240) DEFAULT NULL,
      `pipeline_updated_at` varchar(32) DEFAULT NULL,
      `payload` longtext,
      `updated` datetime DEFAULT NULL,
      PRIMARY KEY (`id`),
      UNIQUE KEY `alpaca_pipeline_pipeline_id` (`pipeline_id`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS `alpaca_snapshot` (
      `id` int NOT NULL AUTO_INCREMENT,
      `snapshot_key` varchar(64) NOT NULL,
      `generated_at` varchar(40) DEFAULT NULL,
      `payload` longtext,
      `updated` datetime DEFAULT NULL,
      PRIMARY KEY (`id`),
      UNIQUE KEY `alpaca_snapshot_snapshot_key` (`snapshot_key`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
)


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _json_dumps(value: Any) -> str:
    return json.dumps(value, default=str, sort_keys=True)


@contextmanager
def connection(
    cfg: IntegrationConfig, target: dict[str, Any]
) -> Iterator[Any]:
    """Yield a PyMySQL connection, optionally through an SSH tunnel."""
    try:
        import pymysql
    except ImportError as exc:  # pragma: no cover - dependency guard
        raise RuntimeError(
            "pymysql is required: pip install pymysql"
        ) from exc

    tunnel = None
    conn = None
    try:
        host = str(target["host"])
        port = int(target["port"])
        if cfg.mysql_use_ssh_tunnel:
            from sshtunnel import SSHTunnelForwarder

            tunnel = SSHTunnelForwarder(
                (cfg.ssh_host, cfg.ssh_port),
                ssh_username=cfg.ssh_user,
                ssh_password=cfg.ssh_password_value(),
                remote_bind_address=(host, port),
                local_bind_address=("127.0.0.1", 0),
            )
            tunnel.start()
            host = "127.0.0.1"
            port = tunnel.local_bind_port
        conn = pymysql.connect(
            host=host,
            port=port,
            user=str(target["user"]),
            password=str(target["password"]),
            database=str(target["database"]),
            charset="utf8mb4",
            connect_timeout=15,
            autocommit=False,
            cursorclass=pymysql.cursors.DictCursor,
        )
        yield conn
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:  # pragma: no cover - best effort
                pass
        if tunnel is not None:
            try:
                tunnel.stop()
            except Exception:  # pragma: no cover - best effort
                pass


def ensure_schema(conn: Any) -> None:
    with conn.cursor() as cur:
        for ddl in TABLE_DDL:
            cur.execute(ddl)
    conn.commit()


def _upsert(cursor: Any, table: str, key: str, row: dict[str, Any]) -> None:
    columns = list(row.keys())
    placeholders = ", ".join(["%s"] * len(columns))
    column_sql = ", ".join(f"`{c}`" for c in columns)
    updates = ", ".join(f"`{c}`=VALUES(`{c}`)" for c in columns if c != key)
    sql = (
        f"INSERT INTO `{table}` ({column_sql}) VALUES ({placeholders}) "
        f"ON DUPLICATE KEY UPDATE {updates}"
    )
    cursor.execute(sql, [row[c] for c in columns])


def save_snapshot(conn: Any, snapshot: dict[str, Any]) -> dict[str, int]:
    """Upsert a snapshot and its normalised rows into MySQL."""
    ensure_schema(conn)
    now = _utc_now_naive()
    counts = {"reports": 0, "orders": 0, "pipelines": 0, "snapshots": 0}
    with conn.cursor() as cur:
        for report in snapshot.get("reports") or []:
            _upsert(
                cur,
                "alpaca_report",
                "report_key",
                {
                    "report_key": str(report.get("report_key") or ""),
                    "kind": str(report.get("kind") or "")[:40],
                    "name": str(report.get("name") or "")[:160],
                    "title": str(report.get("title") or "")[:400],
                    "generated_at": str(report.get("generated_at") or "")[:40],
                    "body": str(report.get("body") or ""),
                    "payload": _json_dumps(report.get("payload") or {}),
                    "updated": now,
                },
            )
            counts["reports"] += 1

        for order in snapshot.get("orders") or []:
            _upsert(
                cur,
                "alpaca_order",
                "client_order_id",
                {
                    "client_order_id": str(order.get("client_order_id") or ""),
                    "symbol": str(order.get("symbol") or "")[:16],
                    "side": str(order.get("side") or "")[:8],
                    "qty": order.get("qty"),
                    "limit_price": order.get("limit_price"),
                    "time_in_force": str(order.get("time_in_force") or "")[:16],
                    "order_id": order.get("order_id"),
                    "status": str(order.get("status") or "")[:32],
                    "filled_qty": order.get("filled_qty"),
                    "filled_avg_price": order.get("filled_avg_price"),
                    "submitted_at": str(order.get("submitted_at") or "")[:40],
                    "journal_updated_at": str(order.get("updated_at") or "")[:40],
                    "note": str(order.get("note") or ""),
                    "payload": _json_dumps(order.get("payload") or {}),
                    "updated": now,
                },
            )
            counts["orders"] += 1

        for pipeline in snapshot.get("pipelines") or []:
            _upsert(
                cur,
                "alpaca_pipeline",
                "pipeline_id",
                {
                    "pipeline_id": str(pipeline.get("pipeline_id") or "")[:64],
                    "name": str(pipeline.get("name") or "")[:240],
                    "summary": str(pipeline.get("summary") or ""),
                    "lifecycle_status": str(pipeline.get("lifecycle_status") or "")[:24],
                    "current_stage": str(pipeline.get("current_stage") or "")[:24],
                    "next_step": str(pipeline.get("next_step") or ""),
                    "stages_summary": str(pipeline.get("stages_summary") or "")[:240],
                    "pipeline_updated_at": str(pipeline.get("updated_at") or "")[:32],
                    "payload": _json_dumps(pipeline.get("payload") or {}),
                    "updated": now,
                },
            )
            counts["pipelines"] += 1

        _upsert(
            cur,
            "alpaca_snapshot",
            "snapshot_key",
            {
                "snapshot_key": "latest",
                "generated_at": str(snapshot.get("generated_at") or "")[:40],
                "payload": _json_dumps(snapshot),
                "updated": now,
            },
        )
        counts["snapshots"] = 1
    conn.commit()
    return counts


def query_summary(conn: Any) -> dict[str, int]:
    """Return row counts for the integration tables (missing tables -> 0)."""
    result: dict[str, int] = {}
    with conn.cursor() as cur:
        for table in ("alpaca_report", "alpaca_order", "alpaca_pipeline", "alpaca_snapshot"):
            try:
                cur.execute(f"SELECT COUNT(*) AS n FROM `{table}`")
                row = cur.fetchone()
                result[table] = int(row["n"])
            except Exception:  # noqa: BLE001 - status command should keep going
                result[table] = 0
    return result


def load_latest_snapshot(conn: Any) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        try:
            cur.execute(
                "SELECT payload FROM `alpaca_snapshot` WHERE `snapshot_key`='latest'"
            )
            row = cur.fetchone()
        except Exception:  # noqa: BLE001
            return None
    if not row:
        return None
    try:
        return json.loads(row["payload"])
    except (TypeError, ValueError):
        return None
