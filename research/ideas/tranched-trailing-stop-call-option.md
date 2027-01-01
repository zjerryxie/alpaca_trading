# Idea: Volatility Premium, Tranching, Delta-Hedged Trailing Stops, and Regime Adjustment

Status: **staging — exploratory Delta-stop prototype implemented; not paper/live**  
Created: 2026-12-31  
Updated: 2026-12-31 — added Black-Scholes-style Delta-hedged partial exposure section,
implemented `research/strategies/delta_stop_moc.py`, ran exploratory MU/NVDA
calibration + first validation trials, and appended the deeper gamma/time/VaR/
diagnostics expansion (section 7)
Target area (if promoted): `research → risk management → stop loss`  
Related: [Two-tier trailing stop](two-tier-trailing-stop.md),
[Volatility-scaled trailing stop-limit](volatility-trailing-stop-limit.md),
[Validation protocol profile](../../docs/profiles/validation-protocol-2026-12-30.md)

> This document records the user-supplied conceptual proposal and an exploratory
> prototype. `research/strategies/delta_stop_moc.py` and
> `tests/test_delta_stop_moc.py` implement/test the Delta-stop MOC proxy; nothing
> is wired into paper trading, execution or an order path. The tranche experiment
> in section 6 remains unimplemented. Tests use the fixed chronological split and
> keep the 2027 OOS locked.

---

## 1. Core idea: `k × sigma` as a "call-option premium" on the next rally

For a long position with running peak `peak_t` and daily volatility `sigma_t`,
a trailing stop at

```text
stop_t = peak_t × (1 − k × sigma_t)
```

can be read as an option-like trade-off:

- The trader gives back up to `k × sigma_t` of peak profit if the position
  stops out; this is the **"premium"** paid to remain exposed.
- In exchange, the trader keeps the right to capture a further rally beyond the
  current peak.
- `k = 0` means cashing out at the peak immediately: zero give-back, but 100%
  opportunity loss if the rally continues.
- `k > 0` means accepting `k` daily standard deviations of give-back to stay in
  the trend.

This is a useful **decision metaphor**: `k` is the price paid in gave-back peak
profit for trend participation. It connects the stop width directly to an
economic preference (avoid drawdown vs capture upside) instead of treating `k`
as an arbitrary magic number.

### Review caveats on the option analogy

The analogy is conceptual, not a true option-pricing model:

- A stock stop has no strike, expiry, no-arbitrage price, implied volatility or
  option Greeks. `k × sigma` is a **risk bandwidth**, not a market premium.
- Gaps can jump through the stop; realized give-back can exceed `k × sigma`.
  With a stop-limit order, the limit may fill below the stop or not fill at all
  after a gap.
- `sigma_t` is usually recomputed daily, so the "premium" changes over time even
  without a new peak; a volatility collapse can tighten the stop and trigger it.
- `k = 0` is not literally executable as a stop at the high in daily bars; the
  peak is only a high, and fills occur at the limit/open rules.

These caveats do not invalidate the idea; they just mean test results must come
from the stop-limit simulator, not option intuition.

---

## 2. Three structural proposals

| Principle | "Art" version | "Science" proposal | Review note |
|---|---|---|---|
| **Asymmetric sizing / partial exits** | One all-or-nothing exit at one `k` | Split the position into tranches: e.g. 50% at tight `k1 = 6`, 50% at wide `k2 = 11` | Genuinely different from a single averaged stop; needs two-tranche accounting and partial order handling. |
| **Regime-adjusted `k`** | Guess fixed `k` for all regimes | Scale `k` by trend strength (price vs 50-day SMA, ADX, etc.) | Sensible direction, but adds parameters and lookahead risk; thresholds must be fixed from prior bars and pre-registered. |
| **Objective utility function** | Tweak `k` until backtest "looks good" | Put drawdown-vs-opportunity preference in a mathematical objective and calibrate `k` | Already aligned with the calibration-only `J(k,w)` solver added on 2026-12-30; needs review of how drawdown is scored. |

