# ETF MOC EWMA-Volatility + Calibrated 1-Month VaR Stop Strategy (2026-12-30)

Status: exploratory research only (not Gate-2 evidence, not a track record, not
a go-live decision)  
Last reviewed: 2026-12-30  
Source files: `research/strategies/ewma_stop_loss_moc.py`,
`research/strategies/ewma_stop_loss_moc_random_split.py`,
`research/strategies/ewma_stop_loss_moc_purged_wf.py`,
`research/strategies/ewma_stop_loss_moc_single_stock.py`,
`research/strategies/ewma_stop_loss.py`, `backtest/buy_with_stop_loss.py`,
`core/universes/ETF_universe.json`  
Related: [ETF EWMA-ATR stop-loss experiment](etf-ewma-atr-var-stop-loss-2026-12-30.md),
[Buy-with-stop-loss profile](buy-with-stop-loss.md)

This document records the **close-based MOC variant** of the ETF stop-loss
experiment. It is a separate research prototype: the existing intraday
stop-limit simulator and its ATR-based results are not changed. The MOC variant
uses only closing prices for both risk measures and evaluates the stop at the
session close, with a same-day close fill as an optimistic market-on-close
(MOC) proxy.

## Design rationale

This variant is intended for a non-intraday, quarterly investor who cares about
end-of-day risk rather than temporary intraday drawdowns:

| Design choice | Why it is used | What it means in practice |
|---|---|---|
| **Close-based trigger and peak** | A daily-low stop can exit on an intraday wick that reverses by the close. A close-based rule ignores intraday noise. | The trailing peak is the running maximum of daily closes; the stop is evaluated against the official session close only. |
| **EWMA close-to-close volatility** | Intraday range is not part of the investment horizon. The trailing width should adapt to recent close-to-close volatility instead. | `sigma_t` is the EWMA standard deviation of daily log returns over the prior 126 sessions (~6 months), `span=5`, shifted one session for no lookahead. |
| **1-month VaR tail gate** | A 1-month horizon matches the quarterly holding period better than 1-day or 6-month VaR, and VaR is reserved for the structural tail gate, not the trailing width. | Historical lower-tail loss of overlapping 1-month returns from the latest prior 6 months of closes, fixed at sleeve entry and floored at 0% loss. |
| **OR combination** | Either the adaptive trailing stop or the entry-loss gate may end the sleeve. | `stop = max(trail, gate)`; the stop is triggered when `close <= stop`. |
| **MOC execution proxy** | Passive/institutional investors often execute at the closing auction instead of using intraday stop orders. | Exit is filled at the same session close when the close-based stop triggers. This is an optimistic proxy because daily bars do not contain closing-auction indicative data or the 3:50 p.m. ET order cutoff. |

## Strategy specification

For each ETF, open a **$100,000 3-month sleeve** at the first session close of
each monthly start date and hold for three calendar months unless stopped.

```text
r_t       = ln(close_t / close_{t-1})
sigma_t   = EWMA std of r over the prior 126 sessions, span=5, shifted 1 session
peak_t    = max(close_entry, ..., close_t)          # accumulated close peak
trail_t   = peak_t × (1 - k × sigma_t)
var_loss  = 99.x% historical lower-tail loss of overlapping 1-month returns
            from the latest prior 6 months of closes before sleeve entry
gate_t    = entry_price × (1 - var_loss)            # var_loss is a percent/fraction
stop_t    = max(trail_t, gate_t)                    # OR: either risk can trigger
trigger_t = close_t <= stop_t
exit_fill = close_t                                 # optimistic MOC close proxy
```

- **No ATR:** the MOC prototype uses close-to-close EWMA volatility, not daily
  high-low range.
- **No intraday trigger:** high/low/open are not used for the stop decision.
- **Peak:** running maximum of closing prices since sleeve entry; peak resets
  for every monthly sleeve. No rotation and no re-entry after exit.
- **No lookahead in signals:** VaR uses only completed closes strictly before
  entry; EWMA volatility is shifted one session.
- **Benchmark:** buy-and-hold the same ETF over the same 3-month window.
- **Costs:** zero slippage/commission in the baseline run; a 0/2/5/10 bps
  entry-and-exit slippage sweep is reported in the purged walk-forward section.
- **Universe:** 32 ETFs in `core/universes/ETF_universe.json`, Alpaca IEX
  daily bars through 2026-12-29. `CHPX` is excluded because it listed
  2025-10-06 and has no calibration history; 31 ETFs qualify.

## Calibration grid and selection rule

For each ETF, evaluate all **20 combinations**:

- VaR confidence: **95%, 97.5%, 99.7%, 99.9%**
- `k`: **7, 8, 9, 10, 11**
- VaR horizon: **1 month**; lookback: **prior 6 months**; method: historical
- EWMA volatility: **prior 126 sessions, span 5**; OR gate; 3-month hold

Selection rule:

1. Across the monthly-start 3-month sleeves in calibration
   (`2025-01-01 → 2026-06-30`), compute mean sleeve total return for each
   candidate.
