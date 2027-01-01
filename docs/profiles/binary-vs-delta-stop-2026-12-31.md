# Binary vs Stepped Delta-Hedged Trailing Stop: Theory, Implementation and Diagnostics (2026-12-31)

Status: exploratory research only (not Gate-2 evidence, not a track record, not a
go-live decision)  
Last reviewed: 2026-12-31  
Source files: `research/strategies/delta_stop_moc.py`,
`research/strategies/compare_delta_stops.py`,
`research/strategies/validation_protocol.py`,
`research/strategies/intraday_blend_stop.py`,
`research/strategies/ewma_stop_loss.py`,
`tests/test_delta_stop_moc.py`, `tests/test_compare_delta_stops.py`  
Related: `research/ideas/tranched-trailing-stop-call-option.md`,
`docs/profiles/validation-protocol-2026-12-30.md`

## Executive summary

A traditional trailing stop is a **binary switch**: hold 100% of the position
above the stop line, then liquidate to 0% the moment the line is crossed. The
rule is simple and easy to audit, but it has a sharp cliff at the stop price.
If the asset briefly crosses the line and then rallies, the strategy has paid a
round-trip exit/re-entry cost and missed the recovery. This is the whipsaw or
"barrier gamma" problem.

The **Stepped Delta-Stop** replaces the binary cliff with a smooth target
exposure between 0% and 100%. It measures the pullback from the running closing
peak in volatility units, maps that distance through a normal CDF to a target
Delta, quantizes exposure into 25% steps, and only trades when a rebalance band
is crossed. A hard prior-window VaR gate remains as an emergency circuit breaker
for gap and tail risk.

The key theoretical result is that the smooth curve spreads the stop's
sensitivity — its synthetic gamma — across a band of pullbacks instead of
concentrating it at one line. This is a useful and mathematically coherent risk
map, but it is **an analogy to option Delta hedging, not literal Black-Scholes
replication**. There is no traded strike, expiry, option premium or formal
arbitrage argument.

The prototype is implemented and tested. On calibration-only rolling sleeves,
the Delta modes reduced whipsaw regret and raised average exposure relative to
the binary stop, but they also increased turnover and did not show up-capture
above down-capture. Four first fixed-split validation trials were logged; all
had negative excess return. They remain trial 1 of the validation loop, no
promotion decision was made, and the 2027 OOS stays locked.

## 1. The binary trailing stop

For a long position entered at the first session close of a sleeve:

```text
peak_t   = max(close_entry, ..., close_t)
sigma_t  = prior 126-session EWMA volatility (span=5, shifted one session)
z_t      = (peak_t - close_t) / (peak_t * sigma_t)
trail_t  = peak_t * (1 - k_stop * sigma_t)
var_loss = prior 6-month, 1-month historical VaR loss fraction at sleeve entry
gate_t   = entry_price * (1 - var_loss)
stop_t   = max(trail_t, gate_t)
trigger  = close_t <= stop_t
weight_t = 1 before the first trigger, 0 after the trigger
```

The binary stop is path-dependent and irreversible inside a sleeve: once
stopped, the position stays flat. It can trigger either from the volatility
trailing line or from the fixed VaR gate. The baseline in the diagnostic script
uses the same `sigma_t`, VaR gate, entry/final liquidation costs and per-trade
slippage as the Delta prototype, so the comparison is apples-to-apples.

### 1.1 Why the cliff is fragile

A binary rule has two undesirable local properties:

1. **Discontinuous exposure.** An arbitrarily small additional decline forces a
   100% liquidation. There is no position size between "all in" and "all out".
2. **Concentrated sensitivity.** Near the stop line, the position weight changes
   by the full 100% over an arbitrarily small price move. In the continuous
   limit this is a spike in synthetic gamma, the derivative of position weight
   with respect to price.

The option analogy is that a fully invested position above a stop and a flat
position below it resembles a **knock-out barrier**: the position is "alive"
above the barrier and "knocked out" below it. Near the barrier, tiny price
changes can force a large liquidation. If the price immediately rebounds, the
strategy has sold at the local low and missed the rally.

