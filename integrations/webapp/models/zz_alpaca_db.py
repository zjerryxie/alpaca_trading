# -*- coding: utf-8 -*-
"""MySQL tables for the read-only Alpaca paper/backtest mirror.

Runs after console_db.py (alphabetical order) and reuses the app's `db`
connection to `zxie24$redwood`. Every statement is guarded so a database
outage cannot take the public marketing pages down.

Nothing in these tables can place, modify or cancel an order. They are a
projection of local reports, the order journal and the governance registry.

`migrate=False`: `integrations/mysql_store.py` creates these tables with raw
`CREATE TABLE IF NOT EXISTS` DDL before publishing, so Pydal must not try to
re-create them.
"""

try:
    if db is not None:
        db.define_table(
            'alpaca_report',
            Field('report_key', 'string', length=128, unique=True, notnull=True),
            Field('kind', 'string', length=40),
            Field('name', 'string', length=160),
            Field('title', 'string', length=400),
            Field('generated_at', 'string', length=40),
            Field('body', 'text'),
            Field('payload', 'text'),
            Field('updated', 'datetime'),
            migrate=False,
        )
        db.define_table(
            'alpaca_order',
            Field('client_order_id', 'string', length=120, unique=True, notnull=True),
            Field('symbol', 'string', length=16),
            Field('side', 'string', length=8),
            Field('qty', 'double'),
            Field('limit_price', 'double'),
            Field('time_in_force', 'string', length=16),
            Field('order_id', 'string', length=120),
            Field('status', 'string', length=32),
            Field('filled_qty', 'double'),
            Field('filled_avg_price', 'double'),
            Field('submitted_at', 'string', length=40),
            Field('journal_updated_at', 'string', length=40),
            Field('note', 'text'),
            Field('payload', 'text'),
            Field('updated', 'datetime'),
            migrate=False,
        )
        db.define_table(
            'alpaca_pipeline',
            Field('pipeline_id', 'string', length=64, unique=True, notnull=True),
            Field('name', 'string', length=240),
            Field('summary', 'text'),
            Field('lifecycle_status', 'string', length=24),
            Field('current_stage', 'string', length=24),
            Field('next_step', 'text'),
            Field('stages_summary', 'string', length=240),
            Field('pipeline_updated_at', 'string', length=32),
            Field('payload', 'text'),
            Field('updated', 'datetime'),
            migrate=False,
        )
        db.define_table(
            'alpaca_snapshot',
            Field('snapshot_key', 'string', length=64, unique=True, notnull=True),
            Field('generated_at', 'string', length=40),
            Field('payload', 'text'),
            Field('updated', 'datetime'),
            migrate=False,
        )
except Exception as _exc:  # noqa: BLE001 - keep public pages alive
    db_error = ('alpaca table setup: ' + str(_exc))[:300]