### Tranching is not the same as the `w` blend

The current linear-blend rule uses one stop for the whole sleeve:

```text
stop_t = peak_t × (1 − (w × k × ATR_t + (1 − w) × 99% VaR))
```

That blends two **widths** into one exit price. A two-tranche design splits the
**position**:

```text
Tranche 1: q1 shares, stop = peak_t × (1 − k1 × sigma_t)
Tranche 2: q2 shares, stop = peak_t × (1 − k2 × sigma_t)
q1 + q2 = 1
```

Both tranches share the same underlying peak, but they can exit on different
dates. The payoff is the weighted sum of two separately triggered paths:

```text
R_sleeve = q1 × R_stop(k1) + q2 × R_stop(k2)
```

This is a different payoff profile from the one-stop blend and must be simulated
as a two-position/two-order system.

### Example proposal to test later: MU 50/50 `k1 = 6`, `k2 = 11`

The proposal uses MU's failed single-stop calibration as motivation:

- Single tight stop (`k = 6`, `w = 0.6`) beat buy-and-hold in calibration by
  `+2.432 pp` but lost validation by `−31.696 pp`.
- A 50/50 split could lock in part of the peak with `k1 = 6` while letting the
  other half ride with `k2 = 11`.

**Review correction:** `+79.24%` was the mean validation buy-and-hold return
across the five 2026-03..2026-09 sleeves, not a single +79% rally after one
exit. The largest validation miss was the 2026-03 sleeve (`−12.76%` stop vs
`+135.34%` B&H); another miss was 2026-06 (`−19.56%` vs `−7.42%`). A tranched
stop may reduce the damage, but it is not guaranteed to turn validation
positive; the wide tranche can also give back more in a reversal.

---

## 3. Risk/utility objective connection

The automated calibration module
`research/strategies/intraday_blend_objective.py` already implements:

```text
opportunity_s     = max(0, R_BH_s − R_stop_s)
drawdown_excess_s = max(0, |DD_stop_s| − |DD_BH_s|)
J(k,w) = alpha · mean(opportunity_s)
       + beta  · mean(drawdown_excess_s)
       + lambda · regularization
```

with defaults `alpha = 0.6`, `beta = 0.4`, `lambda = 0.01`.

A utility statement such as "value 1% of avoided drawdown 1.5× more than 1% of
missed rally upside" suggests a higher `beta` relative to `alpha`. One issue to
resolve before using that in a tranche study: the current drawdown term penalizes
only **excess drawdown worse than buy-and-hold**; it is zero when the stop
successfully reduces drawdown. If avoiding drawdown should earn utility, the
objective needs an absolute drawdown term or an explicit reward for drawdown
reduction, not just a penalty for excess drawdown. That is a separate design
decision, not changed here.

---

## 4. Operational and research risks to check before implementation

1. **Two-tranche simulation:** track each tranche's shares, entry basis, stop
   trigger, resting limit and exit date. Daily OHLC cannot resolve ordering if
   both tranches trigger on the same day; use conservative fill rules.
2. **Order mechanics:** each tranche needs a separate stop-limit sell order
   (no market orders). Alpaca has no native trailing stop-limit or server-side
   OCA for two stop-limits; the repo must handle caps, journaling, idempotency,
   partial position state and no double-sell race.
3. **Parameter count:** `(k1, k2, q1, regime threshold, alpha, beta, ...)` adds
   many degrees of freedom. Keep the first test small (fixed `q1 = q2 = 50%`,
   pre-registered `k1`, `k2` grid) and respect the validation loop budget.
4. **Validation reuse:** the current fixed validation window has already been
   used for MU's 3 discrete trials and 1 continuous fallback. A new tranched
   design should be a separately logged experiment with a pre-registered rule;
   do not silently reopen MU OOS or tune on the validation window.
