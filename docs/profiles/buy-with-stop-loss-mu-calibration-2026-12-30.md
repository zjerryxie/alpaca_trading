# Buy-with-Stop-Loss — MU 3-Month Rolling Calibration Experiment (2026-12-30)

Status: exploratory learning run (not Gate-2 evidence, not a track record, not a
go-live decision)  
Last reviewed: 2026-12-30  
Pipeline id: `buy_with_stop_loss`  
Profile: [Buy-with-stop-loss profile](buy-with-stop-loss.md)  
Design doc: [Volatility-scaled trailing stop-limit](../../research/ideas/volatility-trailing-stop-limit.md)  
Source files: `backtest/buy_with_stop_loss.py`, `core/universes/Stock_universe.json`

This record is a learning experiment for how to structure **data split →
calibration optimizer → validation QC → OOS QC → developer/PM decisions** on a
single stock (`MU`). It uses the existing `buy_with_stop_loss` simulator and
Alpaca IEX daily bars fetched in memory. It is not a formal Gate-1/2 backtest,
does not record data-policy manifests, and has no approved risk limits or
allocation tolerance.

## Experimental strategy

- Buy `MU` at the close of the first session in a window and hold for a fixed
  **3-month holding period**.
- During the window, protect the position with the volatility-scaled trailing
  sell stop-limit:
  - `daily_reset=False` (GTC trail from running peak high since entry)
  - `sigma_window=42` (close-to-close log-return stdev)
  - `limit_offset_sigma` below the stop (`limit = stop * (1 - offset * sigma)`)
  - no 14-day rotation
  - if not stopped, mark/force liquidation at the last session's close
  - if stopped, stay in cash until the 3-month window ends (no re-entry)
- Initial capital `$100,000`, `slippage_bps=0.0` (exploratory), entry at close.
- Benchmark per window: buy & hold `MU` over the same window.

The two fitted parameters are:

- `k`: stop width in sigma units, bounds `k ∈ [3, 7]`
- `limit_offset_sigma`: limit buffer in sigma units, bounds
  `limit_offset_sigma ∈ [0.2, 0.8]`

## Data and chronological split

- Provider/feed: Alpaca IEX, `1Day`, `Adjustment.SPLIT`, via
  `core.data.AlpacaDataDownloader` through
  `backtest.buy_with_stop_loss.fetch_alpaca_bars`.
- Fetch: `MU` and `SPY`, requested window 2025-01-01 → 2026-12-29 with
  `warmup_days=425` (in-memory, `save_parquet=False`). No local Parquet cache or
  formal data-policy source/split/assignment manifests were written.
- Split:

| Partition | Date window | Role |
|---|---|---|
| **Calibration** | 2025-01-01 → 2026-06-30 | Rolling 3-month windows; optimizer fits `(k, offset)` |
| **Validation** | 2026-07-01 → 2026-09-30 | One 3-month window; single selection/QC pass on frozen calibration candidate |
| **Out-of-sample (OOS)** | 2026-10-01 → 2026-12-29 | One window (62 sessions, data through 2026-12-29); single QC pass after freeze |

The 2026 slices have been inspected in earlier exploratory MU runs, so the OOS
slice is **illustrative and contaminated for formal Gate-2 purposes**. A formal
Gate-2 result would require a fresh, untouched holdout after design freeze.

## Calibration construction (initial monthly-start example: 16 windows)

> Correction: this monthly-start construction was later expanded to a
> daily rolling window (one new 3-month window per trading session). See
> “Calibration window correction: daily rolling 3-month windows (311 windows)”
> below for the corrected calibration results.

In the calibration partition, start a 3-month window on the first trading
session of each month from January 2025 through April 2026. This gives **16
windows** (not 15), each ending on the last trading session of the third
calendar month; each window is 60–65 sessions long.

| # | Start | End | Sessions |
|---:|---|---|---:|
| 1 | 2025-01-02 | 2025-03-31 | 60 |
| 2 | 2025-02-03 | 2025-04-30 | 61 |
| 3 | 2025-03-03 | 2025-05-30 | 63 |
| 4 | 2025-04-01 | 2025-06-30 | 62 |
| 5 | 2025-05-01 | 2025-07-31 | 63 |
| 6 | 2025-06-02 | 2025-08-29 | 63 |
| 7 | 2025-07-01 | 2025-09-30 | 64 |
| 8 | 2025-08-01 | 2025-10-31 | 65 |
| 9 | 2025-09-02 | 2025-11-28 | 63 |
| 10 | 2025-10-01 | 2025-12-31 | 64 |
| 11 | 2025-11-03 | 2026-01-30 | 61 |
| 12 | 2025-12-01 | 2026-02-27 | 61 |
| 13 | 2026-01-02 | 2026-03-31 | 61 |
| 14 | 2026-02-02 | 2026-04-30 | 62 |
| 15 | 2026-03-02 | 2026-05-29 | 63 |
| 16 | 2026-04-01 | 2026-06-30 | 62 |

