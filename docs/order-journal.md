# Order Journal and Reconciliation

Status: canonical  
Last reviewed: 2026-12-25  
Source files: `paper_trading/execution/journal.py`, `paper_trading/execution/broker.py`, `paper_trading/execution/fills.py`

## Summary

The order journal is an append-only JSONL file keyed on `client_order_id`. It
supports idempotency, status tracking, partial-fill detection and broker
reconciliation without adding a database dependency.

Root journal path: `logs/orders.jsonl`  
strategy_1 journal path: `logs/strategy_1/orders.jsonl`  
Research profile journal path: `research/strategies/mtf_rsi_pullback/logs/orders.jsonl`

Both are gitignored.

## Journal entry fields

`JournalEntry` includes:

- `client_order_id`
- `symbol`
- `side`
- `qty`
- `limit_price`
- `time_in_force`
- `order_id`
- `status`
- `filled_qty`
- `filled_avg_price`
- `replaced_by`
- `submitted_at`
- `updated_at`
- `note`

## Append-only updates

`record()` writes a new line. `append_update()` loads the latest row for a
`client_order_id`, merges supplied fields, stamps a new `updated_at`, and appends
the merged row. Nothing is rewritten in place.

Helpers:

- `load()` — all rows in write order.
- `latest_rows()` — latest row per `client_order_id`.
- `get(cid)` — one latest row.
- `list_open()` — latest rows with open statuses.
- `list_partial_fills()` — rows where `0 < filled_qty < qty`.

Open statuses:

```text
pending_submit, new, accepted, pending_new, partially_filled
```

## Order lifecycle writes

`AlpacaBroker.submit_limit_order()` writes:

1. `pending_submit` before calling Alpaca,
2. `submit_failed` on API error, or
3. the returned Alpaca status with `order_id`, `filled_qty` and average price.

`cancel_order()`, `replace_order()` and `get_order_status()` append additional
updates. A replayed order does not resubmit or create a new journal row from the
adapter itself.

## Reconciliation

`AlpacaBroker.reconcile()`:

1. Lists Alpaca orders with `QueryOrderStatus.ALL`, limit `500`, descending.
2. Indexes them by `client_order_id` and by Alpaca `order_id`.
3. Walks `journal.latest_rows()`.
4. Matches by client ID first, then stored Alpaca order ID.
5. Appends a `reconciled` update.
6. Returns `{"updated": [...], "partial_fills": [...]}`.

A partial fill is `0 < filled_qty < qty`. Missing Alpaca orders are skipped; they
are not deleted from the journal.

## Fill comparison

`paper_trading/execution/fills.py` is CSV import only. No IBKR Gateway code exists.

Alpaca fills come from journal rows with `filled_qty > 0` and a non-null
`filled_avg_price`. IBKR fills come from a CSV with required columns:

```text
symbol, side, qty, price
```

Optional column: `time`.

`compare_fills()` reports per-symbol and overall VWAP plus quantity differences.
`slippage_vs_reference()` reports signed slippage in bps; positive means cost to
the trader.

## Operating notes

- Treat the journal as evidence, not a source of truth for current broker state.
  Reconcile before drawing conclusions.
- Do not hand-edit journal lines. Append through the API.
- Do not commit journals, logs or fills exports.
- Preserve client IDs: they are the idempotency key.

## Related

- [Execution safety](execution-safety.md)
- [Runbook](runbook.md)
- [Testing](testing.md)