5. **Regime filter lookahead:** use prior completed bars only; define whether
   the regime signal updates at close and affects the next session's stop.
6. **Slippage/costs:** test non-zero slippage; partial exits can increase
   turnover and limits fills.
7. **Decision criteria:** pre-register whether a tranched strategy must beat
   buy-and-hold on validation excess and/or improve drawdown; the current
   validation gate rejects non-positive excess.

---

## 5. Delta-hedged trailing stop (Black-Scholes-style smooth exposure)

A further extension replaces the binary stop with a smooth exposure schedule.
The intuition is that a 100%-invested/0%-invested cliff behaves like a
knock-out barrier: near the stop, a tiny additional decline forces a full
liquidation, creating maximum whipsaw regret if price immediately rebounds.
Scaling the position gradually instead is analogous to delta-hedging a
synthetic lookback/barrier exposure.

### 5.1 Conceptual mapping

| Option concept | Trailing-stop analogue | What it controls |
|---|---|---|
| Underlying `S_t` | Current close `close_t` | Current market state |
| Strike `K` | Accumulated peak `peak_t` | High-water mark being protected |
| Implied volatility `sigma` | EWMA daily volatility `sigma_t` | Width of normal noise / "cost of insurance" |
| Time to maturity `tau` | Remaining sleeve horizon | Time left for rally/drawdown |
| Delta `Delta_t ∈ [0,1]` | Target position weight / exposure | Fraction kept in the asset vs cash |

This is an **analogy and a design heuristic**, not a literal option-pricing
model: the strategy has no strike/expiry contract and no true delta/gamma
replication.

### 5.2 Target exposure rule

Measure how many volatility units price has fallen from the running peak:

```text
z_t = (peak_t − close_t) / (peak_t × sigma_t)
```

Map `z_t` to a target exposure using a normal CDF `Phi` (or a simple piecewise
ramp):

```text
Delta_t = 1 − Phi((z_t − k_mid) / k_width)
```

clip to `[0, 1]`, and apply the hard tail gate:

```text
if close_t <= gate_t: Delta_t = 0
```

where `k_mid` is the midpoint pullback (in volatility units), `k_width`
controls how gradual the de-risking ramp is, and `gate_t` is the hard VaR/tail
floor. `sigma_t` must use only completed-bar history.

Example with `k_mid = 8`, `k_width = 2.5`:

| Pullback distance `z_t` | Target `Delta_t` | Interpretation |
|---:|---:|---|
| `0` (at peak) | ~100% | Full upside participation |
| `5.5 sigma` | ~84% | Trim ~16%, bank some profit, stay in trend |
| `8.0 sigma` | 50% | Half in cash, half alive for a rebound |
| `10.5 sigma` | ~16% | Nearly flat before deep drawdown |
| VaR gate hit | 0% | Hard exit |

### 5.3 Two engineering rules for partial Delta stops

1. **Rebalance band / transaction-cost control.** Continuous delta hedging is
   expensive because of spreads and slippage. Only trade when
   `|Delta_target − Delta_current| >= 15%`, or step in clean 25% tranches:
   `100% → 75% → 50% → 25% → 0%`. Orders must remain limit/stop-limit only (no
   market orders); measure turnover and slippage in any test.
2. **Ratchet vs two-way re-leveraging.**
   - **One-way ratchet:** exposure can only step down during a drawdown and
     resets to 100% only on a new peak or the next sleeve. This avoids buying
     back into a dead-cat bounce.
   - **Two-way Delta hedge:** exposure rises again if `close_t` recovers toward
     `peak_t`. This reduces opportunity loss on V-shaped recoveries, but pays
     extra slippage and whipsaws in choppy sideways markets.

### 5.4 Review caveats

- **Not true Black-Scholes.** The normal-CDF mapping is a bounded sigmoid
  heuristic; there is no expiry, theta, gamma hedging or option premium. The
  "Delta" here is simply target position exposure.