For each window `i` and candidate `(k, offset)`, record:

- `r_i`: strategy total return over the window
- `DD_i`: strategy max drawdown over the window
- `Sharpe_i`: annualized window Sharpe (as reported by the module)
- trigger/fill diagnostics: triggered flag, trigger date, exit date/reason,
  exit price, triggered-not-filled count

Because windows start monthly and last three months, adjacent windows overlap
heavily. They are not 16 independent samples; effective sample size is much
smaller.

## Optimizer and objectives

The objective is non-smooth and piecewise constant because fills depend on
discrete trigger days and gap/limit mechanics. The experiment used pure-NumPy
**differential evolution** (`scipy` is not installed in the project venv):

- population size 10, 25 generations, random seed 42
- bounds `k ∈ [3.0, 7.0]`, `offset ∈ [0.2, 0.8]`
- each evaluation averages the per-window metrics across all 16 calibration
  windows

Three candidate aggregate objectives were compared:

1. **Mean Sharpe** — maximize `mean(Sharpe_i)`.
2. **Mean Calmar** — maximize `mean(r_i / |DD_i|)`.
3. **Penalized return** — maximize `mean(r_i) − mean(|DD_i|)` (a return-minus-
   drawdown penalty).

In a formal run, one primary objective plus constraints and tie-break rules
would be pre-registered before optimization. Here the three are illustrative
comparisons.

## Results

All returns are total returns over each 3-month window; MDD is negative.
Calibration columns are means across the 16 windows. Trigger rate is the share
of calibration windows in which the stop triggered.

| Candidate / objective | Optimizer result | Calibration mean return | Calibration mean MDD | Calibration mean Sharpe | Calibration trigger rate | Validation 2026-07-01→09-30 | OOS 2026-10-01→12-29 |
|---|---|---:|---:|---:|---:|---|---|
| Reference `k=4.0, offset=0.5` | fixed | +16.78% | −13.38% | 1.21 | 100% | — | — |
| Reference `k=5.0, offset=0.5` (default) | fixed | +32.29% | −16.32% | 1.51 | 81% | **+3.31%** / MDD −28.46% / Sharpe 0.54 (not triggered) | **−14.94%** / MDD −14.94% / Sharpe −3.33 (exit 2026-10-13 @ $934.07) |
| Optimize **mean Sharpe** | `k=4.1323, offset=0.7575` | +24.64% | −13.74% | 1.70 | 100% | **−23.28%** / MDD −28.46% / Sharpe −1.82 (trigger 07-29, exit 07-30 @ $792.22) | **−14.15%** / MDD −14.15% / Sharpe −3.31 (trigger/exit 10-13 @ $942.74) |
| Optimize **mean Calmar** | `k=7.0000, offset=0.2000` (both bounds) | +36.33% | −20.60% | 1.45 | 56% | **+3.31%** / MDD −28.46% / Sharpe 0.54 (not triggered) | **−21.39%** / MDD −21.39% / Sharpe −4.40 (trigger/exit 10-15 @ $863.27) |
| Optimize **penalized return** (`mean return − mean |MDD|`) | `k=4.9710, offset=0.3954` | +32.64% | −16.19% | 1.55 | 81% | **+3.31%** / MDD −28.46% / Sharpe 0.54 (not triggered) | **−14.94%** / MDD −14.94% / Sharpe −3.33 (exit 2026-10-13 @ $934.07) |
| **Buy & hold MU** | benchmark | +57.53% | −23.05% | — | — | **+3.31%** / MDD −28.46% / final $103,312.87 | **−35.14%** / MDD −45.83% / final $64,856.35 |

Additional detail:

- Validation window: 2026-07-01 entry close $1,032.64 → 2026-09-30 close
  $1,066.85 (64 sessions); B&H +3.31%, final $103,312.87.
- OOS window: 2026-10-01 entry close $1,098.15 → 2026-12-29 close $712.22 (62
  sessions); B&H −35.14% (−$35,143.65), MDD −45.83%, final $64,856.35.
- Mean-Sharpe candidate: validation exit was a resting limit filled at the open
  on 2026-07-30 at $792.22 (final $76,717.93); OOS exit was a gap open below the
  limit that rebounded to the limit on 2026-10-13 at $942.74 (final $85,848.21).
- Mean-Calmar candidate: validation not triggered and identical to B&H; OOS
  intraday trigger filled at the limit on 2026-10-15 at $863.27 (final
  $78,611.32).
- Penalized/default candidate: validation not triggered; OOS gap through the
  stop filled at the open on 2026-10-13 at $934.07 (final $85,058.51).
- In calibration, buy & hold averaged +57.53% versus the best stop-loss
  candidate at +36.33%. The stop-limit mostly reduced drawdown and sometimes
  cut participation in bull windows; it was not a return-maximizing overlay on
  this sample.

## Objective refinement: pure excess return vs buy-and-hold

