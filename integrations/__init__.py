"""MySQL + web publishing integration for the Alpaca paper/backtest workspace.

This package is a **reporting mirror only**: it reads local report artifacts,
the order journal and the governance registry, then writes them into MySQL and
exposes a read-only web page on the Redwood Capital web2py app. It never
places orders or changes execution safety rules.
"""

from __future__ import annotations

__all__ = ["config", "remote", "snapshot", "mysql_store", "publish"]