- **Gaussian and volatility assumptions.** `Phi` assumes a symmetric normal
  pullback distribution; real returns have fat tails and regime shifts. EWMA
  `sigma_t` changes over time and can tighten exposure even without a new low.
- **Daily discretization and gaps.** Decisions based on daily closes cannot
  reproduce continuous delta hedging; overnight gaps can jump across the ramp,
  and fills/limit orders add slippage or non-fills.
- **Lookahead and fill timing.** If `z_t` uses `close_t`, the execution rule
  must state whether the trade is at that close, next open, or via a limit/stop
  order; do not use the same close for unattainable same-bar execution unless
  explicitly modeled.
- **Parameter proliferation.** `k_mid`, `k_width`, rebalance band, step size,
  gate and ratchet rule add degrees of freedom. Pre-register the grid and keep
  the calibration/validation loop budget honest; a new variant is a new logged
  experiment, not a silent MU OOS retest.
- **Existing MU evidence still stands.** The binary single-stop and automated
  objective runs failed validation; this delta idea is unproven and must be
  separately tested.

### 5.5 Implemented Delta-stop MOC prototype

`research/strategies/delta_stop_moc.py` implements the prototype with:

- `Phi(x) = 0.5 * (1 + erf(x / sqrt(2)))` via the standard library (no `scipy`);
- the existing no-lookahead helpers: prior fixed-window EWMA sigma
  (`window=126`, `span=5`, shifted one session) and prior 6-month 1-month
  historical VaR gate (95% confidence);
- exact risky/cash dollar accounting and slippage on entry, each rebalance and
  final liquidation;
- 25% exposure quantization with a 15% rebalance band;
- one-way ratchet vs two-way re-leveraging modes;
- fail-closed handling for missing sigma and a zero-VaR gate that does not
  create a false entry-price stop;
- summary metrics matching the existing MOC rows plus weight/turnover
  diagnostics, and a daily path helper for inspection.

Pre-registered exploratory grid: `k_mid ∈ {7, 8, 9, 10}`,
`k_width ∈ {1.5, 2.5, 3.5}`, `step_size = 0.25`, `rebalance_band = 0.15`,
`var_confidence = 0.95`, 3-month sleeves, zero slippage. Selection used
calibration mean total return only; the fixed validation window was evaluated
once per mode/security and logged as trial 1 of a new experiment.

| Symbol / mode | Selected `(k_mid, k_width)` | Calibration mean / B&H | Calibration excess | Validation mean / B&H | Validation excess | Validation MDD | Avg weight / turnover |
|---|---:|---:|---:|---:|---:|---:|---:|
| MU ratchet | `(10.0, 2.5)` | +13.275% / +16.164% | −2.889 pp | +46.328% / +79.244% | −32.916 pp | −19.18% | 0.43 / 0.60x |
| MU two-way | `(9.0, 1.5)` | +13.612% / +16.164% | −2.552 pp | +46.328% / +79.244% | −32.916 pp | −19.18% | 0.43 / 0.60x |
| NVDA ratchet | `(10.0, 2.5)` | +10.934% / +14.564% | −3.630 pp | +7.208% / +8.928% | −1.720 pp | −12.50% | 0.71 / 0.64x |
| NVDA two-way | `(10.0, 2.5)` | +10.900% / +14.564% | −3.663 pp | +5.235% / +8.928% | −3.693 pp | −14.77% | 0.78 / 1.44x |

**What the prototype shows:**

- The approach is a coherent risk-scaling heuristic, but it did not beat
  buy-and-hold on return in calibration or validation in these first trials.
  Every calibration grid candidate had negative excess return; the best
  candidates still trailed by 2.6–4.7 pp.