2. Select the `(VaR confidence, k)` with the **highest mean calibration return**
   per ETF. Because buy-and-hold is identical across candidates for a given
   sleeve, this is also the highest mean excess return.
3. Tie-break by lowest `k`, then lowest VaR confidence.
4. Freeze the selected combination and apply it to validation and OOS without
   changes.

**Selected parameter distribution across the 31 qualifying ETFs:**

| VaR confidence | ETFs selected |
|---|---:|
| 95% | 20 |
| 97.5% | 4 |
| 99.7% | 6 |
| 99.9% | 1 |

| k | ETFs selected |
|---:|---:|
| 7 | 8 |
| 8 | 4 |
| 9 | 5 |
| 10 | 6 |
| 11 | 8 |

Calibration includes **492 sleeves**: `BAI` contributes 12 sleeves because it
lacks enough early history for the 126-session volatility window, and the other
30 qualifying ETFs contribute 16 each. `CHPX` has no calibration sleeves.

## Results: 31 qualifying ETFs

| Partition | Sleeves | Stop mean | B&H mean | Excess | Sum P&L diff | Triggers | VaR / EWMA trail | ETFs beat / tie / lose | Mean MDD stop / B&H | Avg VaR gate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Calibration (selected) | 492 | +5.18% | +9.06% | **−3.88 pp** | −$1,908,562 | 57.5% (283) | 165 / 118 | **6 / 0 / 25** | −8.21% / −12.15% | 8.85% |
| Validation Q3 2026 | 31 | −2.07% | +1.14% | **−3.21 pp** | −$99,515 | 80.6% (25) | 11 / 14 | **11 / 7 / 13** | −8.47% / −13.22% | 10.17% |
| **OOS Q4 2026** | **31** | **−5.22%** | **−8.10%** | **+2.88 pp** | **+$89,194** | **90.3% (28)** | **10 / 18** | **17 / 3 / 11** | **−11.56% / −22.68%** | **10.48%** |

Ties are excess within ±0.01 pp. The selected calibration itself still
underperforms buy-and-hold on average; the point of calibration is to choose
the best candidate per ETF, not to guarantee outperformance in-sample.

**Bottom line:** on the exploratory OOS window, **17 of 31 ETFs beat
buy-and-hold, 3 tied, and 11 lost**.

## OOS ETF detail

### Beat buy-and-hold — 17 ETFs

| ETF | Excess vs B&H |
|---|---:|
| TECL | +36.33 pp |
| SMH | +19.57 pp |
| SETM | +17.46 pp |
| SOXX | +17.29 pp |
| TQQQ | +17.02 pp |
| COPX | +16.00 pp |
| REMX | +10.57 pp |
| QTUM | +10.27 pp |
| KBE | +9.51 pp |
| VGT | +8.39 pp |
| XLK | +8.10 pp |
| BAI | +7.64 pp |
| QQQ | +4.02 pp |
| IGM | +2.66 pp |
| IHI | +0.75 pp |
| XOP | +0.65 pp |
| AIQ | +0.29 pp |

### Lost — 11 ETFs

| ETF | Excess vs B&H |
|---|---:|
| CIBR | −23.08 pp |
| SHLD | −15.34 pp |
| PPA | −12.71 pp |
| ITA | −12.70 pp |
| IBB | −9.98 pp |
| MLPX | −8.21 pp |
| IGV | −5.36 pp |
| XLE | −5.24 pp |
| XLF | −2.36 pp |
| FNCL | −1.98 pp |
| SPY | −0.36 pp |

### Tied — 3 ETFs
`PPH`, `IXJ`, `XLV`.

## Validation ETF detail

**Beat — 11 ETFs:** `REMX` (+10.31 pp), `ITA` (+9.74), `PPA` (+7.89), `KBE`
(+7.57), `MLPX` (+5.01), `SETM` (+3.83), `FNCL` (+3.01), `XLF` (+2.55), `IHI`
(+1.10), `PPH` (+0.86), `SHLD` (+0.38).

**Lost — 13 ETFs:** `TECL` (−26.43), `IGV` (−18.58), `CIBR` (−17.01), `TQQQ`
(−15.15), `IGM` (−14.26), `XLK` (−13.27), `VGT` (−12.57), `AIQ` (−10.04), `BAI`
(−8.06), `QQQ` (−6.56), `SMH` (−4.42), `SOXX` (−2.96), `QTUM` (−2.43).

**Tied — 7 ETFs:** `IBB`, `XLE`, `COPX`, `SPY`, `IXJ`, `XOP`, `XLV`.

## MU-only MOC check

The MU-only version of the same MOC grid selected **95% 1-month VaR, k = 9**
(all four VaR confidence levels selected k=9; the 95% and 97.5% cells tied and
95% won the lowest-confidence tie-break).