The practical failure mode is not only the direct loss at the exit. It is the
opportunity cost of being flat during a recovery, plus transaction costs and
the behavioral risk of re-entering late. This is exactly what the exploratory
MU validation sleeves exposed: the binary stop and the hard VaR gate could exit
before large rallies.

## 2. The stepped Delta-hedged trailing stop

The Delta-stop starts from the same running close peak and prior volatility
estimate, but replaces the binary trigger with a continuous target exposure:

```text
z_t       = (peak_t - close_t) / (peak_t * sigma_t)
u_t       = (z_t - k_mid) / k_width
Delta_t   = clip(1 - Phi(u_t), 0, 1)
```

where `Phi` is the standard normal CDF. `k_mid` is the pullback in volatility
units where the target exposure is 50%; `k_width` controls how gradually
exposure decays around that midpoint. A larger `k_width` is a wider, smoother
de-risking band.

The prototype computes `Phi` with the standard library:

```text
Phi(x) = 0.5 * (1 + erf(x / sqrt(2)))
```

No SciPy dependency is required.

### 2.1 Quantization and hysteresis

Trading continuously would create excessive turnover. The prototype uses:

- **25% exposure steps** (`step_size = 0.25`): 100%, 75%, 50%, 25%, 0%.
- **15% rebalance band** (`rebalance_band = 0.15`): only trade when the raw
  target Delta differs from current actual exposure by at least the band.

The band acts as a mechanical low-pass filter: routine daily noise around a
threshold does not churn the position, while a larger trend move still changes
exposure.

### 2.2 One-way ratchet vs two-way Delta hedge

Two modes are implemented:

| Mode | Rule | Intended effect | Main cost |
|---|---|---|---|
| **One-way ratchet** (`allow_reentry=False`) | Target exposure only steps down during a drawdown; resets to 100% only on a new closing peak or next sleeve. The VaR gate never resets. | Avoids buying back into a dead-cat bounce. | Can stay under-invested during a V-shaped recovery that does not make a new peak immediately. |
| **Two-way Delta hedge** (`allow_reentry=True`) | Exposure follows the target Delta curve up and down, subject to the rebalance band. | Re-levers on recoveries and can reduce opportunity loss. | Pays extra slippage and can bleed in sideways chop. |

In the notation of the implementation, "Delta" is simply **target position
exposure**, not an option Greek calculated from a traded option.

### 2.3 Hard VaR tail gate

The Delta curve handles ordinary volatility. A separate hard gate handles gap
and tail risk:

```text
gate_price = entry_price * (1 - var_loss)
if close_t <= gate_price:
    Delta_t = 0 and stay flat for the rest of the sleeve
```

The VaR loss is the historical lower-tail loss of overlapping 1-month returns
from the prior 6 months before sleeve entry (95% confidence in the prototype).
It is fixed at entry and uses only completed bars strictly before the sleeve.
Because the volatility estimate is shifted one session, an overnight gap occurs
before `sigma_t` can react; the hard gate is the emergency circuit breaker.

## 3. Theoretical explanation

### 3.1 `k × sigma` as an option-premium intuition

A trailing stop can be read as paying a premium in **gave-back peak profit** for
the right to remain exposed to a future rally:

- A tight stop (small `k`) gives back little from the peak when it exits, but
  has a high probability of exiting before the trend resumes.
- A wide stop (large `k`) tolerates more normal noise, but gives back more peak
  profit if the trend reverses.
- The product `k * sigma_t` is the width of that give-back band in price terms,
  not a market-traded option premium. It is a risk budget chosen by the
  strategy, not an implied volatility or no-arbitrage price.

For the Delta-stop, `k_mid` plays the role of the central pullback threshold and
`k_width` controls the width of the transition. The economics are the same:
the strategy pays a volatility tolerance to stay in the trend.

### 3.2 Synthetic gamma and the binary limit

