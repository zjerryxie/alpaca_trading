# 0019 Register VWMA volume-breakdown family and TECL/TQQQ monitor pipeline

Status: accepted  
Date: 2027-01-01  
Source files: `research/ideas/vwma-volume-breakdown.md`,
`research/strategies/vwma_volume_breakdown.py`, `research/vwma_monitor.py`,
`governance/strategies/strategy_universe.json`,
`governance/pipelines/registry.json`, `governance/strategy-universe.md`,
`docs/profiles/vwma-volume-breakdown-2027-01-01.md`, `research/README.md`

## Decision

Register `vwma_volume_breakdown` as strategy family **#3** and a new research
pipeline, `vwma_volume_breakdown`, at:

- `current_stage: research`
- `lifecycle_status: active`
- `strategy_families: ["vwma_volume_breakdown"]`
- scope: TECL and TQQQ from `ETF_universe`; benchmark SPY
- Gate 1: `not_evaluated`

The design is an intraday, read-only exit-alert overlay for existing long
positions. It implements the owner-supplied corrected rules:

- `close < VWMA(5) < VWMA(10)`;
- `VWMA(10) - VWMA(5) >= 0.25% * close` or `>= 0.15 * ATR(14)`;
- time-of-day-normalized volume `>= 1.3x` the prior 20-session same-clock-time
  average (1.5x high-conviction flag);
- two-bar persistence below VWMA(10) or close below VWMA(20);
- closing-auction/15:45 ET bar excluded; regular session only;
- Tier 1 `HOLD`, Tier 2 `WATCH_TIGHTEN_STOP`, Tier 3 `EXIT_ALERT`.

The supplied specification defines only exit/alert behavior. No entry rule is
invented, and the strategy emits only `-1` (alert) or `0` signals. The monitor
does not place, modify or cancel orders and is not wired into `paper_trading/`,
`backtest/` runners or the broker adapter.

## Preservation of strategy #1

Strategy #1 `two_tranche_adjustable_stop` (static stop-loss + adjustable
trailing-stop design) is preserved unchanged and remains a separate registered
family and pipeline. The new monitor is an optional alert overlay that does not
replace resting static GTC protection.

## Exploratory evidence boundary

The profile records exploratory Alpaca IEX 15-minute diagnostics on local
2024-11-01..2026-12-31 cache only. They are in-sample, overlapping-lot and
descriptive results, not Gate-2 evidence. Forward returns after Tier 3 alerts
show weak short-horizon predictive value on this sample. No formal backtest,
risk budget, allocation tolerance, instrument-risk assessment, data-policy
manifest/split, backup, trial accounting or untouched OOS window is approved.

## Consequences

- The strategy universe now contains three families: #1
  `two_tranche_adjustable_stop`, #2 `mean_reversion`, and #3
  `vwma_volume_breakdown`.
- The pipeline registry now contains three active research pipelines:
  `two_tranche_adjustable_stop`, `spy_mean_reversion`, and
  `vwma_volume_breakdown`.
- `vwma_volume_breakdown` must complete owner approvals, data-policy manifests,
  intraday stress/cost analysis and Gate 1 before any formal backtest, and any
  entry rule requires a separate approved design.
- No broker, order, execution, data-download or MySQL behavior changed. All
  hard safety rules (paper-first, limit-only orders, fail-closed caps,
  idempotency, journaling/reconciliation, no secrets) remain intact.
