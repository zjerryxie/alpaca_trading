"""Append-only order journal for idempotency and reconciliation.

Every order the broker submits is written as one JSON object per line. The
``client_order_id`` is the primary idempotency key: a retry that reuses the
same id can be detected here (and against Alpaca) instead of double-submitting.

The journal is deliberately plain JSONL so it stays diffable and needs no
database dependency. It lives under ``logs/`` which is gitignored.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class JournalEntry:
    """A single order record. Fields mirror what ``Order`` exposes we care about."""

    client_order_id: str
    symbol: str
    side: str
    qty: float
    limit_price: float | None
    time_in_force: str
    order_id: str | None = None
    status: str = "pending_submit"
    filled_qty: float = 0.0
    filled_avg_price: float | None = None
    replaced_by: str | None = None
    submitted_at: str = field(default_factory=_utcnow_iso)
    updated_at: str = field(default_factory=_utcnow_iso)
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class OrderJournal:
    """A minimal append-only journal keyed on ``client_order_id``."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, entry: JournalEntry) -> None:
        entry.updated_at = _utcnow_iso()
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry.to_dict()) + "\n")

    def load(self) -> list[dict[str, Any]]:
        """Return all journal rows in write order (empty if the file is absent)."""
        if not self.path.exists():
            return []
        rows: list[dict[str, Any]] = []
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
        return rows

    def _latest_by_client_order_id(self) -> dict[str, dict[str, Any]]:
        latest: dict[str, dict[str, Any]] = {}
        for row in self.load():
            latest[row["client_order_id"]] = row
        return latest

    def latest_rows(self) -> list[dict[str, Any]]:
        """Return the most recent journal row for each ``client_order_id``."""
        return list(self._latest_by_client_order_id().values())

    def get(self, client_order_id: str) -> dict[str, Any] | None:
        return self._latest_by_client_order_id().get(client_order_id)

    def append_update(self, client_order_id: str, **fields: Any) -> dict[str, Any] | None:
        """Write a new version of an existing entry with ``fields`` applied.

        Because the journal is append-only, an update is a fresh line whose
        fields are merged over the latest known row for that client id.
        """
        latest = self.get(client_order_id)
        if latest is None:
            return None
        merged = {**latest, **fields, "updated_at": _utcnow_iso()}
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(merged) + "\n")
        return merged

    def list_open(self) -> list[dict[str, Any]]:
        open_statuses = {"pending_submit", "new", "accepted", "pending_new", "partially_filled"}
        return [row for row in self._latest_by_client_order_id().values() if row["status"] in open_statuses]

    def list_partial_fills(self) -> list[dict[str, Any]]:
        rows = self._latest_by_client_order_id().values()
        return [row for row in rows if 0.0 < float(row.get("filled_qty", 0.0)) < float(row.get("qty", 0.0))]