Define synthetic gamma as the sensitivity of target exposure to the current
close:

```text
Gamma_t = dDelta_t / dclose_t
        = 1 / (peak_t * sigma_t * k_width)
          * phi((z_t - k_mid) / k_width)
```

where `phi` is the standard normal probability density function.

- **Binary stop (`k_width -> 0`):** the CDF transition becomes a step function;
  its derivative collapses to a spike at the stop line. Exposure is constant
  almost everywhere, but the slope is effectively infinite at the single stop
  price.
- **Smooth Delta-stop (`k_width > 0`):** gamma is spread across a bell curve
  centred at `z_t = k_mid`. The strategy sells small tranches into weakness and,
  in two-way mode, buys small tranches back into strength.

This is the mathematical reason the smooth rule is less fragile: no single
price line carries the entire liquidation decision. The cost is that the
strategy starts de-risking before a binary stop would have triggered, so it may
give up some upside in a shallow pullback that recovers.

**Gamma bleed.** In two-way mode, selling into a dip and buying back higher on
a rebound creates a negative-convexity drag in sideways markets. The 25% steps
and 15% band are not cosmetic; they are the control that keeps this "gamma
bleed" from dominating the benefit of smoothing.

**Caveat.** The formula above is the derivative of the *exposure policy*, not
the second derivative of an option price. The Dirac-delta limit is an intuitive
continuous-time description of a discrete trading rule. It does not by itself
prove that the Delta-stop has positive expected alpha.

### 3.3 Time-to-maturity scaling (not yet implemented)

A natural extension is to make `k_mid` depend on remaining sleeve time `tau_t`.
Early in a 3-month sleeve there is more time for a pullback to recover, so a
wider buffer may be appropriate; late in the sleeve there is less time to
recover and protecting accumulated gains matters more.

A candidate rule is:

```text
scale_t = max(0.5, sqrt(tau_t / T_sleeve))
k_mid(t) = k_base * scale_t
```

The floor prevents the buffer from collapsing to zero on the final day. This
rule is **not implemented** in the current prototype, which uses static
`k_mid`. If added, it should be a new logged design/experiment rather than a
silent change to the existing trial records.

### 3.4 Why this is not literal Black-Scholes

The analogy is useful but should not be overstated:

- There is no option contract, strike, expiry, implied volatility surface or
  no-arbitrage premium. `Delta_t` is a target portfolio weight.
- The normal CDF is a convenient bounded sigmoid. Real return distributions
  have fat tails, skew and regime shifts; a Gaussian map is a heuristic.
- The same-day close signal and close fill is an **optimistic MOC proxy**. Daily
  bars do not contain the closing-auction indicative price or the 3:50 p.m. ET
  MOC order-entry cutoff; real fills can slip or fail.
- Dynamic volatility can tighten or widen the stop without a new price low.
- Discrete 25% steps, bands, VaR gates and daily closes all break the
  continuous-time option analogy.

The sound claim is narrower: the Delta-stop is a coherent, path-dependent risk
scaling rule that smooths the binary cliff and makes the return/drawdown
trade-off explicit. Whether it creates positive risk-adjusted value is an
empirical question.

## 4. Implementation and comparison fairness

The prototype lives in `research/strategies/delta_stop_moc.py`. It:

- uses the existing prior fixed-window EWMA sigma (`window=126`, `span=5`,
  shifted one session);
- uses the existing prior 6-month / 1-month historical VaR helper;
- tracks separate risky and cash dollar balances rather than assuming free
  daily rebalancing;
- charges slippage on initial entry, each rebalance and final liquidation;
- quantizes exposure to 25% steps with a 15% hysteresis band;
- supports one-way ratchet and two-way modes;
- fails closed on missing volatility history;
- avoids a false entry-price stop when the VaR loss is zero.

`research/strategies/compare_delta_stops.py` adds the binary baseline and a
rolling diagnostic harness. The baseline uses the **same** sigma, VaR gate,
dollar accounting, entry/exit slippage and final liquidation convention. This
matters: a naive binary baseline that uses `weight * return` each day and a
different slippage convention can make the comparison look better or worse for
the wrong reason.