- It did reduce drawdown relative to buy-and-hold in calibration/validation
  (for example MU calibration MDD around −19% to −20% vs B&H −25%; NVDA
  validation MDD −12.5% ratchet vs a lower-return profile). This is a
  risk-return trade-off, not an alpha result.
- The hard VaR gate dominated several sleeves and locked the position flat
  before large rallies. MU 2026-03 exited early at −7.9% vs +135.3% B&H after
  the entry-loss gate fired; the binary stop had the same structural issue.
- Two-way re-levering did not rescue the result and added turnover; for NVDA it
  was worse than the one-way ratchet (`−3.693 pp` vs `−1.720 pp` validation
  excess, turnover 1.44x vs 0.64x).
- The four validation runs are logged as trial 1 of four separate experiments
  in `reports/research/validation_state.json`; no final rejection/promotion
  decision was recorded because the 3-trial loop is not exhausted. The 2027 OOS
  remains locked. Zero-slippage results are exploratory only.

---

## 6. Candidate future experiment (not run)

If this idea is promoted to an exploratory test, the smallest clean version is:

- **Rule:** same linear-blend width with `99% VaR` and prior 10-session EWMA
  ATR, but split each sleeve into two equal tranches:
  - tranche A: tight `k1` (e.g. `6`), fixed `w` or `w1`;
  - tranche B: wide `k2` (e.g. `11`), fixed `w` or `w2`;
  - both share the same running peak; each has its own stop-limit with
    `0.5 × ATR` limit offset; each exits once and never re-enters.
- **Calibration:** 17 fixed sleeves `2024-05 → 2025-11`; small pre-registered
  grid, e.g. `k1 ∈ {5, 6, 7}`, `k2 ∈ {10, 11, 12}`, `k2 > k1`, `q1 = q2 = 0.5`;
  select the best calibration objective (not raw return alone).
- **Validation:** fixed 5 sleeves `2026-03 → 2026-09`; logged as one trial in
  the validation loop.
- **OOS:** 2027 window stays locked until the validations gate passes; reject
  if validation fails instead of moving on.

The tranche experiment remains unimplemented; the Delta-stop MOC prototype in
section 5.5 is the only code added for this proposal.

---

## 7. Deeper theoretical expansion

> Appended 2026-12-31 from the user-supplied expansion. Sections 7.1–7.4
> describe the conceptual model and proposed diagnostics; implementation status
> notes distinguish what is in `delta_stop_moc.py` today from what remains a
> future experiment.

### 7.1 Mathematics of "Gamma bleed" vs convexity capture

To understand why a stepped Delta-stop may outperform a binary stop on high-beta
names such as MU, look at the second derivative of position weight — the
synthetic gamma of the exposure rule:

```text
Gamma_t = ∂Delta_t / ∂close_t
        = 1 / (peak_t · sigma_t · k_width)
          · phi((z_t − k_mid) / k_width)
```

where `phi(·)` is the standard normal probability density function (the bell
curve) and `z_t = (peak_t − close_t) / (peak_t · sigma_t)`.

- **Binary trailing stop (`k_width → 0`):** the CDF transition becomes a step;
  its derivative `phi` collapses to a spike. Exposure is constant everywhere
  except at the stop line, where the sensitivity is effectively infinite. A
  price oscillating across that line creates a 100% round-trip liquidation /
  re-entry risk and misses the subsequent trend.
- **Smooth Delta-stop (`k_width > 0`):** gamma is spread across a bell curve
  centred at `z_t = k_mid`. The strategy sells small tranches into weakness and,
  in two-way mode, buys small tranches back into strength.
- **Volatility tax / gamma bleed:** in two-way mode, selling low on dips and
  buying back higher on rebounds creates a negative-convexity drag in sideways
  chop. Quantizing `Delta_t` into 25% steps plus a rebalance band acts like a
  low-pass filter: it ignores routine daily noise while still responding to
  larger trend reversals.

