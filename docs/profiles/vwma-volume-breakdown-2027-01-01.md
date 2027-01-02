# Session VWAP + VWMA/EXPMA/KDJ Breakdown (TECL / TQQQ) — Exploratory Monitor (2027-01-01)

Status: research staging + exploratory exit-overlay diagnostic only (not
Gate-2 evidence, not a track record, not a go-live decision)  
Last reviewed: 2027-01-02  
Source files: `research/strategies/vwma_volume_breakdown.py`,
`research/vwma_monitor.py`, `tests/test_vwma_volume_breakdown.py`  
Related: `research/ideas/vwma-volume-breakdown.md`,
`docs/decisions/0020-update-vwma-monitor-with-session-vwap-and-expma.md`,
`docs/decisions/0021-add-kdj-filter-to-vwma-monitor.md`

## Summary

Separate research strategy (family #3 `vwma_volume_breakdown`) that monitors
an existing long TECL/TQQQ position and classifies regular-session 15-minute
bars into manual action tiers. It leaves strategy #1
(`two_tranche_adjustable_stop`, static-stop / adjustable-stop) unchanged and is
not wired into `paper_trading/` or any broker path.

- **Session VWAP:** typical price `(high + low + close) / 3` weighted by volume,
  reset each exchange session at 09:30 ET.
- **Rolling VWMA(5), VWMA(10), VWMA(20):** close weighted by volume over the
  last N bars, carrying across sessions.
- **Rolling EXPMA(5), EXPMA(10), EXPMA(20):** exponential moving average with
  `alpha = 2 / (N + 1)` for faster reversal detection.
- **KDJ(9, 3, 3):** RSV over the last 9 bars,
  `K = 2/3 K_prev + 1/3 RSV`, `D = 2/3 D_prev + 1/3 K` (smoothing
  `alpha = 1/3`) and `J = 3K - 2D`; zero-range/warmup RSV uses neutral 50.
- **Time-of-day volume conviction:** current volume compared with the average
  volume of the same exchange clock-time bucket over prior 15 sessions
  (minimum 3 observations; current bar excluded); `>= 1.3x` required, `1.5x`
  flags high conviction, and `>= 1.1x` is the overbought-trim volume floor.
- **Tier 0 default:** `HOLD`.
- **Tier 1 early warning actions:**
  - `close < EXPMA5 < EXPMA10` and `close < Session VWAP` →
    `TIER_1_WATCH_TIGHTEN_STOP`;
  - `J > 80` and `J < K`, `close < EXPMA5`, and time-of-day volume ratio
    `>= 1.1x` → `TIER_1_OVERBOUGHT_TRIM_ALERT`;
  - raw Tier 2 setup with KDJ deep oversold (`J < 0` or `K < 20`) →
    `OVERSOLD_HOLD_WATCH_BOUNCE` (suppresses panic exits at washed-out lows).
- **Tier 2 confirmed breakdown:** `close < VWMA5 < VWMA10` and
  `close < Session VWAP` and `VWMA10 - VWMA5 >= 0.25% * close` and
  time-of-day volume ratio `>= 1.3x` and KDJ death cross (`J < K` and
  `K < D`) and not deeply oversold → `TIER_2_CONFIRMED_EXIT_ALERT`.
- **Optional ATR fallback:** an ATR gap branch (`>= 0.15 * ATR`) is available
  via `min_gap_atr_mult`, but defaults to disabled (`0.0`) to match the latest
  attached rule. The two-bar persistence / VWMA20 columns remain diagnostic
  only and are not required for the latest alert.
- **Exclusions:** closing-auction/15:45 ET bar excluded; extended-hours bars
  excluded when intraday sessions contain multiple bars. Regular session is
  09:30–16:00 ET.
- **Signals:** `-1` on confirmed Tier 2 alerts, `0` otherwise; no invented
  entry rule and no automatic orders.
- **Read-only CLI:** `python -m research.vwma_monitor --symbol TECL --symbol TQQQ`
  uses Alpaca IEX bars by default (or `--parquet` for offline use) and prints
  tier/action (`K`/`D`/`J`) diagnostics. It never places or changes orders.

## Exploratory intraday diagnostics

Local Alpaca IEX 15-minute Parquet cache refreshed through 2026-12-31
(`TECL_15Min`: 10,764 bars / 540 sessions; `TQQQ_15Min`: 17,689 bars / 541
sessions), spanning 2024-11-01 to 2026-12-31. All figures below are
in-sample exploratory diagnostics only.

### Tier and alert counts

| Symbol | Evaluated bars | Tier 0 HOLD | Tier 1 early warning | Tier 2 exit alert | MOC bars excluded | Outside-hours bars excluded |
|---|---:|---:|---:|---:|---:|---:|
| TECL | 10,073 | 7,271 | 2,659 | 143 | 546 | 84 |
| TQQQ | 13,363 | 9,609 | 3,550 | 204 | 1,820 | 3,718 |

Tier 1 early-warning composition (actions): TECL 2,175 watch/tighten,
10 overbought-trim and 474 oversold-bounce watches; TQQQ 2,941 watch/tighten,
12 overbought-trim and 597 oversold-bounce watches.

### Hypothetical exit-overlay comparison

To avoid inventing an entry rule, each eligible regular-session open after
indicator warmup is treated as a hypothetical existing long position, simulated
independently through exit or end of data. Static baseline: fixed -16% stop
with 5 bps slippage on exits. Overlay variant: exit at the next bar open after
a Tier 2 alert, keeping the static stop as a hard backstop. Entry is at the
session open with 5 bps slippage. These are overlapping-lot diagnostics, not a
complete tradable strategy or portfolio P&L.

| Symbol | Entries | Static avg / median | Overlay avg / median | Overlay win rate | Buy-and-hold (first entry open → last close) |
|---|---:|---:|---:|---:|---:|
| TECL | 536 | -10.05% / -16.04% | -1.38% / -1.95% | 34.51% | -6.47% |
| TQQQ | 537 | -5.42% / -16.04% | +1.23% / -0.97% | 40.78% | +24.54% |

Overlay exit reasons: TECL 470 alert exits, 26 gap-stop exits, 25 stop exits,
15 marked to market at end; TQQQ 524 alert exits, 8 stop exits, 1 gap-stop exit,
4 marked to market at end. The apparent improvement over the static stop mainly
reflects exiting earlier on intraday breakdowns rather than holding through
repeated -16% stop-outs; it is not a claim that the alerts predict negative
forward returns.

### Forward returns after Tier 2 alerts

Close-to-close returns after an alert bar, descriptive only (not tradable P&L):

| Symbol | Horizon (bars) | Alert mean | Alert negative % | Baseline mean | Baseline negative % |
|---|---:|---:|---:|---:|---:|
| TECL | 1 | +0.03% | 55.24% | +0.01% | 48.28% |
| TECL | 4 | +0.14% | 50.35% | +0.03% | 46.58% |
| TECL | 13 | +0.28% | 48.95% | +0.10% | 45.33% |
| TECL | 26 | +1.04% | 41.26% | +0.19% | 46.12% |
| TQQQ | 1 | +0.08% | 50.49% | +0.00% | 47.84% |
| TQQQ | 4 | +0.10% | 51.47% | +0.00% | 47.11% |
| TQQQ | 13 | -0.28% | 49.02% | +0.04% | 45.32% |
| TQQQ | 26 | -0.29% | 48.04% | +0.10% | 45.90% |

The forward-return table shows weak short-horizon predictive value on this
sample; the overlay comparison should therefore be read as a risk-management
diagnostic rather than evidence of alpha. No parameter optimization was run on
these results.

## Data limitations

- IEX is a partial-market intraday feed; consolidated volume differs.
- History begins 2024-11-01, so the 2020 COVID crash and 2022 bear market are
  absent; formal leveraged stress evidence is missing.
- No approved data-policy source/cleaning/normalization/split manifests,
  assignment IDs, backup or untouched OOS window exist for these intraday bars.
- Costs use only 5 bps slippage; spreads, market impact, borrowing/financing,
  ex-distribution handling and volatility decay are not modeled.
- The supplied specification defines exit alerts only, not entries. The
  hypothetical session-open entries are a diagnostic device, not a registered
  entry rule.

## Governance and stage status

Registered as pipeline `vwma_volume_breakdown`, strategy family #3
`vwma_volume_breakdown` (decisions 0019, 0020 and 0021):

- `current_stage: research`, `lifecycle_status: active`, scope `TECL`/`TQQQ`
  from `ETF_universe`, benchmark `SPY`.
- Risk limits, allocation tolerance and 3x instrument-risk profile remain
  **`pending_approval` / `pending_assessment`**; Gate 1 is **`not_evaluated`**;
  backtest/paper/live/live_production are `not_started`.
- Strategy #1 `two_tranche_adjustable_stop` is preserved unchanged.
- No orders, broker changes or paper wiring are implied.

## Verification

```bash
.venv/bin/python -m pytest tests/test_vwma_volume_breakdown.py -q
.venv/bin/python -m research.vwma_monitor --symbol TECL --parquet data/TECL_15Min.parquet
```