| Partition | Stop return | B&H return | Excess | Stop / B&H MDD | Trigger |
|---|---:|---:|---:|---:|---|
| Calibration | +37.60% | +57.53% | −19.93 pp | −16.80% / −23.05% | 10/16 triggers (4 VaR, 6 EWMA trail) |
| Validation | −9.00% | +3.31% | −12.31 pp | −9.00% / −28.46% | VaR gate 8.552%; close trigger 2026-07-07 at $939.66 |
| OOS | −22.06% | −35.14% | **+13.08 pp** | −22.06% / −45.83% | VaR gate 20.706%; close trigger 2026-10-22 at $855.88 |

Both validation and OOS exits were VaR-gate triggers; the EWMA trailing stop
was below the gate on both trigger dates.

> **Single-stock note:** This MU check mechanically applies the same 20-candidate
> ETF grid (`k = 7..11`, VaR 95%–99.9%) to one ticker. It is useful as a
> diagnostic, but it is **not** the recommended calibration design for a
> standalone single-stock strategy. See “Single-stock application (MU)” below.

## Comparison with the intraday ATR stop-limit version

Because `CHPX` is excluded from the MOC calibration, the like-for-like intraday
comparison also excludes it (same 31-ETF sample):

| Version | Validation beat/tie/lose | Val excess | Val MDD stop / B&H | OOS beat/tie/lose | OOS excess | OOS MDD stop / B&H | OOS triggers |
|---|---:|---:|---:|---:|---:|---:|---:|
| Intraday ATR stop-limit | 6 / 14 / 11 | −2.48 pp | −9.35% / −13.22% | 12 / 9 / 10 | +1.76 pp | −14.23% / −22.68% | 24/31 (77.4%) |
| **MOC EWMA-volatility stop** | **11 / 7 / 13** | −3.21 pp | **−8.47% / −13.22%** | **17 / 3 / 11** | **+2.88 pp** | **−11.56% / −22.68%** | **28/31 (90.3%)** |

The MOC variant improved the OOS beat count, mean excess and mean drawdown on
the same sample, but it triggered more often: **28/31 OOS exits** (18 EWMA
trail, 10 VaR gate) versus the intraday version's 24/31. Validation mean excess
was slightly worse than the intraday version despite more ETFs showing positive
excess.

For MU specifically, the intraday ATR version selected k=8 and returned
−10.69% in validation and −17.61% in OOS; the MOC version selected k=9 and
returned −9.00% in validation and −22.06% in OOS. The MOC OOS exit happened on
2026-10-22 versus 2026-10-16 for the intraday version, so waiting for the close
gave back more during the October decline.

## Randomized in-sample validation split (leave-one-window-out) — rejected

> **Status: rejected for formal process design.** Holding out one 3-month
> window while calibrating on the other 18 overlapping monthly-start windows
> leaks most of the held-out price path back into calibration (the adjacent
> sleeves still contain roughly two of the three validation months). This is
> an in-sample diagnostic only and has been superseded by the purged
> walk-forward design below.

The randomized-split prototype is at
`research/strategies/ewma_stop_loss_moc_random_split.py`. Its results are kept
below as a record of why overlapping-window validation is not acceptable.

### Procedure

- Build monthly-start 3-month windows from `2025-01-01` through `2026-09-30`:
  **19 overlapping windows** per symbol, with start months `2025-01` through
  `2026-07`.
- For each symbol, randomly hold out one window as validation and use the other
  **18 windows** as calibration. Draw **without replacement**, so each of the 19
  windows is held out exactly once (leave-one-window-out).
- In each round, calibrate the 20 `(VaR confidence, k)` candidates on the 18
  calibration windows using highest mean calibration return; tie-break lower
  `k`, then lower VaR confidence. Evaluate the selected candidate on the
  held-out window.
- After all 19 rounds, choose the model for the fixed OOS window
  (`2026-10-01 → 2026-12-29`) as the candidate with the highest mean validation
  excess return across the rounds where it was selected; tie-break by selection
  count, lower `k`, then lower VaR confidence.
- **30 ETFs** have all 19 windows. `BAI` has 15 windows and `CHPX` has 3, so they
  are excluded from this 19-window test.
- An earlier 20-round prototype drew with replacement; it was superseded by
  the leave-one-window-out design because repeated validation windows duplicate
  the same market path.

### ETF randomized validation and OOS results

| Validation stage (30 ETFs × 19 rounds = 570 observations) | Result |
|---|---:|
| Mean stop return | **+3.538%** |
| Mean B&H return | **+7.781%** |
| Mean excess | **−4.243 pp** |
| Beat / tie / lose rounds | **128 / 201 / 241** |
| Per-ETF mean validation beat / tie / lose | **1 / 1 / 28** |
| Trigger rate | 64.9% (199 VaR, 171 EWMA trail) |
| Mean MDD stop / B&H | −8.59% / −12.52% |

Only `IHI` (+1.04 pp) beat buy-and-hold on per-ETF mean validation excess;
`XLV` (+0.01 pp) tied; 28 ETFs lost. Worst validation means were `TECL`
(−15.21 pp), `TQQQ` (−11.86 pp), `SOXX` (−8.71 pp), `SMH` (−8.62 pp), `XLK`
(−6.29 pp) and `VGT` (−6.25 pp). Validation windows are dominated by the strong
2025–2026 bull sample, where the stop gives up return.