Reproducibility:

```text
python -m research.strategies.compare_delta_stops \
  --symbol MU --start 2024-05-01 --end 2025-11-30 --slippage-bps 2.0

python -m pytest tests/test_delta_stop_moc.py \
  tests/test_compare_delta_stops.py -q
```

The full test suite passes with 215 tests at the time of writing.

## 5. Diagnostic metrics and calibration results

### 5.1 Definitions

For each sleeve, using daily observations after day 0:

| Metric | Definition | What it reveals |
|---|---|---|
| **Total sleeve turnover** | Sum of traded notional as a fraction of equity, including entry and final liquidation | Transaction-cost drag; binary is bounded near 2.0x (1x entry + 1x exit) |
| **Up-capture** | Mean strategy daily return on asset-up days / mean asset daily return on asset-up days | How much of the upside the strategy retains |
| **Down-capture** | Mean strategy daily return on asset-down days / mean asset daily return on asset-down days | How much of the downside the strategy absorbs; lower is better |
| **Whipsaw regret** | `max(0, B&H return - strategy return)` on sleeves with B&H return above +20% | Upside lost on strong-rally sleeves because of early exits |
| **Time-weighted exposure** | Mean daily position weight `w_t` | Average capital deployed; `1 - exposure` is cash |

### 5.2 Calibration-only comparison

Parameters: `k_mid=8`, `k_width=2.5`, binary `k_stop=8`, 25% steps, 15% band,
95% VaR gate, 2 bps slippage. Window: `2024-05-01..2025-11-30` only, rolling
63-session sleeves stepped by 21 sessions (16 sleeves). This is **calibration
only**; the fixed validation window and locked 2027 OOS were not used.

| Symbol / mode | Mean sleeve | B&H | Turnover | Up-capture | Down-capture | Whipsaw regret | Avg exposure |
|---|---:|---:|---:|---:|---:|---:|---:|
| MU Binary Stop | +7.40% | +11.34% | 2.00x | 63.3% | 66.1% | 20.95% | 65.6% |
| MU One-Way Ratchet | +11.87% | +11.34% | 2.27x | 67.7% | 69.1% | 8.83% | 70.0% |
| MU Two-Way Delta | +12.01% | +11.34% | 3.48x | 76.7% | 77.8% | 7.07% | 78.1% |
| NVDA Binary Stop | +10.24% | +11.69% | 2.00x | 63.3% | 68.3% | 7.51% | 67.8% |
| NVDA One-Way Ratchet | +9.39% | +11.69% | 2.41x | 68.3% | 74.6% | 5.06% | 73.0% |
| NVDA Two-Way Delta | +11.37% | +11.69% | 2.77x | 74.8% | 79.3% | 0.41% | 78.2% |

### 5.3 Interpretation

The Delta modes clearly reduced whipsaw regret relative to the binary stop in
this calibration sample. Two-way Delta raised average exposure and turnover,
and for MU it edged buy-and-hold on mean sleeve return; for NVDA it was close
to buy-and-hold but still below on this sample.

However, the hoped-for "positive convexity" signature did not appear cleanly:
up-capture was below down-capture for every mode, meaning the strategy did not
cut downside risk faster than it gave up upside in this sample. The main effect
was less severe full-exit whipsaw and more time invested, not a free alpha
edge. Transaction costs matter, especially for two-way mode.

### 5.4 Validation status

The fixed-split validation loop is separate from the calibration diagnostics
above. Four first validation trials were logged for Delta-stop experiments:

| Experiment (trial 1) | Validation excess vs B&H |
|---|---:|
| MU one-way ratchet | −32.916 pp |
| MU two-way Delta | −32.916 pp |
| NVDA one-way ratchet | −1.720 pp |
| NVDA two-way Delta | −3.693 pp |

