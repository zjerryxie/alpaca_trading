# 0001 Paper-first by default

Status: accepted  
Date: 2026-12-20  
Source files: `core/config.py`, `paper_trading/execution/broker.py`

## Decision

Paper trading is the default. Live trading requires both:

```bash
ALPACA_PAPER=false
ALPACA_ALLOW_LIVE=I_UNDERSTAND_LIVE_TRADING
```

## Why

This is a personal research project. A single mis-set environment variable must
not route real money. The explicit phrase forces a deliberate second action.

## Consequences

- `TradingConfig.validate()` refuses live without the phrase.
- `AlpacaBroker._assert_paper_gate()` repeats the check inside the adapter.
- All trading methods call the adapter gate.
- Tests assert both behaviors.

## Non-goals

This does not make the prototype live-ready. Live conversion still needs
idempotency review, order journaling, reconciliation, limit-only orders and
operational sign-off.

## Related

- [Config](../config.md)
- [Execution safety](../execution-safety.md)
