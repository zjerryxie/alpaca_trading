# 0003 Portable strategy contract

Status: accepted  
Date: 2026-12-20  
Source files: `strategies/base_strategy.py`, `strategies/portfolio.py`

## Decision

Strategies emit `TargetWeights` or signals and never talk to brokers.
`PortfolioRebalancer` converts weights into whole-share `OrderIntent` objects.
Only broker adapters create broker-specific order requests.

## Why

The same validated strategy logic should be portable to `myInvestment`/IBKR
without rewriting research code. Broker code must stay out of this personal
Alpaca project.

## Consequences

- `BaseStrategy` and `PortfolioStrategy` are broker-agnostic.
- `validate_weights()` enforces long-only exposure ≤ 1.0.
- Rebalancer can split orders to respect per-order caps and park residual in BIL.
- Backtest engines consume strategies directly; execution adapters consume
  intents/signals.

## Related

- [Architecture](../architecture.md)
- [Strategies](../strategies.md)