| OOS `2026-10-01 → 2026-12-29` | Result |
|---|---:|
| ETFs | 30 |
| Mean stop return | **−5.148%** |
| Mean B&H return | **−7.654%** |
| Mean excess | **+2.506 pp** |
| Beat / tie / lose | **16 / 3 / 11** |
| Mean MDD stop / B&H | −11.58% / −22.15% |
| Trigger rate | 90.0% (17 EWMA trail, 10 VaR) |

The validation-selected OOS models were: VaR confidence 95% for 17 ETFs,
97.5% for 5, 99.7% for 7 and 99.9% for 1; `k=7` for 6 ETFs, `k=8` for 5, `k=9`
for 4, `k=10` for 5 and `k=11` for 10.

For reference:

- The earlier with-replacement 20-round run had validation excess −3.83 pp,
  per-ETF validation beat/tie/lose 6/1/23, and validation-selected OOS
  15/3/12 (+2.42 pp).
- Calibration-only selection on the same 30 ETFs had OOS 16/3/11, +2.72 pp,
  mean stop −4.94% and mean MDD −11.37%. Thus random validation-based model
  selection did not materially improve OOS over calibration-only selection.

### MU-only leave-one-window-out check

MU has all 19 windows. Across the 19 leave-one-window-out rounds:

- **18 of 19 rounds selected 95% 1-month VaR, k = 9.**
- When `2025-07` was held out, the calibration selected **95% VaR, k = 7**.

| MU validation stage | Result |
|---|---:|
| Mean stop return | **+30.640%** |
| Mean B&H return | **+50.957%** |
| Mean excess | **−20.318 pp** |
| Beat / tie / lose | **3 / 7 / 9** |
| Trigger rate | 68.4% (7 EWMA trail, 6 VaR) |
| Mean MDD stop / B&H | −17.55% / −25.04% |

The validation-selected model was 95% VaR, k = 9 (selected 18 times; mean
validation excess −18.90 pp across those selections). Its fixed OOS result is
the same as the earlier MOC MU run: **−22.06% vs B&H −35.14% (+13.08 pp)** with
MDD **−22.06% vs −45.83%**, exiting on the VaR gate on 2026-10-22 at the $855.88
close.

### Interpretation

Leave-one-window-out avoids duplicating validation windows, but adjacent
3-month sleeves still overlap heavily. Holding out one sleeve leaves the other
18 sleeves covering most of the same daily bars, so calibration effectively
sees most of the validation path. The randomized validation windows are
therefore **in-sample diagnostics**, not independent out-of-sample evidence.
They are useful for exposing how much a candidate selection depends on which
quarter is held out, but they do not replace a purged chronological split. The
randomized runs also show that selecting the single best validation draw can
be very noisy (for example, MU's best single validation draw had +13.18 pp
excess while its 19-round mean was −20.32 pp). **Do not use this LOWO design
for formal validation.**

## Purged walk-forward validation (superseding design)

A separate module, `research/strategies/ewma_stop_loss_moc_purged_wf.py`,
implements an expanding walk-forward design with a strict purge gap:

- Windows remain monthly-start 3-month sleeves from `2025-01-01` through
  `2026-09-30` (19 windows per full-history ETF, 30 eligible ETFs).
- For each validation window, calibration uses **only earlier sleeves whose
  3-month holding period ended at least 3 full calendar months before the
  validation window starts**. That gives a minimum 3-month purge gap and zero
  daily-bar overlap between calibration and validation.
- Calibration requires at least 6 eligible prior windows, so validation folds
  are `2025-12` through `2026-07` (8 folds). Earlier windows are calibration
  only.
- Within each fold, the `(VaR confidence, k)` candidate is selected on the
  eligible calibration sleeves by highest mean calibration return, with the
  same tie-break (lower `k`, then lower VaR confidence). The selected candidate
  is evaluated on the held-out validation window.
- The model for the fixed OOS window is chosen as each symbol's candidate with
  the highest mean validation excess return across folds (tie-break: more
  selections, lower `k`, lower VaR confidence), matching the LOWO selection
  rule.
- The purge removes overlap, but the validation folds still cover only the
  mostly bullish 2025-12 → 2026-07 sample and adjacent **validation** windows
  themselves overlap. These folds are a cleaner process diagnostic, not a
  substitute for an untouched holdout.

### ETF purged walk-forward results

| Purged validation (30 ETFs × 8 folds = 240 observations) | Result |
|---|---:|
| Calibration windows per fold | 6 → 13 |
| Minimum purge gap | 3 calendar months |
| Mean stop return | **+2.884%** |
| Mean B&H return | **+7.464%** |
| Mean excess | **−4.580 pp** |
| Beat / tie / lose rounds | **73 / 63 / 104** |
| Per-ETF mean validation beat / tie / lose | **9 / 0 / 21** |
| Trigger rate | 75.0% (93 VaR, 87 EWMA trail) |
| Mean MDD stop / B&H | −9.24% / −13.81% |