These were trial 1 of a new 3-trial loop, not final rejections, and no
promotion decision was recorded. The 2027 OOS remains locked. The large MU loss
was driven mainly by the hard VaR gate exiting in 2026-03 before a very large
rally, not by the smooth part of the Delta curve.

## 6. Current verdict and next steps

**Verdict:** the Stepped Delta-Stop is theoretically coherent as a smoother
risk-scaling overlay and is implemented cleanly enough to test. It is not
literal Black-Scholes, and the calibration diagnostics do not establish an
alpha edge. It trades some upside for less binary whipsaw; the right choice
depends on whether the objective values drawdown and path smoothness enough to
pay the opportunity cost.

Next disciplined steps, if this line is continued:

1. Run the remaining validation-loop trials deliberately and log each one;
   keep the 2027 OOS locked.
2. Test the time-decay `k_mid(t)` extension as a new pre-registered design.
3. Add optional risk-free cash yield `r_f` and report after-cost results with
   explicit slippage assumptions.
4. Compare against a drawdown-aware objective, since a pure return/excess gate
   will always penalize de-risking in strong bull samples.
5. Do not wire any of this into paper or live execution before the stage gates
   and paper-trading requirements are satisfied.

## 7. Deeper theoretical expansion

This section expands on the theory in section 3. It separates the conceptual
option analogy from the exact rules implemented in `delta_stop_moc.py`.

### 7.1 Mathematics of "Gamma Bleed" vs. Convexity Capture

To understand why a stepped Delta-stop can behave differently from a binary stop
on high-beta names such as MU, look at the sensitivity of position weight with
respect to the close — **synthetic gamma**:

```text
Gamma_t = dDelta_t / dclose_t
        = 1 / (peak_t * sigma_t * k_width)
          * phi((z_t - k_mid) / k_width)
```

where `phi(·)` is the standard normal probability density function (the bell
curve).

- **Binary trailing stop (`k_width -> 0`):** `phi(·)` becomes a Dirac-delta
  spike. Synthetic gamma is zero everywhere except at the exact stop line,
  where it is effectively infinite. If price oscillates across that single line
  twice, the strategy can suffer a 100% round-trip liquidation/re-entry cost and
  miss the subsequent trend.
- **Smooth Delta-stop (`k_width > 0`):** synthetic gamma is spread across a bell
  curve centred at `z_t = k_mid`. The strategy sells small tranches into
  weakness and, in two-way mode, buys small tranches back into strength.
