# 0018 Register mean-reversion family and SPY research pipeline

Status: accepted  
Date: 2027-01-01  
Source files: `research/ideas/mean-reversion-single-asset.md`,
`governance/strategies/strategy_universe.json`,
`governance/pipelines/registry.json`,
`governance/strategy-universe.md`,
`research/README.md`

## Decision

Reintroduce `mean_reversion` as strategy family **#2** and register a second
pipeline, `spy_mean_reversion`, at:

- `current_stage: research`
- `lifecycle_status: active`
- `strategy_families: ["mean_reversion"]`
- scope: `SPY` from `ETF_universe`; benchmark `SPY`
- Gate 1: `not_evaluated`

The initial design is a single-asset, long-only SPY research pilot studying
Bollinger/z-score mean reversion. RSI confirmation, ADX/statistical regime
filters and the 200-day trend filter are separate research variants, not part of
a passed baseline. The idea note documents the candidate design, risk controls
and open decisions.

This is taxonomy and research registration only. No risk budget, allocation
tolerance, instrument-risk assessment, data-policy manifest, trial protocol or
untouched OOS split is approved. No strategy prototype, backtest, paper order or
broker change is authorized by this decision.

## Why

The owner approved starting a second research pipeline for mean reversion after
the existing TECL/TQQQ two-tranche pipeline. A single, liquid, unleveraged ETF is
the smallest useful first experiment and fits the current daily-bar, long-only
stack; the shared stock universe currently contains only MU. Mean reversion is
kept distinct from volatility harvesting, consistent with decision 0010.

## Consequences

- The strategy universe now contains two families: #1
  `two_tranche_adjustable_stop` and #2 `mean_reversion`.
- The pipeline registry now contains two active research pipelines:
  `two_tranche_adjustable_stop` and `spy_mean_reversion`.
- `spy_mean_reversion` must still complete research staging, owner approvals,
  data-policy manifests, backfill, trial pre-registration and Gate 1 before any
  formal backtest.
- No hard safety rule, allocation policy, risk threshold, gate status or broker
  behavior is relaxed.