Fold-level mean excess was negative in 7 of 8 folds; only `2026-01` was
positive (+3.22 pp). The weakest folds were `2026-03` (−22.09 pp) and `2026-02`
(−8.28 pp), both strong rebound/bull segments where the trailing stop exited
early. Per-ETF, 9 ETFs had positive mean validation excess (best `IHI` +3.97,
`IXJ` +1.14, `PPA` +0.59, `ITA` +0.41, `XLV` +0.36) and 21 lost (worst `TECL`
−26.32, `TQQQ` −15.08, `SOXX` −12.23, `SMH` −11.03, `XLK` −9.48).

Across the 240 folds, the calibration rule selected 95% VaR in 172 folds,
97.5% in 20, 99.7% in 46 and 99.9% in 2; selected `k` values were 7 (80), 8
(51), 9 (45), 10 (37) and 11 (27). The symbol-level OOS models chosen from
validation were 95% VaR for 24 ETFs, 97.5% for 1 and 99.7% for 5.

| OOS `2026-10-01 → 2026-12-29` (validation-selected models) | 0 bps | 2 bps | 5 bps | 10 bps |
|---|---:|---:|---:|---:|
| Mean stop return | −5.176% | −5.214% | −5.271% | −5.366% |
| Mean B&H return | −7.654% | −7.692% | −7.748% | −7.840% |
| Mean excess | **+2.478 pp** | +2.478 pp | +2.477 pp | +2.474 pp |
| Beat / tie / lose | **15 / 2 / 13** | 15 / 2 / 13 | 15 / 2 / 13 | 15 / 2 / 13 |
| Mean MDD stop / B&H | −11.37% / −22.15% | −11.38% / −22.15% | −11.40% / −22.15% | −11.44% / −22.15% |
| Trigger rate | 93.3% | 93.3% | 93.3% | 93.3% |

Slippage is applied to both entry and exit fills (and to buy-and-hold for a
fair comparison), so the excess return is almost unchanged across the sweep;
the main effect is the small absolute return drag. The purged design produced
OOS **15 beat / 2 tie / 13 lose** and **+2.48 pp** mean excess, slightly below
the deterministic calibration-only 30-ETF selection (16 / 3 / 11, +2.72 pp)
and the LOWO result (16 / 3 / 11, +2.51 pp). The key conclusion is unchanged:
validation periods dominated by a bull market select stop settings that
underperform in validation, while the Q4 2026 drawdown is where the stop helps.

### MU purged walk-forward check

MU has 8 eligible folds (`2025-12` → `2026-07`). The calibration rule selected
95% VaR in all 8 folds: `k=7` in `2025-12` and `k=9` in the other 7 folds.

| MU purged validation | Result |
|---|---:|
| Mean stop return | **+38.970%** |
| Mean B&H return | **+61.623%** |
| Mean excess | **−22.653 pp** |
| Beat / tie / lose | **1 / 3 / 4** |
| Trigger rate | 62.5% (4 VaR, 1 EWMA trail) |
| Mean MDD stop / B&H | −17.23% / −29.04% |

The most frequently selected model was **95% VaR, k = 9** (selected in 7 of 8
folds); its fixed OOS result is unchanged from the earlier MOC MU run:
**−22.06% vs B&H −35.14% (+13.08 pp)**, MDD **−22.06% vs −45.83%**. However,
under the documented highest-mean-validation-excess rule scored across the
same validation folds, `95% VaR, k = 7` is slightly better in validation
(−20.70 pp vs −22.65 pp mean excess) and gives OOS **−16.74% (+18.40 pp)**,
exiting on the EWMA trail on 2026-10-14. That difference is a reminder that
the candidate selection rule itself is a design choice and should be frozen
before a fresh holdout. The single-stock experiment below uses the consistent
mean-validation rule (eligible candidates scored across all validation folds,
tie-break by selection count, lower `k`, lower VaR confidence).

## Live execution path and order-type options

The backtest triggers on the official session close and fills at that same
close. That is an optimistic proxy: in live trading the stop must be evaluated
before the exchange MOC cutoff (3:50 p.m. ET for NYSE/Nasdaq) using a live or
closing-auction indicative price, not the final 4:00 p.m. close.

A realistic implementation would proceed as follows:

1. **Pre-close signal evaluation (3:45–3:48 p.m. ET).** Compute the trailing
   stop and VaR gate from prior completed closes before the session opens
   (`sigma_t` is already shifted one session; the VaR gate is fixed at sleeve
   entry, and `peak_t` uses closes through the prior session, updated only if
   the current indicative price makes a new high). Then compare the live price
   or closing-auction indicative clearing price with `stop_t`. This matches the
   backtest inputs except for replacing the official close with an indicative
   price.
