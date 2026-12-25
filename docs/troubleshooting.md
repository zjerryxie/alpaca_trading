# Troubleshooting

Status: canonical  
Last reviewed: 2026-12-20  
Source files: `core/config.py`, `core/data.py`, `paper_trading/execution/broker.py`, `research/strategies/mtf_rsi_pullback/`

## Missing credentials

Symptom:

```text
Missing ALPACA_API_KEY or ALPACA_SECRET_KEY in .env
```

Cause: `settings.validate()` requires both keys, even for cached backtests.

Fix: create a local `.env` with paper keys. Do not commit it. See [Config](config.md).

## Live trading locked

Symptom:

```text
Live trading is locked
Adapter safety gate: refusing to trade
```

Cause: `ALPACA_PAPER=false` without the exact live phrase, or a stale environment.

Fix for normal work: keep `ALPACA_PAPER=true`. Do not set the live phrase unless
you deliberately intend live trading and have completed the live conversion
work.

## No market data returned

Possible causes:

- symbol not available on the selected feed,
- wrong feed subscription (SIP vs IEX),
- request window too short or malformed,
- Alpaca API error.

Check `inspect_4h_alignment()` and the profile `check-alignment` mode. For root
data, remember the 16-minute IEX holdback.

## Insufficient bars

Symptom:

```text
Need at least N bars
```

Causes:

- SMA crossover needs `slow_window + 1` bars,
- profile daily trend needs `daily_sma_window` daily bars,
- profile 4H evaluation needs `max(rsi_period, atr_period) + 2` bars.

Fix: extend lookback or use a smaller window. Do not tune windows on the same
window used to report performance.

## Unsupported timeframe or feed

Root supports `1Min`, `5Min`, `15Min`, `1Hour`, `1Day`.  
Profile adds `4Hour`, and feeds are `sip`, `iex`, `delayed_sip`.

Fix: use a supported value. See [Data](data.md).

## Benchmark unavailable

Symptom:

```text
(benchmark SPY unavailable: ...)
```

The benchmark is best-effort. The backtest can still run, but the result lacks a
benchmark and is weaker evidence. Fix the benchmark fetch or cache before
reporting the result as evidence.

## Incomplete 4-hour bar

Symptom: a profile scan reports excluded forming bars.

Cause: Alpaca 4H timestamps are bar starts; the last bar may still be forming.

Fix: keep `drop_incomplete_bar=true` and use `check-alignment`. Do not scan on a
forming bar.

## Bracket order deferred

Symptom:

```text
Market closed: bracket orders require regular hours
```

Cause: profile `regular_hours_only_brackets=true` and the market clock is closed.

Fix: rerun during regular hours or accept the deferral. Do not bypass the guard
to place brackets outside regular hours.

## Risk block

Symptom:

```text
Risk Block: ... exceeds MAX_ORDER_DOLLAR_VALUE
Risk Block: Projected position ... exceeds MAX_POSITION_DOLLAR_VALUE
```

Cause: cap would be breached. This is correct fail-closed behavior.

Fix: reduce size. Do not truncate silently in the adapter. Note that caps are
checked against `limit_price * qty`, not expected fill price.

## Duplicate order replay

Symptom: an order result has `idempotent_replay=True`.

Cause: an existing Alpaca order was found for that `client_order_id`.

Meaning: this is intentional, not a duplicate submission. Root-generated IDs are
unique unless the caller supplies an explicit ID; the MTF profile uses a
deterministic bar-based ID.

## Partial fills

Symptom: reconciliation reports partial fills.

Cause: Alpaca reports `0 < filled_qty < qty`.

Action: inspect the journal row and broker state. Do not assume the full order
filled. Holds and rebalances should reconcile before acting again.

## Stale cache

Symptom: backtest/scan results do not match current market history.

Cause: `--use-cache` or an old Parquet file.

Fix: rerun without `--use-cache`; paper mode already refreshes bars. Delete the
stale cache only when intentionally refetching.

## PDF not searchable

The architecture PDF is a source artifact. Convert important sections into
Markdown in this knowledge base so AI tools can search and cite them.

## Related

- [Config](config.md)
- [Data](data.md)
- [Execution safety](execution-safety.md)
- [Order journal and reconciliation](order-journal.md)
