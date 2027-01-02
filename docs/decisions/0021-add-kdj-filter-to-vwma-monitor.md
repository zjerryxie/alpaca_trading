# 0021 Add KDJ(9,3,3) filter to VWMA breakdown monitor

Status: accepted  
Date: 2027-01-02  
Source files: `research/strategies/vwma_volume_breakdown.py`,
`research/vwma_monitor.py`, `tests/test_vwma_volume_breakdown.py`,
`docs/profiles/vwma-volume-breakdown-2027-01-01.md`,
`research/ideas/vwma-volume-breakdown.md`,
`governance/strategies/strategy_universe.json`,
`governance/pipelines/registry.json`

## Decision

Update research family #3 `vwma_volume_breakdown` with the attached KDJ(9,3,3)
filter while keeping Session VWAP, EXPMA, VWMA and time-of-day volume
conviction:

- Add **KDJ(9,3,3)**: RSV over the last 9 bars,
  `K = 2/3 K_prev + 1/3 RSV`, `D = 2/3 D_prev + 1/3 K` (smoothing
  `alpha = 1/3`) and `J = 3K - 2D`; zero-range/warmup RSV uses neutral 50.
- Keep Tier 0 default `HOLD` and replace the tier/action mapping with:
  - Tier 1 early warning: `close < EXPMA5 < EXPMA10` and
    `close < Session VWAP` → `TIER_1_WATCH_TIGHTEN_STOP`;
  - Tier 1 overbought trim alert: `J > 80` and `J < K`, `close < EXPMA5`,
    time-of-day volume ratio `>= 1.1x` →
    `TIER_1_OVERBOUGHT_TRIM_ALERT`;
  - oversold bounce watch: a raw Tier 2 setup with KDJ deep oversold
    (`J < 0` or `K < 20`) → `OVERSOLD_HOLD_WATCH_BOUNCE`, suppressing panic
    exits at washed-out lows;
  - Tier 2 confirmed breakdown: `close < VWMA5 < VWMA10`,
    `close < Session VWAP`, `VWMA10 - VWMA5 >= 0.25% * close`, time-of-day
    volume ratio `>= 1.3x`, KDJ death cross (`J < K` and `K < D`), and not
    deeply oversold → `TIER_2_CONFIRMED_EXIT_ALERT`.
- Keep the optional ATR gap fallback disabled by default, the 15:45 ET
  closing-auction/15:45–16:00 bar exclusion, regular-hours filtering, the
  15-session time-of-day volume lookback (minimum 3 observations), and the
  two-bar persistence / VWMA20 diagnostic columns.
- Preserve read-only behavior: only confirmed Tier 2 alerts emit `-1`; Tier 1
  states appear in the `action` column; no entry rule is invented and no orders
  are placed.

## Why

The KDJ overbought turn with elevated volume flags distribution into strength,
the death cross adds a momentum filter against false breakdowns, and deep
oversold suppression avoids treating washed-out lows as fresh exits. Tier 2
still requires VWMA structure, Session VWAP, gap and volume conviction.

## Consequences

- Strategy #1 `two_tranche_adjustable_stop` is unchanged.
- Family #3 and pipeline `vwma_volume_breakdown` remain at research / active
  with Gate 1 `not_evaluated`; no risk, allocation, data-policy, gate or broker
  approval is implied.
- Exploratory profile metrics are refreshed with the KDJ filter; they remain
  in-sample diagnostics, not Gate-2 evidence and not a track record.
- No broker, order, execution, data-download or MySQL behavior changed.