2. **Order-type selection.**
   - **Option A — MOC order:** if the 3:48 p.m. ET indicative price is at or
     below `stop_t`, submit a Market-on-Close order. This is a market order, so
     it conflicts with the repository hard rule against market orders in
     paper/live paths; enabling it would require an explicit governance
     exception and broker/auction review.
   - **Option B — LOC order:** submit a Limit-on-Close order with a limit
     slightly below `stop_t` (for example `stop_t × 0.995`) to cap auction
     slippage while remaining a limit order. This adds non-fill risk: the
     auction may clear above the limit and leave the position open.
   - **Option C — next-open execution:** evaluate the trigger against the
     official 4:00 p.m. close and, if triggered, exit at the next session open
     via a Market-on-Open or aggressive limit order. This avoids pre-close
     estimation error but introduces overnight gap risk and does not fit the
     repository's no-market-order rule without a limit-order construction.
3. **Friction and intraday validation.** Before any promotion, re-run the
   simulation with realistic costs (2–5 bps for liquid broad ETFs, higher for
   leveraged/sector ETFs) and test the 3:48 p.m. ET indicative-price trigger
   using intraday or closing-auction data. The current 0–10 bps slippage sweep
   bounds the cost drag but cannot model indicative-price trigger error,
   LOC non-fills or overnight gaps.

## Per-ETF overfitting and parameter pooling

Selecting 1 of 20 `(VaR confidence, k)` candidates independently for each ETF
on a short, single-regime sample carries meaningful selection risk. In the
purged folds the 20-candidate calibration rule repeatedly picked 95% VaR and
low `k`, and per-ETF selection produced unstable choices across folds (for
example, MU switched between `k=7` and `k=9`). Pooling candidates across
economically similar ETF clusters or asset classes — broad index, sector,
commodity, leveraged — and choosing one parameter set per cluster would reduce
selection variance and is a natural next experiment. It has not been
implemented in this prototype.

## Single-stock application (MU): different calibration settings

The MOC framework can be run mechanically on a single stock such as Micron
Technology (`MU`), but a standalone single-stock strategy behaves very
differently from a diversified 31-ETF basket. Treating the ETF calibration
grid and per-ticker selection rule as directly transferable is **not
recommended**. The following records why, and the settings that should be
changed before using this model on one stock.

### Why single-stock behavior diverges from ETFs

1. **Idiosyncratic gap risk.** ETFs diversify single-company shocks. A
   semiconductor stock such as MU can gap sharply overnight on quarterly
   earnings, memory-pricing news or analyst actions. A close-based stop cannot
   protect against an overnight gap down: the actual fill can be well below
   `stop_t`.
2. **Higher volatility and rebound whipsaws.** Single stocks overshoot on both
   sides. In the MU 2025-11 calibration sleeve, the stop exited at the
   2025-11-20 close for **−14.17%**, while buy-and-hold rebounded to finish
   **+76.86%**. Across the 8 purged validation folds, the stop underperformed
   MU buy-and-hold by **−22.65 pp** (**+38.97% vs +61.62%**).
3. **Small sample and overfitting.** Calibrating 20 parameter combinations on
   one ticker's short history (16 calibration sleeves in the original MU check)
   has high variance. Even in the purged walk-forward test, MU's selected `k`
   shifted between `k=7` and `k=9` depending on the fold (`k=7` in `2025-12`,
   `k=9` in the other 7 folds).

### When it helps versus hurts on MU

- **Bull regimes (validation):** the stop acts as a heavy drag, cutting returns
  whenever MU has a normal 10–15% semiconductor pullback before resuming an
  uptrend. Validation mean excess was **−22.65 pp** in the purged folds.
- **Crash regimes (OOS Q4 2026):** the VaR gate protected against catastrophic
  drawdown, limiting the loss to **−22.06% versus −35.14%** for buy-and-hold
  (**+13.08 pp** excess, max drawdown **−45.83% → −22.06%**).

### Required single-stock calibration and structural adjustments

These settings are now implemented in
`research/strategies/ewma_stop_loss_moc_single_stock.py` and tested below with
the purged walk-forward design. They remain exploratory.

1. **Widen the stop bands — use a single-stock grid.**
   **Single-stock calibration grid:** `k = 10, 12, 14, 16` and VaR confidence
   **97.5%, 99.0%, 99.7%, 99.9%** (12 candidates), rather than the ETF grid
   `k = 7..11` and 95%–99.9% VaR. Single stocks need wider breathing room so
   normal volatility does not trigger premature exits. The ETF-grid MU
   selection should not be used as the default for a standalone stock sleeve.
2. **Pool calibration across semiconductor peers.** Calibration sleeves are
   pooled across `MU`, `NVDA`, `AMD`, `QCOM`, `AMAT`, `LRCX` to stabilize
   `(VaR confidence, k)` selection and reduce overfitting to MU's 2025 path.
3. **Add an earnings-event rule.** Earnings release dates come from SEC EDGAR
   8-K Item 2.02 filings. Two daily-bar proxies were tested: (a) **reduce
   half** the position at the filing-date close and restore it at the next
   session close, and (b) **widen the stop** (trail multiplier and VaR gate by
   1.5×) on the earnings reaction session. Protective options overlays are not
   modeled because option data is not in the repository.
