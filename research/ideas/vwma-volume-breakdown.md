# Idea: Session VWAP + VWMA/EXPMA Volume Breakdown (TECL / TQQQ)

Status: **research staging — read-only exit-alert overlay**. The
`vwma_volume_breakdown` family (#3) and pipeline are registered at research
stage with lifecycle `active`; Gate 1 has not been evaluated and no formal
backtest evidence or trading result is claimed here.  
Last reviewed: 2027-01-01  
Scope: existing long positions in TECL and TQQQ (3x leveraged ETFs, shared
`ETF_universe`); no new entry rule is supplied or invented.

## Separation from strategy #1

Strategy family #1 `two_tranche_adjustable_stop` remains the static-stop /
adjustable-trailing-stop position management design and is unchanged. This
family is an intraday **exit-alert monitor** that can coexist with resting
static protection; it does not replace, cancel or submit broker orders and is
not wired into `paper_trading/` or `backtest/` runners.

## Indicators

- **Session VWAP (since 09:30 ET):** cumulative `typical_price * volume` divided
  by cumulative volume, reset each exchange session. Measures today's average
  institutional cost; a close below it means intraday buyers are underwater.
- **Rolling VWMA(5, 10, 20):** volume-weighted close average over the last N
  bars, carrying across sessions to preserve overnight gap information.
- **Rolling EXPMA / EMA(5, 10, 20):** exponential moving average with
  `alpha = 2 / (N + 1)`; reacts faster than VWMA before a delayed volume spike.
- **Time-of-day-normalized volume:** bar volume compared with the average of
  the same exchange clock-time bucket over prior sessions (default 15-session
  lookback, minimum 3 observations; current bar shifted out). `>= 1.3x` is
  conviction; `>= 1.5x` flags high conviction.

## Rules

1. **Tier 0 default — `HOLD`:** neither warning nor confirmed breakdown.
2. **Tier 1 early warning — `WATCH_TIGHTEN_STOP`:**
   `close_t < EXPMA(5)_t < EXPMA(10)_t` **and** `close_t < Session_VWAP_t`.
   Fast momentum has rolled over below today's institutional average cost;
   manually watch or tighten the protective stop.
3. **Tier 2 confirmed breakdown — `EXIT_ALERT`:**
   - `close_t < VWMA(5)_t < VWMA(10)_t` and `close_t < Session_VWAP_t`;
   - `VWMA(10)_t - VWMA(5)_t >= 0.0025 * close_t` (optional ATR fallback
     `>= 0.15 * ATR(14)` can be enabled with `min_gap_atr_mult=0.15`, default
     disabled to match the attached rule);
   - time-of-day volume ratio `>= 1.3x`.
   Manually trim or exit; no automatic order.
4. **Closing-auction exclusion:** bars starting at 15:45 ET or later (the
   15:45–16:00 last 15-minute bar and any 16:00 MOC label) are excluded from
   evaluation and alerts. Extended-hours bars outside 09:30–16:00 ET are
   filtered out when intraday data is present.

Tier 2 is implemented as a `-1` exit/alert signal; the strategy never emits an
entry (`+1`) signal because the supplied specification contains no entry rule.
The earlier two-bar persistence / VWMA20 columns are retained as diagnostics
but are not required by the latest attached rule.

## Data and evidence status

Exploratory diagnostics use local Alpaca IEX 15-minute Parquet bars
(`TECL_15Min.parquet`: 10,764 bars / 540 sessions;
`TQQQ_15Min.parquet`: 17,689 bars / 541 sessions) spanning 2024-11-01 through
2026-12-31. They are exploratory and in-sample only: no approved data-policy
source/cleaning/normalization/split manifests, no assignment IDs or backup, no
untouched out-of-sample window, no pre-registered trial accounting, and no
2020/2022 leveraged stress analysis. They are not Gate 2 evidence.

The local intraday cache does not cover the 2020 COVID crash or 2022 bear
market, and IEX is a partial-market feed. Formal work requires approved
intraday source/coverage documentation, chronological splits, execution-cost
and gap analysis, and pre-registration. See
[`docs/profiles/vwma-volume-breakdown-2027-01-01.md`](../../docs/profiles/vwma-volume-breakdown-2027-01-01.md).

## Research sequence

1. Owner approval is recorded in decisions 0019 and 0020; family #3 and the
   `vwma_volume_breakdown` pipeline are registered at research stage with Gate 1
   unevaluated and risk/allocation/instrument approvals pending.
2. Decide whether any entry rule belongs in a separate design; do not infer one
   from the exit-alert specification.
3. Record data-policy manifests/splits/backups for approved intraday data,
   backfill leveraged stress periods, and pre-register alert-delivery,
   manual-review, cost and trial-accounting protocols.
4. Run IS-only diagnostics and a frozen OOS evaluation only after Gate 1.

## Prior art in this repo

The research prototype is
[`research/strategies/vwma_volume_breakdown.py`](../strategies/vwma_volume_breakdown.py)
with a read-only CLI in [`research/vwma_monitor.py`](../vwma_monitor.py). The
registered strategy #1 prototype lives in
[`research/strategies/two_tranche_adjustable_stop.py`](../strategies/two_tranche_adjustable_stop.py)
and remains unchanged.