A follow-up learning question was whether to drop risk terms from the
calibration objective because the strategy is a fixed 3-month hold and the
stop-loss itself is the risk control:

\[
\max_{k \in [3,7],\;\text{offset} \in [0.2,0.8]}
\frac{1}{16}\sum_{i=1}^{16}\left(r_i(k,\text{offset}) - \text{BH}_i\right)
\]

where `BH_i` is buy-and-hold MU return over the same 3-month window.

Two observations from running this objective:

1. **It is mathematically the same as maximizing mean strategy return.** For
   the same 16 windows, `BH_i` does not depend on `(k, offset)`, so
   `mean(r_i − BH_i) = mean(r_i) − mean(BH_i)`. The benchmark shifts the
   objective by a constant and makes excess return explicit, but it does not
   change which candidate wins relative to `mean(r_i)`.
2. **Without a risk term or constraint, the optimizer prefers no stop.** Any
   stop can only reduce return in a window where it triggers before a recovery;
   in the 16-window calibration sample, buy & hold averaged +57.53% and every
   stop candidate with `k ≤ 7` averaged less.

Results (16 calibration windows, 425-day warmup, `daily_reset=False`, no
rotation, 0 bps slippage):

| Search / candidate | `k` | `offset` | Calibration mean return | Calibration mean excess vs B&H | Mean MDD | Trigger rate |
|---|---:|---:|---:|---:|---:|---:|
| DE, `k∈[3,7]`, offset fixed `0.5` | 6.9108 | 0.50 | +36.62% | **−20.91 pp** | −20.66% | 56% |
| DE, `k∈[3,7]`, `offset∈[0.2,0.8]` | 7.0000 (upper bound) | 0.2000 (lower bound) | +36.33% | **−21.20 pp** | −20.60% | 56% |
| DE, widened `k∈[3,20]`, `offset∈[0.2,0.8]` | 16.1573 | 0.4633 | +57.53% | **0.00 pp** | −23.05% | 0% |
| Fixed `k=12.0`, offset `0.5` | 12.0 | 0.50 | +57.53% | **0.00 pp** | −23.05% | 0% |
| Buy & hold MU (reference) | — | — | +57.53% | 0.00 pp | −23.05% | — |

At `k=6.9108, offset=0.5`, the mean excess is −20.91 pp: only 2 of 16 windows
beat buy & hold, 7 matched it by never triggering, and 7 triggered and
underperformed (worst excess −156.24 pp in the Mar–May 2026 window when the
stop exited before a +135% buy-and-hold run). In the calibration sample, `k≥12`
never triggered and was exactly buy-and-hold. With widened bounds the optimizer
therefore chose `k≈16.16`, i.e. **effectively no stop-loss**.

Validation and OOS behavior of the pure-excess candidates:

| Candidate | Validation 2026-07-01→09-30 | OOS 2026-10-01→12-29 |
|---|---|---|
| `k=6.9108, offset=0.5` | +3.31% (not triggered; same as B&H) | **−17.61%** vs B&H −35.14% (+17.53 pp); trigger 10-15, exit 10-16 @ $904.75; MDD −17.61% |
| `k=7.0, offset=0.2` | +3.31% (not triggered; same as B&H) | −21.39% (+13.75 pp); exit 10-15 @ $863.27 |
| `k=16.1573, offset=0.4633` (wide optimizer winner) | +3.31% (not triggered; same as B&H) | **−42.59%** vs B&H −35.14% (−7.45 pp); trigger 11-25, exit 11-27 @ $630.50; MDD −45.83% |
| Default `k=5.0, offset=0.5` | +3.31% (not triggered) | −14.94% (+20.20 pp); exit 10-13 @ $934.07; MDD −14.94% |

Key lesson: the pure excess-return objective is simple and valid, but it makes
the stop-loss question collapse to “do not use a stop” because the calibration
sample is dominated by bull windows. The wide “optimal” candidate also
triggered late in the OOS crash and did worse than buy & hold (−42.59% vs
−35.14%), while tighter stops protected more (−17.61% and −14.94%). If a
stop-loss must remain part of the design, the objective likely needs either a
pre-registered constraint/risk budget (so the optimizer cannot select a
never-triggering stop) or a return objective combined with a mandatory
protection check; pure excess return alone cannot distinguish a useful
stop-loss from no stop-loss in this sample.

## Calibration window correction: daily rolling 3-month windows (311 windows)

The calibration window was corrected to roll **one trading session at a time**:
for every session `s` in calibration, create a 3-month window ending on the last
session on or before `s + 3 calendar months`, subject to the window ending on or
before 2026-06-30. This gives **311 calibration windows** instead of 16:

- First window: 2025-01-02 → 2025-04-02
- Last window: 2026-03-31 → 2026-06-30
- Sessions per window: min 61, mean 63.5, max 66
- Adjacent windows overlap almost entirely; they smooth the objective across
  entry dates but are highly correlated, so effective independent sample size
  is much smaller than 311.