4. **Add a re-entry rule.** After a stop exit, allow one re-entry at the close
   when the close moves back above its 20-session moving average. The original
   sleeve VaR percentage is rebased to the re-entry price for the new gate.

Before adapting this for a concentrated single-stock sleeve, also decide the
mandate details: whether MU is held alongside other stocks or as a 100%
concentrated position, and whether re-entry rules or options overlays
(protective puts around earnings) are permitted.

### Applied MU single-stock results

The extended prototype was run on MU with the 8 purged validation folds
(`2025-12` → `2026-07`, 3-month purge gap) and the fixed OOS window
(`2026-10-01 → 2026-12-29`). For the final OOS model, calibration-eligible
candidates (selected in at least one fold) were scored by mean validation
excess across all validation folds, then tie-broken by selection count, lower
`k`, and lower VaR confidence. Validation metrics below average the model
selected in each fold; OOS uses the final selected model.

| Variant | Selected model | Val excess | Val beat/tie/lose | Val MDD | OOS stop | OOS B&H | OOS excess | OOS MDD stop / B&H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| ETF-grid baseline (95–99.9%, k=7–11, MU only) | 95% / k=7 | −22.65 pp | 1 / 3 / 4 | −17.23% | −16.74% | −35.14% | **+18.40 pp** | −16.74% / −45.83% |
| **Single-stock grid, MU-only calibration** | **97.5% / k=12** | −24.41 pp | 0 / 4 / 4 | −19.18% | −27.61% | −35.14% | **+7.53 pp** | −27.61% / −45.83% |
| Single-stock grid + peer-pooled calibration | 97.5% / k=12 | −24.41 pp | 0 / 4 / 4 | −19.18% | −27.61% | −35.14% | +7.53 pp | −27.61% / −45.83% |
| + earnings reduce-half | 97.5% / k=14 | −29.14 pp | 1 / 0 / 7 | −19.50% | −27.61% | −35.14% | +7.53 pp | −27.61% / −45.83% |
| + earnings widen-stop | 97.5% / k=14 | −24.41 pp | 0 / 4 / 4 | −19.18% | −27.61% | −35.14% | +7.53 pp | −27.61% / −45.83% |
| + 20-day MA re-entry (one shot) | 99.7% / k=10 | −28.26 pp | 0 / 4 / 4 | −26.53% | −41.63% | −35.14% | **−6.49 pp** | −45.48% / −45.83% |
| + earnings reduce-half + re-entry | 99.7% / k=10 | −33.23 pp | 1 / 0 / 7 | −26.96% | −39.62% | −35.14% | −4.48 pp | −45.48% / −45.83% |

Observations from the applied run:

1. **Wider single-stock grid did not improve the result in this sample.** MU's
   validation folds still had negative mean excess (**−24.41 pp**) and OOS
   excess fell to **+7.53 pp** from the ETF-grid baseline's **+18.40 pp**
   (using the consistent mean-validation rule; the earlier mode-selected
   95%/k=9 result was **−22.06% / +13.08 pp**). The 97.5% VaR gate triggered
   on 2026-11-04 instead of the tighter baseline exit on 2026-10-14 or
   2026-10-22, giving back more of the October decline. Wider stop bands
   reduced trigger frequency in validation (4/8 vs 5/8) but did not fix the
   bull-market drag.
2. **Peer pooling changed fold-level choices but not the final result.** The
   peer-pooled calibration picked `k=10` (2 folds), `k=16` (2 folds) and
   `k=12` (4 folds), all at 97.5% VaR, versus `k=12` in all 8 folds for MU-only
   calibration. Because the wide `k=10/12/14/16` candidates produced identical
   validation outcomes on MU (the VaR gate bound and the EWMA trail did not),
   the tie-break selected the same final model and OOS result.
3. **Earnings reduce-half hurt validation and did not help OOS.** Validation
   excess worsened to **−29.14 pp** because reducing half before earnings
   missed rebound upside (for example the 2025-12 sleeve fell from +71.54% to
   +63.65% and 2026-04 from +213.18% to +191.60%). OOS was unchanged because
   the stop exited on 2026-11-04, before the 2026-12-17 earnings date.
   Earnings widen-stop had no effect in this sample: no trail trigger occurred
   around earnings where widening would have changed the exit.
4. **The 20-day MA re-entry rule hurt badly in the OOS drawdown.** After the
   99.7% VaR / k=10 model exited on 2026-11-05, the rule re-entered on
   2026-12-01 when MU closed back above its 20-day MA, and the position then
   gave back further, ending at **−41.63% vs B&H −35.14% (−6.49 pp)** with MDD
   **−45.48%**; adding earnings reduce-half only softened it to −39.62%
   (−4.48 pp). Validation also worsened to −28.26 pp. The simple trend
   re-entry did not recapture a durable V-shaped rebound in this window.
