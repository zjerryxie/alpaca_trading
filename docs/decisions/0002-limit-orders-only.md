# 0002 Limit orders only

Status: accepted  
Date: 2026-12-20  
Source files: `paper_trading/execution/broker.py`, `research/strategies/mtf_rsi_pullback/execution.py`

## Decision

No market-order path exists. Orders use `LimitOrderRequest`. When immediate
fill is desired, price a marketable limit from the latest trade plus a small
offset.

## Why

Market orders are risky around wide spreads, fast moves and thin liquidity. A
marketable limit bounds the worst acceptable price while retaining immediate
execution intent.

## Consequences

- `marketable_limit_price()` handles BUY/SELL offset and rounding.
- `AlpacaBroker.submit_limit_order()` is the root order path.
- The MTF profile uses bracket limit entries and limit sells.
- Per-order and per-position caps are checked against `limit_price * qty`.

## Caveats

A marketable limit is not guaranteed to fill. Do not weaken the cap or switch to
a market order to force a fill.

## Related

- [Execution safety](../execution-safety.md)
- [Order journal and reconciliation](../order-journal.md)
