# Idea: Single-Asset Mean Reversion with Volatility Bands (SPY Pilot)

Status: **research staging — idea note only**. The `mean_reversion` family
(#2) and `spy_mean_reversion` pipeline are registered at research stage with
lifecycle `active`; Gate 1 has not been evaluated and no backtest evidence or
trading result is claimed here.  
Last reviewed: 2027-01-01  
Scope: one liquid, unleveraged ETF; proposed pilot symbol **SPY**

## Question

Does a simple, pre-registered price-to-mean reversion rule produce a
risk-adjusted improvement over buy-and-hold SPY after realistic costs, and is
the result concentrated in identifiable mean-reverting periods?

## Scope decision: one ETF first, not one stock

Start with **SPY** as a single-asset research pilot:

- broad-market, highly liquid, unleveraged, and already a shared benchmark;
- avoids single-company earnings, gap, delisting and news-driven risk;
- fits the existing long-only `PortfolioStrategy` contract (weights are
  non-negative and sum to at most one);
- a one-stock pilot, especially MU alone, would be a single-name bet rather
  than a mean-reversion study. The shared `Stock_universe` currently contains
  only MU.

This pilot is not a claim that broad indices are the best mean-reversion
habitat. After a clean single-asset study, the hypothesis can be extended to a
diversified ETF or liquid-stock portfolio. A long-only SPY timing strategy will
have market beta and must be compared with buy-and-hold SPY, not just cash.

## Terminology

This is a **mean-reversion** hypothesis. It is not the same family as
**volatility harvesting**. Volatility is used only to scale the band width here.
Volatility-premium harvesting (for example short options) and
rebalancing-based volatility pumping have different instruments, convexity,
margin and data requirements. Decision 0010 previously separated
`mean_reversion` (#2) from `volatility_harvesting` (#3); both were removed from
the current focused strategy universe. This pilot restores only
`mean_reversion` as #2 by decision 0018; owner approval is recorded, and no gate
is passed by that taxonomy registration.

## Regime identification is separate from the trigger

RSI and Bollinger Bands identify a stretched price relative to a recent
reference. They do **not** prove that price is in a mean-reverting regime.
RSI above/below a threshold is not the definition of a regime; it is one
overbought/oversold oscillator. RSI can remain extreme throughout a trend.

Treat the regime question as a diagnostic layer and pre-register one practical
definition for each candidate trial. Possible diagnostics:

| Diagnostic | Typical mean-reversion reading | Use |
|---|---|---|
| ADX(14) | below about 20 (weak trend) | simple range/trend state filter |
| Rolling Hurst exponent | below 0.5 | anti-persistent return diagnostics |
| Variance ratio | below 1 | mean-reversion/anti-persistence diagnostic |
| Lag-1 return autocorrelation | negative | short-horizon reversal evidence |
| Augmented Dickey-Fuller (ADF) on detrended spread or rolling z-score | stationary residual | statistical mean-reversion check |
| First-order autoregressive (AR(1)) half-life of the spread/residual | roughly 2–10 trading days | horizon feasibility |
| Realized volatility / Bollinger width | stable, not an expansion spike | avoid treating a volatility event as a range |

These tests are noisy and unstable on short windows. Price itself is generally
non-stationary, so do not run an ADF test on raw price and treat it as proof of
mean reversion. A rolling mean is not a guaranteed future target.

For a long-only pilot there is an additional, separate question: should dips be
bought only in a long-term uptrend (for example close above the 200-day SMA)?
That is a trend-pullback hypothesis, not a pure mean-reversion regime. Test it
as a deliberately separate variant rather than mixing it into the baseline.

## Signal candidates

**Bollinger Bands / rolling z-score are the primary candidate** because they
directly express distance from the rolling mean in volatility units:

```text
mean_t   = SMA(close, n)
sigma_t  = rolling population standard deviation of close, n
z_t      = (close_t - mean_t) / sigma_t
lower_t  = mean_t - k * sigma_t
upper_t  = mean_t + k * sigma_t
```

Illustrative starting convention: `n = 20`, `k = 2.0`. These are candidate
parameters, not optimized values.

RSI is a possible confirmation or alternative, not a mandatory second
indicator:

- conventional swing thresholds: RSI(14) below 30 = oversold, above 70 =
  overbought;
- short-horizon convention: RSI(2) below 10 = oversold, above 90 = overbought;
- RSI can lag or remain extreme in a strong trend.

Start with the band signal alone and test an RSI confirmation as a separate
pre-registered variant. Do not stack RSI, ADX, Hurst and multiple filters
without counting the trials.

## Baseline rule (candidate, not calibrated)

For a long-only single-asset system:

| Element | Candidate baseline |
|---|---|
| Asset | SPY, one share sleeve, no leverage |
| Signal frequency | daily close; orders next session |
| Reference mean | 20-day SMA |
| Band | mean ± 2 rolling standard deviations |
| Regime filter | none in the baseline; optional ADX(14) < 20 variant |
| Long entry | close below the lower band (or z-score below −2) |
| Confirmation variant | wait for a close back above the lower band or RSI(14) < 30 then recovering |
| First target | close returns to the middle band (the rolling mean) |
| Time stop | exit after a fixed number of trading days if the mean is not reached |
| Risk stop | exit below a pre-registered ATR- or band-based stop |
| Position | at most 100% capital; no leverage; no averaging down |

For a future long-short variant the symmetric rule would be: short when price
is above the upper band and cover at the mean. That requires an approved
short-sale/borrow and execution design and is out of scope for the first
long-only pilot.

The phrase “sell above the upper band” is therefore not actionable for this
long-only stack as an opening short. It means exit or reduce an existing long
position; only buying below the lower band opens exposure.

## Risk management

- **Stop loss:** define it before entry using ATR or band width; use only
  conservative gap-through assumptions for daily bars.
- **Position sizing:** size the single position so that a stop or gap loss does
  not exceed the approved per-trade risk budget. A full 100% position with a
  wide stop may be inappropriate even without leverage.
- **Time stop:** mean reversion that does not occur is a failed hypothesis; do
  not hold indefinitely waiting for the mean.
- **No averaging down:** add no capital to a losing position.
- **No shorting or leverage in the pilot:** the current portfolio contract and
  paper stack are long-only.
- **Regime and volatility controls:** avoid entries during a volatility
  explosion or an established downtrend; test filters as separate trials.
- **Gap risk:** daily OHLC cannot resolve intrabar stop/target order; use a
  conservative fill rule and assume gaps can skip a stop. No market orders.
- **Execution:** limit or marketable-limit orders only; account for spread,
  commissions, slippage and missed fills.
- **Benchmark risk:** measure beta and compare with SPY buy-and-hold. A
  long-only timing overlay earns no special credit for bull-market beta.

## Data and evidence status

The current local SPY cache is too short for this study: **287 bars,
2025-10-29 through 2026-12-18**. It does not cover the 2020 COVID or 2022 bear
periods and cannot support a reliable rolling Hurst/Ornstein-Uhlenbeck (OU)/
variance-ratio study or an untouched multi-regime holdout. Backfill from an
approved source before drawing any conclusion.

The eventual Gate 1 package needs the data-policy lifecycle record (source,
raw snapshot, cleaning, normalization), chronological calibration / validation
 / out-of-sample split with purge/embargo, assignment IDs, backup and storage
 manifests. Current cached exploratory data and a parameter grid on it are not
Gate 2 evidence.

## Research sequence

1. Owner approval is recorded in decision 0018; the `mean_reversion` family and
   `spy_mean_reversion` pipeline are registered at research stage, active,
   with Gate 1 unevaluated.
2. Backfill SPY from an approved source and record the data manifests and
   splits. Do not inspect the reserved OOS window.
3. Run IS-only diagnostics on the baseline and a small, pre-registered set of
   variants (band-only; RSI confirmation; ADX regime filter; 200-day trend
   filter). Record every trial.
4. Pre-register the calibration protocol, trial count, multiple-testing
   adjustment and untouched OOS window.
5. Only after Gate 1, run formal IS calibration and the frozen OOS evaluation.

## Prior art in this repo

`research/strategies/adaptive_trading/` contains an unregistered research
prototype with `price < mean - 2σ => overweight` and
`price > mean + 2σ => underweight`, plus a separate trend/RSI sleeve. It is
useful reference code, not evidence or a registered family, and a prior review
found weak results. Do not inherit its parameters or results into this idea.

## Open decisions before implementation

- Confirm SPY as the single pilot asset versus another preselected ETF.
- Choose the baseline trigger: Bollinger/z-score only, RSI only, or bands with
  RSI confirmation.
- Choose whether the baseline has a regime filter at all; if so, which one.
- Fix the exit rule, stop definition, holding-period cap and position size.
- Agree the trial protocol and reserved OOS dates before any backtest.
