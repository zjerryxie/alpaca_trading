# 0004 Isolated MTF profile

Status: accepted for experimentation  
Date: 2026-12-20  
Source files: `profiles/mtf_rsi_pullback/`

## Decision

The Daily-trend + 4H-RSI strategy lives in an isolated `profiles/` package with
its own config, data cache, journal and CLI. It reuses the root broker adapter
instead of duplicating safety logic.

## Why

The root CLI remains a simple paper/evidence sandbox. A multi-timeframe profile
needs different feeds, bar alignment, bracket orders and universe rules.
Isolation prevents those details from contaminating the root stack.

## Consequences

- Separate data path: `profiles/mtf_rsi_pullback/data/`.
- Separate journal: `profiles/mtf_rsi_pullback/logs/orders.jsonl`.
- Separate CLI entrypoint: `python -m profiles.mtf_rsi_pullback.cli`.
- Root `AlpacaBroker` still enforces paper gate, caps, limit orders and
  reconciliation.
- Profile adds deterministic bar-based client IDs and a concurrent-position
  cap.

## Caveats

The profile is untracked and experimental. Commit only after review, keep
parameters frozen before OOS reporting, and do not treat a scan as evidence.

## Related

- [MTF RSI Pullback profile](../profiles/mtf-rsi-pullback.md)
- [Execution safety](../execution-safety.md)