Re-running the pure excess-return objective
`mean(r_i − BH_i)` (same 0 bps, no rotation, `daily_reset=False`) with
differential evolution:

| Search / candidate | `k` | `offset` | Calibration mean return | Mean excess vs B&H | Mean MDD | Trigger rate |
|---|---:|---:|---:|---:|---:|---:|
| DE, `k∈[3,7]`, offset fixed `0.5` (seed 42) | 6.9095 | 0.500 | +33.64% | **−23.11 pp** | −19.86% | 56.3% |
| DE, `k∈[3,7]`, offset fixed `0.5` (seed 7) | 7.0000 | 0.500 | +32.79% | **−23.96 pp** | ~−20% | ~55% |
| DE, `k∈[3,7]`, `offset∈[0.2,0.8]` (seed 42 / 7) | 7.0000 / 6.9095 | 0.2048 / 0.2002 | +33.28% / +34.00% | **−23.47 / −22.75 pp** | — | — |
| DE, widened `k∈[3,20]`, `offset∈[0.2,0.8]` (4 seeds) | 11.70–11.85 | 0.58–0.80 | **+56.82%** | **+0.069 pp** | −23.10% | 3.2% |
| Fixed `k=12.0`, offset `0.5` | 12.0 | 0.50 | +56.81% | +0.065 pp | −23.10% | 2.9% |
| Fixed `k≥12.5`, offset `0.5` | ≥12.5 | 0.50 | +56.75% | 0.00 pp | −23.05% | 0% |
| Buy & hold MU (311-window average) | — | — | +56.75% | 0.00 pp | — | — |
| Reference default `k=5.0, offset=0.5` | 5.0 | 0.50 | +24.93% | −31.82 pp | −15.28% | 83.6% |

The daily rolling sample confirms the objective issue:

- With `k` capped at `[3,7]`, the optimizer is pushed to the upper boundary
  (`k≈6.91–7.0`); different seeds land on slightly different boundary points
  because fills are discrete, but the result is still **−23 pp** average excess
  versus buy-and-hold.
- With wider bounds, all four seeds converge to the same discrete solution:
  `k≈11.7–11.85`, `offset≈0.58–0.80`, mean excess **+0.069 pp** — essentially
  buy-and-hold. The stop triggers in only 3.2% of windows (10 of 311) and beats
  B&H in 2.9%; the parameter set is a flat plateau, not a well-identified stop.
  At `k≥12.5` the stop never triggers and the strategy equals B&H exactly.
- So the corrected, much larger rolling calibration makes the objective much
  smoother, but the pure excess-return objective still says the best stop is
  effectively **no stop**.

Validation and OOS single-window QC with the daily-rolling calibration
candidates:

| Candidate | Validation 2026-07-01→09-30 | OOS 2026-10-01→12-29 |
|---|---|---|
| `k=6.9095, offset=0.5` | +3.31%, not triggered (= B&H) | −17.61% vs B&H −35.14% (+17.53 pp); exit 2026-10-16 @ $904.75 |
| `k=7.0, offset=0.2` | +3.31%, not triggered (= B&H) | −21.39% (+13.75 pp); exit 2026-10-15 @ $863.27 |
| `k=11.7466, offset=0.6972` (wide winner) | +3.31%, not triggered (= B&H) | **−37.17%** vs B&H −35.14% (**−2.03 pp**); trigger 2026-11-05, exit same day @ $689.96 via intraday limit |
| `k=5.0, offset=0.5` (default) | +3.31%, not triggered (= B&H) | −14.94% (+20.20 pp); exit 2026-10-13 @ $934.07 |
| Buy & hold MU | +3.31%, MDD −28.46% | −35.14%, MDD −45.83% |

The pure-excess calibration winner again failed the OOS QC by a small margin:
it triggered late in the crash and underperformed buy-and-hold, while narrower
stops protected more. The rolling-window correction fixed the calibration
sample construction, but it does not resolve the fundamental tension that a
return-only objective has no reason to value stop-loss protection.

### All-window dominance constraint is infeasible

A further proposed calibration rule was:

\[
r_i(k,\text{offset}) > \text{BH}_i \quad \text{for every calibration window } i
\]

Formally, `min_i (r_i − BH_i) > 0`. On the 311 daily rolling windows this
constraint has **no feasible solution**:

- No candidate beats buy-and-hold in all 311 windows. The maximum number of
  windows beaten is **80 of 311 (~26%)**, achieved around `k≈2.3` (offset
  0.2–0.8); that candidate has mean excess −46.0 pp and worst excess
  −229.9 pp because it triggers early in bull windows and loses heavily versus
  buy & hold. It only wins in about a quarter of windows (mostly falling
  windows).
- The maximum possible `min_i (r_i − BH_i)` is **0.00 pp**, achieved by very
  wide stops that never trigger (`k≥12.1` with offset 0.2, or `k≥12.5` with
  offset 0.5). That strategy equals buy-and-hold in every window (ties, not
  strict beats).