**Review note:** the formula above is correctly signed for the prototype:
`∂Delta/∂close > 0` because a higher close raises the target exposure. The
"gamma" here is the sensitivity of the *exposure policy*, not the second
derivative of an option price; the Dirac-delta limit is an intuitive
continuous-time argument, not a literal discrete-bar model. Transaction costs,
whipsaw and gap risk still determine whether smoothing helps in practice.

### 7.2 Incorporating time-to-maturity (`tau_t`) for fixed-horizon sleeves

The current prototype uses a static `k_mid` across the whole 3-month sleeve.
In a true fixed-horizon option/lookback setting, remaining time `tau_t` changes
how much room a position has to breathe:

- **Early in sleeve (`tau_t ≈ 63` sessions):** normal volatility can produce a
  6σ–8σ pullback before a multi-month rally resumes; a wider buffer (`k_mid`
  higher) avoids being shaken out in week two.
- **Late in sleeve (`tau_t → 0` sessions):** little time remains to recover from
  a late drawdown, and accumulated sleeve gains matter more; tightening the
  curve protects open profits.

A candidate dynamic rule scales `k_mid` by the square root of remaining sleeve
time:

```text
k_mid(t) = k_base · sqrt(tau_t / T_sleeve)
```

with a floor so the stop does not collapse to zero on the final day, e.g.:

```text
scale_t = max(0.5, sqrt(tau_t / T_sleeve))
k_mid(t) = k_base · scale_t
```

**Implementation status:** not implemented in `delta_stop_moc.py`; the current
prototype uses static `k_mid` and the five-parameter pre-registered grid in
section 5.5. If added, time-decay scaling must be a new logged design/experiment
(not a silent change to the four trial-1 records) and must preserve the
calibration → validation → locked OOS chronology.

### 7.3 How the hard VaR tail gate interacts with the Delta curve

The architecture combines two risk regimes: a continuous Gaussian-style regime
(the Delta curve) and a jump/fat-tail regime (the 1-month VaR gate).

- **Normal volatility regime:** when pullbacks are driven by routine daily
  variance, `sigma_t` expands dynamically, automatically widening the dollar
  distance of each `z_t` step. The Delta curve de-risks smoothly.
- **Gap / regime-shift risk:** because the volatility estimate is shifted by
  one session (`shift(1)`), a sudden overnight gap down — an earnings miss or
  macro shock — occurs before `sigma_t` can react.
- **Why the VaR gate stays binary:** if a single session gaps down `−12%` from
  entry, `z_t` might register only 6σ–7σ and leave the position 50%–75%
  exposed. The fixed 1-month VaR gate acts as an emergency circuit breaker,
  overriding the smooth Delta curve and forcing `Delta_t = 0` when cumulative
  loss breaches the historical 95% tail bound.

**Implementation note:** the prototype uses the existing no-lookahead
`compute_prior_ewma_sigma` helper: a **fixed 126-session window** with `span=5`
decay, shifted one session — not a simple 5-day exponential infinite-history
EWMA. The gate is a fixed loss threshold from the prior 6-month / 1-month
historical 95% VaR, tested on each close, and once triggered it remains flat for
the rest of the sleeve. That absorbing behavior explains why the gate dominated
MU 2026-03 and 2026-06 in the exploratory results.

### 7.4 Diagnostic metrics for backtest comparison

When comparing the binary stop, one-way ratchet and two-way Delta hedge across
calibration and validation sleeves, standard Sharpe ratio alone can hide
execution drag. The proposed diagnostics are:

| Metric | Formula / definition | What it reveals |
|---|---|---|
| **Total sleeve turnover** | `sum_t abs(w_t − w_{t−1})` (plus entry/exit as appropriate) | Slippage drag from two-way re-entry vs one-way ratchet; a binary stop is typically ≤ 2.0x including entry/exit |
| **Up-capture vs down-capture** | `mean(strategy return on up days) / mean(asset return on up days)` and the analogous down-day ratio | Whether scaling down at 5.5σ–8σ cuts downside risk faster than it sacrifices upside recovery |
| **Whipsaw regret** | `return_buy_and_hold − return_strategy` on sleeves ending above `+20%` | How much upside the stop gives up on strong-rally sleeves; directly measures the MU validation failure mode |
| **Time-weighted exposure** | `(1/N) · sum_t w_t` | Average capital utilization; sidelined cash could in principle earn a risk-free yield `r_f` |

