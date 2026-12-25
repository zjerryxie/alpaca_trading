# Execution Safety

Status: canonical  
Last reviewed: 2026-12-25  
Source files: `core/config.py`, `paper_trading/execution/broker.py`, `paper_trading/execution/journal.py`, `research/strategies/mtf_rsi_pullback/execution.py`

## Summary

The Alpaca adapter is paper-first, limit-only, capped, idempotent and
journalled. Safety is enforced inside the adapter, not only by the CLI or config.
Do not weaken these guards to get a fill.

## Invariants

1. Paper is the default.
2. Live requires both `ALPACA_PAPER=false` and
   `ALPACA_ALLOW_LIVE=I_UNDERSTAND_LIVE_TRADING`.
3. No market-order method exists. `submit_limit_order` is the root order path.
4. Default order pricing is a **marketable limit**, not a market order.
5. `limit_price * qty` must not exceed `MAX_ORDER_DOLLAR_VALUE`.
6. For buys, existing position value plus estimated notional must not exceed
   `MAX_POSITION_DOLLAR_VALUE`.
7. Failures raise before submission; caps never silently truncate quantity.
8. Every submitted order is journalled under a `client_order_id`.
9. Reusing an explicit `client_order_id` replays the existing Alpaca order when
   found, instead of double-submitting.
10. Reconciliation refreshes status/fills and flags partial fills.

## Paper/live gate

`AlpacaBroker.__init__` calls `settings.validate()` and
`_assert_paper_gate()`. `_assert_paper_gate()` is also called by
`submit_limit_order`, `cancel_order`, `replace_order`, `reconcile` and
`cancel_all_open_orders`.

If paper is false and the live phrase is missing, construction and trading
refuse to proceed.

## Limit pricing

`marketable_limit_price(price, side, offset_bps)`:

- BUY: `round(price * (1 + offset_bps / 10_000), 2)`
- SELL: `round(price * (1 - offset_bps / 10_000), 2)`

The default offset is `LIMIT_OFFSET_BPS=5.0`. Price must be positive and offset
must be non-negative. The latest trade comes from the IEX feed in the root
adapter.

## Dollar caps

In `submit_limit_order`:

```text
estimated_notional = round(limit_price * qty, 2)
if estimated_notional > MAX_ORDER_DOLLAR_VALUE: raise ValueError
if BUY and existing_position_value + estimated_notional > MAX_POSITION_DOLLAR_VALUE: raise ValueError
```

`get_current_position_value()` treats an Alpaca 404 as zero; any other error is
raised so the position cap cannot be bypassed.

`replace_order()` rechecks the per-order cap when quantity or limit price
changes. It does not recheck the position cap; do not use replacement as a way
to enlarge exposure.

## Idempotency

Root adapter behavior:

- If the caller supplies `client_order_id`, Alpaca is queried first with
  `get_order_by_client_id`; an existing order is returned with
  `idempotent_replay=True`.
- If no ID is supplied, `_new_client_order_id()` builds
  `{prefix}-{symbol}-{side}-{UTC timestamp}-{uuid8}`. This is unique, not
  deterministic across retries.
- The experimental MTF executor builds a deterministic bar-based ID; see
  [MTF RSI Pullback profile](profiles/mtf-rsi-pullback.md).

For retry-safe workflows, supply a stable explicit ID.

## Journal and reconciliation

Every submission writes a `pending_submit` row before calling Alpaca. Success,
failure, cancel and replace write additional append-only rows. `reconcile()`
queries Alpaca orders and appends updated rows for journalled IDs. A partial fill
is any `0 < filled_qty < qty`.

See [Order journal and reconciliation](order-journal.md).

## Profile bracket extension

`research/strategies/mtf_rsi_pullback/execution.py` adds:

- limit bracket BUY entries with ATR stop-loss and take-profit,
- RSI overbought exits via marketable limit SELL,
- cancellation of resting legs before an exit,
- `max_concurrent_positions` exposure cap,
- regular-hours-only bracket guard,
- deterministic `client_order_id` per symbol/side/4H bar,
- profile-local journal under `research/strategies/mtf_rsi_pullback/logs/orders.jsonl`.

It still relies on `AlpacaBroker` for the adapter gate and caps.

## Known limits

- No commission/fee model is applied in backtests; slippage is modeled.
- `paper_trading/` strategy runners are capped signal executors, not a full
  portfolio executor; they reconcile the journal after submitting and write a run report.
- A deterministic ID is only guaranteed when the caller supplies one.
- Live is present in code but locked; conversion work is not complete for a
  production live system.

## Verification

- `tests/test_execution.py` covers caps, limit submission, replay, partial
  fills, cancel/replace journaling and the adapter gate.
- `tests/test_mtf_rsi_pullback.py` covers bracket submission, closed-market
  deferral, position cap, deterministic IDs and RSI exits.

Run `pytest`. See [Testing](testing.md).

## Related

- [Config](config.md)
- [Order journal and reconciliation](order-journal.md)
- [Decision: limit orders only](decisions/0002-limit-orders-only.md)