- If the secondary objective is read as `mean_i(r_i) − min_j(BH_j)`, the
  minimum buy-and-hold window return is −39.00%, a constant across candidates,
  so ranking is again identical to maximizing mean strategy return. The
  optimizer returns the same near-no-stop plateau (`k≈11.75–11.8`,
  `offset≈0.4–0.8`): mean return +56.82% vs buy-and-hold +56.75%, mean excess
  +0.07 pp, not dominance in every window.

Structural reason: a long-only stop-loss can only improve on buy-and-hold in
windows where price falls enough after entry; in rising windows it either never
triggers (equal to buy-and-hold, not strictly greater) or triggers early (worse
than buy-and-hold). Requiring strict improvement in every calibration window is
therefore asking the stop-loss to add timing alpha on every 3-month path, which
the current design cannot do.

### 6-month holding variant (calibration only)

The experiment was repeated with a **6-month holding period** on the same
calibration partition (2025-01-01 → 2026-06-30), rolling one trading session at
a time with window end on the last session on or before `start + 6 calendar
months`:

- **250 calibration windows**, first 2025-01-02 → 2025-07-02, last
  2025-12-31 → 2026-06-30; 123–129 sessions per window (mean 126.2).
- Buy-and-hold across these windows was almost uniformly a huge bull run:
  min **−0.03%**, mean **+154.75%**, max **+362.62%** (only 1 negative window).
- Grid scan `k ∈ [0.5, 20]`, `offset ∈ [0.1, 0.8]` plus fine scan near the
  no-trigger boundary (`k∈[11.5,13]`, step 0.01).

Results under the requested rules:

1. **Constraint `r_i > BH_i` for all 250 windows:** infeasible. No candidate
   beats B&H in every window. The maximum number of windows beaten is **1 of
   250** (around `k≈7.0, offset≈0.1`), and that candidate has mean return
   +60.67% vs B&H +154.75% (mean excess −94.08 pp, worst excess −322.85 pp).
2. **Objective `max mean(r_i)` subject to the constraint:** the constrained
   feasible set is empty. Without the constraint, the maximum mean return is
   exactly buy-and-hold +154.75% (mean excess 0.00 pp), achieved by wide stops
   that never trigger (`k≈12.1` at offset 0.1, `k≥16` at offset 0.5). No
   stop-triggering candidate beats buy-and-hold on average over 6-month
   windows.

Validation/OOS note: the previously defined validation (2026-07-01 → 09-30)
and OOS (2026-10-01 → 12-29) partitions are each 3 months and cannot hold a
6-month position; new 6-month validation/OOS windows would be needed before QC.
This 6-month result is calibration-only.

#### Per-window return above cross-window average buy-and-hold

Another proposed constraint on the daily-rolling 6-month sample (250 windows)
was:

\[
r_i(k,\text{offset}) > \overline{\text{BH}} = \frac{1}{250}\sum_j \text{BH}_j
\quad \text{for every window } i
\]

Here `mean(BH) = +154.75%` across the 250 windows. This is **infeasible**:

- No candidate makes all 250 strategy window returns exceed +154.75%.
- The maximum number of windows above +154.75% is **124 of 250**, for
  near-buy-and-hold or wide-stop candidates; 126 of 250 buy-and-hold windows
  are at or below the cross-window average, and a long-only stop-loss cannot
  create +154.75% returns in those windows.
- The best possible worst-window strategy return is **−0.03%** (never-triggering
  wide stop, `k≈12.1, offset≈0.1`), leaving the minimum shortfall to the
  +154.75% threshold at about −154.78 pp.
- Even the weaker reading `mean(r_i) > mean(BH)` is infeasible: the maximum
  average strategy return is +154.75%, equal to buy-and-hold (0.00 pp excess),
  not strictly greater.

#### Weekly rolling 6-month check

Starting on the first trading session of each calendar week and holding 6
calendar months gives **53 calibration windows** (2025-01-02→2025-07-02 through
2025-12-29→2026-06-29; 123–129 sessions each). Buy-and-hold:

- min **+3.54%**, mean **+152.54%**, max **+358.16%**; all 53 windows positive
- 26 windows above the cross-window average +152.54%, 27 at or below it
- Sampling-sensitivity note: proper daily rolling (250 windows, starting every
  session through 2025-12-31) has exactly **1 negative window**:
  2025-01-22 close $109.22 → 2025-07-22 close $109.19 = **−0.03%**. The weekly
  first-session sampling starts that week on 2025-01-21 ($109.34 →
  2025-07-21 $113.21 = +3.54%) and skips the 2025-01-22 start, which is why
  the weekly set has zero negative windows. The next-lowest weekly windows are
  +15.70% (2025-02-18 → 2025-08-18) and +16.57% (2025-02-03 → 2025-08-01).

Grid scan `k ∈ [0.5, 20]`, `offset ∈ [0.1, 0.8]` under the constraint
`r_i > mean_j(BH_j)` for every window `i`:

- **Feasible candidates:** **0**. No strategy window return clears the +152.54%
  threshold in every window.
- Maximum windows above +152.54%: **26 of 53**; best possible worst-window
  strategy return is **+3.54%** (never-triggering wide stop, `k≈12.1,
  offset≈0.1`), leaving a minimum shortfall of about **−149.0 pp**.
- No candidate beats buy-and-hold in even one window (`0 of 53`); max average
  strategy return is **+152.54%**, equal to buy-and-hold (0.00 pp excess).

#### Monthly rolling 6-month check

Replacing daily rolling with monthly rolling (start on the first session of each
month, end on the last session of the sixth calendar month) gives **13
calibration windows** from 2025-01-02→2025-06-30 through
2026-01-02→2026-06-30 (122–128 sessions each). All 13 buy-and-hold window
returns are positive: min **+21.34%**, mean **+151.23%**, max **+303.44%**.

Grid scan `k ∈ [0.5, 20]`, `offset ∈ [0.1, 0.8]`:

- **Windows beaten by any candidate:** **0 of 13** for every `(k, offset)`
  tested. Any stop that triggers reduces the 6-month return below buy-and-hold
  in these windows.
- **Strict all-window dominance:** infeasible; max `min_i(r_i − BH_i)` is
  **0.00 pp**, achieved only by never-triggering wide stops that exactly tie
  buy-and-hold in all 13 windows.
- **`max average(return_i)`:** maximum is buy-and-hold **+151.23%** (mean excess
  0.00 pp); no stop-triggering candidate improves it. For reference,
  `k=5.0, offset=0.5` has mean return +23.54%, mean excess −127.69 pp, and
  underperforms buy-and-hold in every window (worst excess −240.15 pp).

## One-month monthly rolling check (monthly $100,000 entries)

A further variant models a monthly dollar-cost policy: buy `$100,000` of MU at
the beginning of each month and hold for **1 month** (first trading session to
last trading session of the same month), with the stop-loss active inside each
monthly sleeve. Calibration 2025-01-01 → 2026-06-30 gives **18 monthly
windows** (19–23 sessions each).

- Buy-and-hold monthly returns: mean **+14.70%**, min **−18.16%**, max
  **+79.00%**; 13 positive and 5 negative months.
- Constraint `r_i > mean_j(BH_j) = +14.70%` for every month `i`: **infeasible**.
  No tested candidate clears +14.70% in all 18 months.
- Maximum months above +14.70%: **8 of 18** (e.g. `k=4.1, offset=0.1`).
- Unconstrained objective `max average(r_i)`: best grid/fine point
  `k=4.40, offset=0.45` → mean strategy return **+15.15%**, mean excess
  **+0.44 pp** vs buy-and-hold, beating buy-and-hold in 3 of 18 months and
  clearing +14.70% in 8 of 18 months; worst month −16.47%.
- Default `k=5.0, offset=0.5`: mean return +14.25%, mean excess −0.46 pp,
  beats buy-and-hold in 2 of 18 months (2025-07 +2.20 pp, 2026-03 +7.90 pp),
  loses to it in 2 months (2025-04 −5.83 pp, 2025-11 −12.48 pp), and ties it
  in the remaining 14 months (no trigger).

Dollar-cost scaling: with `$100,000` per monthly sleeve, 18 sleeves deploy
`$1.8M` in total. The buy-and-hold average corresponds to about `$264.7k` of
summed monthly profit across sleeves; the best average-return candidate gives
about `$272.6k` (+$8.0k summed across 18 windows), before costs and ignoring
that sleeves are sequential/overlapping in calendar capital use. The strict
per-month dominance condition fails because months such as 2025-04 (−13.35%)
and 2026-03 (−18.16%) are far below the +14.70% cross-month average; a
long-only stop-loss cannot raise those months above the average.

## Fixed `k=6` comparison: 1-month sleeves vs buy-and-hold

Instead of calibrating `k`, the 1-month monthly-rolling comparison was repeated
with `k=6.0`, `limit_offset_sigma=0.5`, `daily_reset=False`, no rotation,
0 bps slippage, and `$100,000` per monthly sleeve. Windows run 2025-01 through
2026-12; December 2026 is partial through 2026-12-29. The 2026 data was already
inspected, so all rows are exploratory.

| Period | n | Stop mean | B&H mean | Excess mean | Stop sum P&L | B&H sum P&L | Stop worst | B&H worst | Mean MDD (stop / B&H) | Triggered | Wins / ties / losses |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Calibration 2025-01..2026-06 | 18 | +13.51% | +14.70% | −1.20 pp | +$243,130 | +$264,650 | −22.82% | −18.16% | −13.13% / −13.63% | 4/18 | 2 / 14 / 2 |
| Validation 2026-07..2026-09 | 3 | +3.21% | +3.21% | 0.00 pp | +$9,620 | +$9,620 | −20.28% | −20.28% | −16.20% / −16.20% | 0/3 | 0 / 3 / 0 |
| OOS 2026-10..2026-12 | 3 | −13.75% | −13.11% | −0.64 pp | −$41,240 | −$39,320 | −19.42% | −19.45% | −19.32% / −23.29% | 2/3 | 1 / 1 / 1 |
| All 24 months | 24 | +8.81% | +9.79% | −0.98 pp | +$211,510 | +$234,950 | −22.82% | −20.28% | −14.29% / −15.16% | 6/24 | 3 / 18 / 3 |