**Implementation status:** `research/strategies/compare_delta_stops.py` now
implements the binary-stop baseline with identical dollar accounting, sigma/VaR
gates and slippage, plus all four diagnostics (turnover, up/down capture,
whipsaw regret and time-weighted exposure) over rolling sleeves. The prototype
summary already includes `turnover` (rebalance-only), `total_turnover`
(including initial entry and final liquidation), `avg_weight`, `min_weight`,
`final_weight`, `rebalances`, trigger source and MDD. Risk-free cash yield `r_f`
is **not yet implemented**; when added it must be a pre-registered input rather
than silently fitted.

### 7.5 Candidate next steps (not run)

If this line is promoted, the smallest clean extensions are:

1. Add optional time-decay `k_mid(t)` scaling as a **new** logged experiment.
2. Add an optional risk-free cash yield `r_f` to the cash sleeve and report
   after-cost results with explicit slippage.
3. Extend the comparison to binary stop / one-way ratchet / two-way Delta with
   the four diagnostics above; keep calibration selection separate from the
   single-use validation loop and keep the 2027 OOS locked.

These extensions are documented only; no code, tests, data, protocol or
validation records were changed by section 7.

### 7.6 Diagnostic comparison results (calibration only)

`research/strategies/compare_delta_stops.py` was run on the fixed calibration
window `2024-05-01..2025-11-30` only, using rolling 63-session sleeves stepped
by 21 sessions (16 sleeves), `k_mid = 8`, `k_width = 2.5`, binary `k_stop = 8`,
25% steps, 15% band, 95% VaR gate and 2 bps slippage. This is exploratory
calibration diagnostics, not validation or OOS evidence; 2027 remains locked.

| Symbol / mode | Mean sleeve | B&H | Turnover | Up-capture | Down-capture | Whipsaw regret | Avg exposure |
|---|---:|---:|---:|---:|---:|---:|---:|
| MU Binary Stop | +7.40% | +11.34% | 2.00x | 63.3% | 66.1% | 20.95% | 65.6% |
| MU One-Way Ratchet | +11.87% | +11.34% | 2.27x | 67.7% | 69.1% | 8.83% | 70.0% |
| MU Two-Way Delta | +12.01% | +11.34% | 3.48x | 76.7% | 77.8% | 7.07% | 78.1% |
| NVDA Binary Stop | +10.24% | +11.69% | 2.00x | 63.3% | 68.3% | 7.51% | 67.8% |
| NVDA One-Way Ratchet | +9.39% | +11.69% | 2.41x | 68.3% | 74.6% | 5.06% | 73.0% |
| NVDA Two-Way Delta | +11.37% | +11.69% | 2.77x | 74.8% | 79.3% | 0.41% | 78.2% |

Observations:

- The Delta modes reduced whipsaw regret on strong-rally calibration sleeves
  relative to the binary stop; two-way MU even edged buy-and-hold on mean
  sleeve return in this sample.
- Two-way exposure raised turnover, especially MU (`3.48x` vs `2.00x` binary),
  confirming the gamma-bleed / rebalancing-cost trade-off.
- Up-capture was still below down-capture for every mode in this sample, so the
  hoped-for “cut downside faster than upside” spread did not appear here. The
  improvement is mainly less severe full-exit whipsaw and more time invested,
  not a free convexity edge.
- These are calibration-only diagnostics with a single fixed parameter set; they
  do not clear the validation gate and are not a basis for promotion.
