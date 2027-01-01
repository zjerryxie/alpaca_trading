# 0016 Cleanup and register the TECL/TQQQ two-tranche pipeline

Status: accepted  
Date: 2027-01-01  
Source files: `governance/pipelines/registry.json`,
`governance/strategies/strategy_universe.json`,
`governance/strategy-universe.md`,
`docs/profiles/two-tranche-adjustable-stop-2026-12-31.md`

## Decision

Clear the existing registered pipeline records and registered strategy-family
entries, then register only the TECL/TQQQ two-tranche adjustable-stop backtest
pipeline:

- Registry: one pipeline, `two_tranche_adjustable_stop`, at `current_stage:
  research`, `lifecycle_status: active`.
- Strategy universe: reset to the single family
  `#1 two_tranche_adjustable_stop`; `high_frequency` and `market_making` remain
  listed under `excluded`.
- Scope: `TECL` and `TQQQ` from `ETF_universe`, benchmark `SPY`.
- Model: long/flat two-tranche state machine. Tranche A pairs a fixed downside
  stop with a fixed profit target; Tranche B holds a fixed downside stop until
  the trigger and then permanently converts to a trailing stop measured from the
  running high-water mark. Same-bar stop/target conflicts use conservative
  stop-first resolution and gap-through fills use the bar open with configured
  stop slippage.
- The pipeline records the existing exploratory cached-data metrics under
  `research` only; `backtest`, `paper`, `live` and `live_production` remain
  `not_started` and Gate 1 is `not_evaluated`.

Removed pipeline records: `strategy_1`, `adaptive_trading`, `hybrid_sma_rsi`,
`mtf_rsi_pullback`, `buy_with_stop_loss`.

Removed strategy-family entries: `trend_momentum`, `mean_reversion`,
`volatility_harvesting`, `relative_value_arbitrage`, `statistical_arbitrage`,
`factor_risk_premia`, `event_driven_macro`, `machine_learning`.

## Why

The owner requested a clean registry containing only the active TECL/TQQQ
two-tranche backtest candidate. Clearing obsolete pipeline and family records
avoids stale registrations implying active research or paper programs.

## Consequences

- Pipeline registration stays mandatory: the new pipeline maps to the single
  registered family `two_tranche_adjustable_stop` (#1). Future strategies need a
  new owner-approved family definition before registration.
- The existing research code, profiles and tests for removed pipelines are not
  deleted; they remain unregistered exploratory artifacts.
- The leveraged/high-volatility controls still apply: risk limits, allocation
  tolerance and the instrument risk profile are `pending_approval` /
  `pending_assessment`; 2020 COVID and 2022 bear stress, gap/stop slippage,
  ex-distribution gaps and decay/financing evidence must be completed before
  Gate 1/2.
- No broker, order, execution, data-download or MySQL behavior changed; paper
  remains the default and limit orders only, and no market-order or live-trading
  path was added.
