# 0020 Update VWMA monitor with Session VWAP and EXPMA early warning

Status: accepted  
Date: 2027-01-01  
Source files: `research/strategies/vwma_volume_breakdown.py`,
`research/vwma_monitor.py`, `tests/test_vwma_volume_breakdown.py`,
`docs/profiles/vwma-volume-breakdown-2027-01-01.md`,
`research/ideas/vwma-volume-breakdown.md`,
`governance/strategies/strategy_universe.json`,
`governance/pipelines/registry.json`

## Decision

Update research family #3 `vwma_volume_breakdown` to the attached
Session VWAP + VWMA/EXPMA specification:

- Add **Session VWAP** on typical price `(high + low + close) / 3` weighted by
  volume, reset each exchange session at 09:30 ET.
- Add **EXPMA / EMA(5, 10, 20)** with `alpha = 2 / (N + 1)` alongside rolling
  VWMA(5, 10, 20).
- Replace the tier mapping with:
  - Tier 0 default: `HOLD`;
  - Tier 1 early warning: `close < EXPMA5 < EXPMA10` and
    `close < Session VWAP` → `WATCH_TIGHTEN_STOP`;
  - Tier 2 confirmed breakdown: `close < VWMA5 < VWMA10` and
    `close < Session VWAP` and `VWMA10 - VWMA5 >= 0.25% * close` and
    time-of-day volume ratio `>= 1.3x` → `EXIT_ALERT`.
- Default time-of-day volume normalization to a 15-session prior window with a
  3-observation minimum (still within the owner's 10–20 session requirement),
  excluding the current bar.
- Default the optional ATR-gap fallback to disabled to match the attached
  percentage-gap rule; it remains configurable with `min_gap_atr_mult=0.15`.
- Keep the 15:45 ET closing-auction/15:45–16:00 bar exclusion and regular-hours
  filtering, since 15-minute bar timestamps are bar starts and there is no
  16:00 bar label in the feed.
- Keep two-bar persistence and VWMA20 columns as diagnostic fields only; they
  are no longer required for the Tier 2 alert.
- Preserve the read-only behavior: Tier 2 emits a `-1` alert signal, no entry
  rule is invented, and no orders are placed.

## Why

Session VWAP adds the institutional average-cost level missing from the
rolling-only monitor; EXPMA reacts faster to sharp reversals before a volume
spike reaches VWMA, providing an earlier stop-tightening warning while Tier 2
still requires VWMA structure, Session VWAP and volume conviction.

## Consequences

- Strategy #1 `two_tranche_adjustable_stop` is unchanged.
- Family #3 and pipeline `vwma_volume_breakdown` remain at research / active
  with Gate 1 `not_evaluated`; no risk, allocation, data-policy, gate or broker
  approval is implied.
- Exploratory profile metrics and documentation are refreshed for the updated
  tiers; they remain in-sample diagnostics, not Gate-2 evidence.
- No broker, order, execution, data-download or MySQL behavior changed.