- **The "volatility tax" — why rebalance bands matter:** in two-way mode,
  buying on rebounds and selling on dips creates negative convexity ("gamma
  bleed") during sideways chop. Quantizing `Delta_t` into 25% steps and using a
  15% rebalance band acts as a mechanical low-pass filter: it ignores routine
  daily noise while still responding to larger trend reversals.

**Caveat:** `Gamma_t` is the derivative of the *exposure policy*, not the
second derivative of an option price. The Dirac-delta limit is an intuitive
continuous-time description of a discrete trading rule; it does not by itself
imply positive expected alpha.

### 7.2 Incorporating Time-to-Maturity (`tau_t`) for Fixed-Horizon Sleeves

The current prototype uses a static `k_mid` across the entire 3-month sleeve.
In a fixed-horizon lookback/option setting, however, remaining time `tau_t`
changes how much room a position needs to breathe:

- **Early in the sleeve (`tau_t ≈ 63` sessions):** normal volatility can produce
  a 6σ–8σ pullback before a multi-month rally resumes. A wider buffer (`k_mid`
  higher) avoids being shaken out in week two.
- **Late in the sleeve (`tau_t -> 0` sessions):** little time remains to recover
  from a late drawdown, and accumulated sleeve gains matter more. Tightening the
  curve as `tau_t` shrinks protects open profits.

A candidate dynamic rule scales `k_mid` by the square root of remaining sleeve
time, with a floor so the buffer does not collapse on the final day:

```text
scale_t   = max(0.5, sqrt(tau_t / T_sleeve))
k_mid(t)  = k_base * scale_t
```

**Implementation status:** not implemented in `delta_stop_moc.py`; the current
prototype uses static `k_mid`. If added, it must be logged as a new
pre-registered design/experiment rather than silently changing the existing
trial records.

### 7.3 How the Hard VaR Tail Gate Interacts with the Delta Curve

The architecture combines two distinct risk regimes: a continuous
Gaussian-style regime (the Delta curve) and a jump/fat-tail regime (the
1-month VaR gate).

- **Normal volatility regime:** when pullbacks are driven by routine daily
  variance, `sigma_t` expands dynamically, automatically widening the dollar
  distance of each `z_t` step. The Delta curve de-risks smoothly.
- **Gap / regime-shift risk:** because `compute_prior_ewma_sigma` is shifted by
  one session (`shift(1)`), a sudden overnight gap down — an earnings miss or
  macro shock — occurs before `sigma_t` can react.
- **Why the VaR gate stays binary:** if a single session gaps down -12% from
  entry, `z_t` might register only 6σ–7σ and leave the position 50%–75%
  exposed. The fixed 1-month VaR gate acts as an emergency circuit breaker,
  overriding the smooth Delta curve and forcing `Delta_t = 0` once cumulative
  loss breaches the historical 95% tail bound; it stays flat for the rest of
  the sleeve.

**Implementation note:** the prototype uses the prior **fixed 126-session
window with `span=5`**, shifted one session — not a simple infinite-history
5-day EWMA. The gate is fixed at sleeve entry from the prior 6-month / 1-month
historical 95% VaR loss and uses only completed bars strictly before the
sleeve.

### 7.4 Diagnostic Metrics for Backtest Comparison

When comparing the binary stop, one-way ratchet and two-way Delta hedge across
calibration and validation sleeves, standard Sharpe ratio alone can hide
execution drag. Track these four metrics side by side:

| Metric | Formula / definition | What it reveals |
|---|---|---|
| **Total sleeve turnover** | `sum_t abs(w_t - w_{t-1})`, including entry and final liquidation in `total_turnover` | Slippage drag added by two-way re-entry versus one-way ratchet; the binary baseline is bounded near 2.0x (1x entry + 1x exit) |
| **Up-capture vs. down-capture** | `mean(strategy return on up days) / mean(asset return on up days)` and the analogous down-day ratio | Whether scaling down at 5.5σ–8σ cuts downside risk faster than it sacrifices upside recovery |
| **Whipsaw regret** | `max(0, Buy&Hold return − strategy return)` on sleeves ending above +20% | How much upside the stop gives up on strong-rally sleeves; directly measures the MU-style validation failure mode |
| **Time-weighted exposure** | `(1/N) * sum_t w_t` | Average capital utilization; freed cash could in principle earn risk-free yield `r_f` while sidelined |

**Implementation status:** `research/strategies/compare_delta_stops.py`
implements all four diagnostics and the fair binary baseline. The prototype
reports `turnover` (rebalance-only) and `total_turnover` (including entry and
final liquidation). Risk-free cash yield `r_f` is **not yet implemented** and,
if added, must be a pre-registered input rather than silently fitted. The
calibration-only results are in section 5.2; they are not validation or OOS
evidence.

## Appendix: file map

| File | Role |
|---|---|
| `research/strategies/delta_stop_moc.py` | Delta-stop MOC prototype, path/summary APIs |
| `research/strategies/compare_delta_stops.py` | Binary baseline, rolling diagnostics, CSV loader/CLI |
| `tests/test_delta_stop_moc.py` | Accounting, hysteresis, ratchet/two-way, VaR gate tests |
| `tests/test_compare_delta_stops.py` | Binary fairness, diagnostic metrics, rolling harness tests |
| `research/ideas/tranched-trailing-stop-call-option.md` | Design notes and theoretical expansion |
| `docs/profiles/validation-protocol-2026-12-30.md` | Chronological split, loop budget, OOS lock rules |