5. **Bottom line for MU single-stock use:** none of the four single-stock
   adjustments improved on the tighter ETF-grid stop in this sample. The
   wider-grid/earnings variants kept a modest drawdown advantage over
   buy-and-hold (+7.53 pp OOS excess, MDD −27.61% vs −45.83%), while the
   re-entry variants lost more on total return than buy-and-hold even though
   their MDD was marginally smaller. The most defensible conclusion is that a
   standalone MU stop needs a longer history/new holdout and a more careful
   earnings/re-entry design; the simple adjustments tested here are not an
   improvement. Results remain exploratory and not Gate-2 evidence.

## Caveats and suggested enhancements

1. **Same-day close fill is an optimistic MOC proxy.** Daily bars do not contain
   the 3:50 p.m. ET MOC order-entry cutoff, closing-auction imbalance or
   indicative clearing prices published shortly before the close. A real MOC
   decision cannot use the final official close, and the final auction price
   can differ from an earlier indicative print. True validation requires
   closing-auction/intraday data.
2. **MOC is a market order.** This variant belongs in `research/` only. The
   repository hard rule prohibits market orders in paper/live execution paths;
   adding MOC execution would require an explicit policy/governance change and
   broker support review. A limit-on-close alternative would add non-fill risk.
3. **Close-based logic removes intraday wick exits, not close-to-close rebound
   risk.** A stock can close below its stop and then rebound. For example, the
   MU 2025-11 calibration sleeve exited at the 2025-11-20 close for −14.17%
   while buy-and-hold finished +76.86%.
4. **EWMA volatility is fixed, not tuned.** The prototype uses the prior 126
   sessions with `span=5`; only VaR confidence and `k` are calibrated. The
   candidate grid and selection rule were chosen after exploratory work and
   should be frozen in a decision record before a fresh unseen holdout.
5. **Per-ETF selection can overfit a short calibration sample.** There are 16
   overlapping calibration sleeves per ETF (12 for BAI), and adjacent sleeves
   overlap heavily. Selecting 1 of 20 candidates per ETF adds selection risk;
   calibration itself loses to buy-and-hold on average (−3.88 pp). Pooling
   parameters across ETF clusters would reduce this risk; see the pooling note
   above.
6. **The randomized LOWO split was rejected.** Leave-one-window-out on
   overlapping 3-month sleeves leaks most of the validation path into
   calibration. The purged walk-forward design with a 3-month embargo is the
   supported process; LOWO results are retained only as a diagnostic record.
7. **Execution assumptions need auction/intraday data.** The same-day close
   fill ignores the 3:50 p.m. ET MOC cutoff, LOC non-fill risk, next-open gap
   risk and indicative-price tracking error. See the execution-path section.
8. **Universe coverage is uneven.** `CHPX` is excluded because it has no
   calibration history, and `BAI` has only 12 calibration sleeves. Results are
   therefore for 31 qualifying ETFs, not all 32 listed symbols.
9. **Validation/OOS are separated in this experiment, but 2026 data has been
   inspected earlier.** The OOS window is illustrative and contaminated for
   formal Gate-2 evidence. A formal test needs a fresh untouched holdout,
   data-policy manifests, approved risk limits/allocation tolerance, realistic
   costs/slippage and closing-auction data.

## Bottom line

The MOC variant is a coherent end-of-day design for a non-intraday investor:

- each ETF selects its own **(VaR confidence, k)** on calibration only;
- **1-month VaR** from the prior 6 months is the structural tail gate;
- **EWMA close-to-close volatility** from the prior 126 sessions is the
  adaptive trailing leg;
- the trigger uses **closing prices only** and exits at the close as an
  optimistic MOC proxy;
- validation and OOS are separate and never used for parameter selection;
- **single stocks require different settings**: use the wider
  `k = 10, 12, 14, 16` grid, pool calibration across semiconductor peers, add
  an earnings-event rule and consider a trend re-entry rule (see the
  single-stock section). On MU, the applied wider-grid/peer-pooled/earnings/
  re-entry variants all failed to improve on the tighter ETF-grid stop in this
  sample; the 20-day MA re-entry made OOS worse.

On the exploratory 31-ETF OOS window, **17 beat buy-and-hold, 3 tied, and 11
lost**; mean return was **−5.22% vs −8.10%** (+2.88 pp) and mean MDD **−11.56%
vs −22.68%**. The randomized leave-one-window-out split was rejected because
overlapping 3-month sleeves leak most of the validation path into calibration.
A purged walk-forward design with a 3-month embargo on the 30 full-history ETFs
produced 240 folds with mean validation excess **−4.58 pp** (bull-dominated
sample) and validation-selected OOS **15 beat / 2 tie / 13 lose** and
**+2.48 pp** mean excess; a 0–10 bps slippage sweep changed mean excess by less
than 0.01 pp. This is exploratory, not Gate-2 evidence; live implementation
still needs pre-close indicative-price execution (MOC/LOC/next-open) and
closing-auction data before formal evaluation.