Triggered-month detail (stop vs buy-and-hold):

| Month | Entry | Trigger | Exit | Exit price | Stop return | B&H return | Excess | Note |
|---|---:|---|---|---:|---:|---:|---:|---|
| 2025-04 | 88.74 | 2025-04-04 | 2025-04-04 | 68.49 | −22.82% | −13.35% | −9.47 pp | Intraday limit fill; price later recovered to 76.89 by month-end |
| 2025-07 | 120.89 | 2025-07-22 | 2025-07-22 | 109.18 | −9.69% | −9.73% | +0.04 pp | Near tie |
| 2025-11 | 234.63 | 2025-11-20 | 2025-11-21 | 204.53 | −12.83% | +0.82% | −13.65 pp | Resting limit filled at next open; month recovered to 236.56 |
| 2026-03 | 412.44 | 2026-03-30 | 2026-03-30 | 343.99 | −16.60% | −18.16% | +1.56 pp | Protected into month-end decline |
| 2026-10 | 1098.15 | 2026-10-15 | 2026-10-15 | 888.20 | −19.12% | −19.45% | +0.33 pp | Gap open below limit, rebounded to limit |
| 2026-11 | 833.42 | 2026-11-05 | 2026-11-05 | 671.61 | −19.42% | −17.17% | −2.25 pp | Limit fill below mark-to-market |

Fixed `k=6` reduced average drawdown modestly (calibration mean MDD −13.13%
vs −13.63%; OOS −19.32% vs −23.29%) and slightly reduced losses in some crash
months, but it gave up more return than protection over the full sample: 18 of
24 months were identical to buy-and-hold (no trigger), 3 won, and 3 lost,
leaving mean return 0.98 pp lower and summed P&L about $23.4k lower. The big
losses came from stop-outs that locked in a drawdown before a rebound
(2025-04, 2025-11), rather than from a failure to cap losses.

## Cross-check: NVDA fixed `k=4`, 1-month sleeves vs buy-and-hold

To test whether the MU result is symbol-specific, the same monthly rolling
1-month comparison was run on NVDA with `k=4.0`, `limit_offset_sigma=0.5`,
`daily_reset=False`, no rotation, 0 bps slippage and `$100,000` per sleeve
(2025-01 → 2026-12; December partial through 2026-12-29; exploratory only).

| Period | n | Stop mean | B&H mean | Excess mean | Stop sum P&L | B&H sum P&L | Stop worst | B&H worst | Mean MDD (stop / B&H) | Triggered | Wins / ties / losses |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Calibration 2025-01..2026-06 | 18 | +0.85% | +2.67% | −1.82 pp | +$15,230 | +$47,980 | −14.31% | −14.52% | −7.67% / −9.28% | 14/18 | 4 / 5 / 9 |
| Validation 2026-07..2026-09 | 3 | +0.93% | +4.48% | −3.54 pp | +$2,800 | +$13,430 | −2.11% | +1.62% | −8.79% / −8.79% | 2/3 | 0 / 1 / 2 |
| OOS 2026-10..2026-12 | 3 | −10.61% | −15.54% | +4.93 pp | −$31,820 | −$46,620 | −22.40% | −24.64% | −13.81% / −25.83% | 3/3 | 2 / 0 / 1 |
| All 24 months | 24 | −0.58% | +0.62% | −1.19 pp | −$13,790 | +$14,790 | −22.40% | −24.64% | −8.58% / −11.29% | 19/24 | 6 / 6 / 12 |

NVDA shows the same broad pattern as MU: buy-and-hold beat the stop-loss
overlay on average return across the full sample, while the stop-loss reduced
drawdowns (mean MDD −8.58% vs −11.29%; OOS −13.81% vs −25.83%). The stop won
in the sharp 2026-10 and 2026-11 declines (+6.97 pp and +19.62 pp) but lost in
the 2026-12 whipsaw (−11.79 pp) and in many 2025 uptrend months. So the result
is not MU-only: in strong bull samples a long-only stop gives up more upside
than it saves; its benefit appears mainly in drawdown and crisis windows.

## Two decisions: model developer vs business owner / product manager

### 1) Model developer — calibration + validation → select and freeze

The developer owns model construction and parameter selection:

| Stage | Developer action | Prohibition |
|---|---|---|
| Calibration | Optimize `(k, offset)` on calibration windows only; log trials, objective, constraints | Do not use validation or OOS data; do not change objective after viewing results |
| Validation | Apply the pre-registered selection/QC rule once to the frozen calibration candidate set | Do not re-tune parameters, add candidates after seeing validation, or rerun until it passes |
| Freeze | Record chosen `(k, offset)`, universe, costs, data rules, protocol, decision record | Do not claim go-live authority |

Decision in this example:

- The **mean-Sharpe** candidate (`k≈4.13, offset≈0.76`) **failed validation QC**:
  it triggered on 2026-07-29 and exited at a loss of −23.28% versus buy & hold
  +3.31%. It is rejected and returned to research; validation is not re-used to
  retune it.
- The **mean-Calmar** optimizer hit both bounds (`k=7.0` upper, `offset=0.2`
  lower) and in validation was not triggered (identical to buy & hold +3.31%).
  A boundary solution that behaves like no-stop is a signal to add an explicit
  no-stop/buy-and-hold candidate and/or extend bounds, not evidence that `k=7`
  is a special optimum.
- The **penalized-return** candidate (`k≈4.9710, offset≈0.3954`) **passes
  validation QC**: not triggered, matched buy & hold +3.31%, MDD −28.46%. It is
  practically the same behavior as the default `k=5.0, offset=0.5` on these
  windows because fills are discrete.
- **Freeze for OOS QC:** `k≈4.9710`, `limit_offset_sigma≈0.3954` (or the
  operational default `k=5.0, offset=0.5` if rounded), `daily_reset=False`, no
  rotation, `sigma_window=42`, 3-month holding windows, 0 bps exploratory
  slippage. The frozen choice is evaluated once on OOS and not changed
  afterwards.

### 2) Business owner / product manager — mandate, Gate 2 review, go-live

The business owner/PM does not select parameters and should not inspect OOS
early:

| Stage | PM / owner action |
|---|---|
| Before work (Gate 1 / mandate) | Define objective and risk appetite: drawdown limit, return target, whether a stop-loss overlay is required, allocation tolerance, risk budget; approve the protocol and data split. This ensures the developer optimizes the business objective. |
| After developer freeze + OOS run (Gate 2) | Review frozen-design OOS evidence plus risk assessment, costs/slippage, data-policy compliance (manifests, split, assignment, backup), and robustness. Decision: pass Gate 2 / reject / return to research. Gate 2 is not go-live. |
| Paper trading (Gate 3) | Require forward paper record on new data: duration/sample, metrics, >90% parity, reconciled journal, zero unresolved safety/risk breaches. |
| Go-live (Gate 4) | Explicit owner approval, live safety phrase, small-capital incubation; only after Gates 1–3 pass. |

Decision in this example:

- **For this learning run, no go-live or promotion decision is made.** At the
  time of the run, the pipeline remained `current_stage: research` with risk
  limits and allocation tolerance `pending_approval`; Gate 1 was not evaluated
  and formal Gate-2 evidence does not exist. The pipeline registration was
  subsequently removed in the 2027-01-01 cleanup (decision 0016).
- The PM-facing OOS QC observation is: frozen candidate **−14.94%** versus buy &
  hold **−35.14%**, MDD **−14.94%** versus **−45.83%** in the single
  Oct–Dec 2026 window. The stop-limit reduced loss and drawdown in a sharp
  drawdown window, but the result is still negative, based on one 3-month
  window, and the 2026 slice had already been inspected. It is an illustration
  of stop-loss risk reduction, not proof of a deployable product.
- If this were a formal submission, the PM would treat OOS as **one Gate-2
  input**, not as the sole basis for go-live. Go-live requires Gate 2 pass +
  Gate 3 paper record + Gate 4 explicit owner approval.

## Limitations and lessons

- **Contaminated OOS:** 2026 was inspected earlier for MU in exploratory runs;
  this is not an untouched holdout. A formal Gate-2 test needs a fresh future
  holdout after the design is frozen.
- **One window = one observation:** validation and OOS are each one 3-month
  window. Single-window outcomes are noisy and cannot establish robustness.
- **Overlapping calibration windows:** the 16 monthly-start 3-month windows
  overlap heavily; treat them as 16 path samples, not 16 independent draws.
- **Optimizer precision is not identifiability:** differential evolution on a
  discrete-fill objective lands on plateaus and boundaries; report parameter
  stability and compare against no-stop/buy-and-hold explicitly.
- **No re-entry:** the module buys once per window and stays in cash after a
  stop until the window ends. In bull windows this sacrifices return; the
  stop-loss case is primarily a risk/drawdown overlay.
- **Costs incomplete:** 0 bps slippage, no commission/spread model, no slippage
  sweep; exploratory only.
- **Data-policy gaps:** no saved source/cleaning/normalization/split/assignment
  manifests or backup record; not Gate-2 evidence.
- **Objective choice matters:** raw mean Sharpe selected a candidate that failed
  validation; a return-minus-drawdown objective produced a robust candidate
  close to the default 5-sigma stop. This is why the objective and constraints
  must be pre-registered by the business/owner before fitting.
