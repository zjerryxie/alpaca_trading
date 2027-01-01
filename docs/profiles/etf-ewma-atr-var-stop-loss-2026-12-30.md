# ETF EWMA-ATR + Calibrated 1-Month VaR Stop-Loss Experiment (2026-12-30)

Status: exploratory research only (not Gate-2 evidence, not a track record, not
a go-live decision)  
Last reviewed: 2026-12-30  
Source files: `research/strategies/ewma_stop_loss.py`,
`backtest/buy_with_stop_loss.py`, `core/universes/ETF_universe.json`  
Related: [Buy-with-stop-loss profile](buy-with-stop-loss.md),
[MU calibration experiment](buy-with-stop-loss-mu-calibration-2026-12-30.md),
[MOC close-based EWMA-volatility variant](etf-moc-ewma-var-stop-loss-2026-12-30.md)

This document records the current **best exploratory design so far** for the
ETF universe: an EWMA-ATR trailing stop-limit combined with a calibrated
1-month historical VaR gate, with the VaR confidence and ATR multiplier chosen
per ETF on calibration data only. Validation and OOS are separate 3-month
windows and are not used for selection.

## Design rationale

The design rests on four choices:

| Design choice | Why it is used | What it means in practice |
|---|---|---|
| **Per-ETF calibration; no single global VaR/k** | Different ETFs have very different volatility, drawdown and tail histories. One global parameter set forces the same stop logic onto low-vol defensive sector funds and 3× leveraged growth funds. | Each ETF evaluates a fixed candidate grid and selects its own `(VaR confidence, k)` using calibration mean return. The candidate grid is fixed in advance; only the choice within it is calibrated. |
| **Separate validation and OOS windows** | Parameter selection must not see validation or OOS. Validation is a single QC pass on the frozen calibration choice; OOS is a single final check on a later window. | Calibration `2025-01-01 → 2026-06-30`; Validation `2026-07-01 → 2026-09-30`; OOS `2026-10-01 → 2026-12-29`. No parameter is changed after calibration. |
| **1-month VaR instead of 1-day or 6-month VaR** | A 1-day VaR is too close to a daily swing trigger and can stop out on noise or on the first session; a 6-month VaR is too slow/procyclical for a 3-month holding period and collapsed to 0% in the MU tests. A 1-month horizon sits between a single shock and the full quarter, matching an intermediate correction while still using the prior 6 months of history. | Historical 1-month VaR is the 99.x% lower-tail quantile of overlapping 1-month returns in the prior 6 months of closes, fixed at sleeve entry and floored at 0% loss. |
| **EWMA weighting for ATR** | Recent volatility should matter more than remote volatility. The stop should adapt when the market regime changes rather than wait for a slow moving average. | True Range uses daily OHLC; EWMA ATR% uses the prior 10 sessions with `span=5` (alpha 1/3, lambda 2/3), shifted one session for no lookahead. |

## Implemented strategy specification

For each ETF, open a **$100,000 3-month sleeve** at the first session close of
each monthly start date and hold for three calendar months unless stopped.

```text
TR_t     = max(high_t - low_t, |high_t - prev_close_t|, |low_t - prev_close_t|)
ATR%_t   = TR_t / close_t
ews_atr  = EWMA of ATR% over prior 10 sessions, span=5, shifted 1 session
trail_t  = running_peak_t × (1 - k × ews_atr_t)
var_loss = 99.x% historical lower-tail loss of overlapping 1-month returns
           from the latest prior 6 months of closes before sleeve entry
gate_t   = entry_price × (1 - var_loss)
stop_t   = max(trail_t, gate_t)        # OR: either risk can trigger
limit_t  = stop_t × (1 - 0.5 × ews_atr_t)
```

- **Stop-limit only:** no market orders and no native trailing stops; the stop
  is daily-resubmitted and the limit buffer is `0.5 × ATR%`.
- **Peak:** running high since sleeve entry; peak resets for every monthly
  sleeve. No rotation and no re-entry after exit.
- **No lookahead:** VaR uses only completed closes strictly before entry; ATR
  is shifted one session.
- **Benchmark:** buy-and-hold the same ETF over the same 3-month window.
- **Costs:** zero slippage/commission in this exploratory run.
- **Universe:** 32 ETFs in `core/universes/ETF_universe.json`, Alpaca IEX
  daily bars through 2026-12-29.

## Calibration grid and selection rule

For each ETF, evaluate all **20 combinations**:

- VaR confidence: **95%, 97.5%, 99.7%, 99.9%**
- `k`: **7, 8, 9, 10, 11**
- VaR horizon: **1 month**; lookback: **prior 6 months**; method: historical
- ATR: EWMA prior 10 sessions, span 5; OR gate; 3-month hold

Selection rule:

1. Across the 16 monthly-start 3-month sleeves in calibration
   (`2025-01-01 → 2026-06-30`), compute mean sleeve total return for each
   candidate.
2. Select the `(VaR confidence, k)` with the **highest mean calibration return**
   per ETF. Because buy-and-hold is identical across candidates for a given
   sleeve, this is also the highest mean excess return.
3. Tie-break by lowest `k`, then lowest VaR confidence.
4. Freeze the selected combination and apply it to validation and OOS without
   changes.

**Selected parameter distribution across the 32 ETFs:**

| VaR confidence | ETFs selected |
|---|---:|
| 95% | 16 |
| 97.5% | 10 |
| 99.7% | 6 |
| 99.9% | 0 |

| k | ETFs selected |
|---:|---:|
| 7 | 17 |
| 8 | 9 |
| 9 | 1 |
| 10 | 4 |
| 11 | 1 |

Calibration includes 501 sleeves rather than 512 because a few early ETF
sleeves lack enough prior history for the 1-month VaR calculation.

## Results: all 32 ETFs

| Partition | Sleeves | Stop mean | B&H mean | Excess | Sum P&L diff | Triggers | VaR / ATR | ETFs beat / tie / lose | Mean MDD stop / B&H | Avg VaR gate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Calibration (selected) | 501 | +5.51% | +9.28% | **−3.77 pp** | −$1,888,890 | 49.3% (247) | 216 / 31 | **5 / 0 / 27** | −8.78% / −12.23% | 8.95% |
| Validation Q3 2026 | 32 | −1.60% | +1.12% | **−2.71 pp** | −$86,821 | 62.5% (20) | 14 / 6 | **6 / 14 / 12** | −9.36% / −13.35% | 10.43% |
| **OOS Q4 2026** | **32** | **−6.54%** | **−8.59%** | **+2.05 pp** | **+$65,590** | **78.1% (25)** | **17 / 8** | **13 / 9 / 10** | **−14.36% / −23.15%** | **11.06%** |

Ties are excess within ±0.01 pp. The selected calibration itself still
underperforms buy-and-hold on average; the point of calibration is to choose
the best candidate per ETF, not to guarantee outperformance in-sample.

## OOS ETF detail

### Beat buy-and-hold — 13 ETFs

| ETF | Excess vs B&H |
|---|---:|
| TECL | +34.93 pp |
| TQQQ | +16.05 pp |
| SMH | +13.31 pp |
| CHPX | +11.09 pp |
| XLK | +10.26 pp |
| VGT | +9.83 pp |
| COPX | +9.65 pp |
| SOXX | +9.49 pp |
| KBE | +8.42 pp |
| IGM | +6.59 pp |
| QTUM | +3.89 pp |
| QQQ | +3.70 pp |
| SPY | +0.61 pp |

### Lost — 10 ETFs

| ETF | Excess vs B&H |
|---|---:|
| CIBR | −21.19 pp |
| SHLD | −15.85 pp |
| IBB | −9.46 pp |
| IGV | −7.85 pp |
| XLF | −6.17 pp |
| BAI | −5.25 pp |
| XLE | −2.79 pp |
| AIQ | −1.47 pp |
| XOP | −1.15 pp |
| REMX | −1.03 pp |

### Tied — 9 ETFs
`PPH`, `IXJ`, `ITA`, `MLPX`, `XLV`, `FNCL`, `IHI`, `SETM`, `PPA`.

## Validation ETF detail

**Beat — 6 ETFs:** `REMX` (+10.31 pp), `ITA` (+8.92), `PPA` (+5.87), `SHLD`
(+1.40), `IHI` (+1.20), `KBE` (+0.53).

**Lost — 12 ETFs:** `TECL` (−22.55), `TQQQ` (−14.99), `VGT` (−12.02), `AIQ`
(−11.78), `XLK` (−10.04), `CHPX` (−9.85), `IGM` (−8.79), `QQQ` (−6.60), `BAI`
(−6.02), `SMH` (−5.39), `SOXX` (−3.88), `QTUM` (−3.13).

**Tied — 14 ETFs:** `CIBR`, `MLPX`, `FNCL`, `SETM`, `IGV`, `IBB`, `XLE`,
`COPX`, `XLF`, `SPY`, `IXJ`, `XOP`, `XLV`, `PPH`.

## MU-only calibration check

The MU-only version of the same grid selected **95% 1-month VaR, k = 8**
(all four VaR confidence levels selected k=8; k=8/9/10/11 tied at 95% and k=8
was the lowest-k tie-break).

| Partition | Stop return | B&H return | Excess | Stop / B&H MDD | Trigger |
|---|---:|---:|---:|---:|---|
| Calibration | +37.30% | +57.53% | −20.23 pp | −17.83% / −23.05% | 6/16 triggers, all VaR |
| Validation | −10.69% | +3.31% | −14.00 pp | −10.69% / −28.46% | VaR gate 8.55%, filled 2026-07-07 |
| OOS | −17.61% | −35.14% | **+17.53 pp** | −17.61% / −45.83% | VaR gate 20.71%, filled 2026-10-16 |

This illustrates the same trade-off as the ETF universe: the calibrated stop
cuts drawdown but gives up return in strong rallies, and the selected
parameters are still not a guarantee of in-sample or validation
outperformance.

## Comparison with the earlier fixed 8×ATR + 6-month VaR version

| Design | Original OOS stop / B&H | OOS excess | OOS beat / tie / lose | OOS MDD stop / B&H |
|---|---:|---:|---:|---:|
| Fixed 8×ATR + 99.9% 6-month VaR | −2.77% / −8.59% | **+5.82 pp** | **15 / 14 / 3** | −12.23% / −23.15% |
| **Per-ETF calibrated 1-month VaR + k** | **−6.54% / −8.59%** | **+2.05 pp** | **13 / 9 / 10** | **−14.36% / −23.15%** |

The new design is more principled about horizon and per-ETF adaptation, and it
uses validation/OOS strictly for evaluation, but on this sample it did **not**
improve OOS beat count or average excess over the earlier global fixed design.
That difference is a key reason to keep the result exploratory and test on a
fresh untouched holdout before drawing a conclusion.

## Caveats and suggested enhancements

1. **Per-ETF selection can overfit a short calibration sample.** There are only
   16 overlapping calibration sleeves per ETF (and adjacent sleeves overlap
   heavily). Selecting 1 of 20 candidates per ETF adds selection risk; the
   calibration itself still loses to buy-and-hold on average (−3.77 pp).
2. **1-month historical VaR is still a coarse tail estimate.** The prior
   6-month window yields roughly 105 overlapping 1-month returns; a 99.7% or
   99.9% quantile is essentially the worst observation in that window. Consider
   a longer lookback, expected shortfall (CVaR/ES), or a parametric/EVT blend.
3. **VaR is equal-weighted; only ATR uses EWMA decay.** If the intent is a
   consistent decay across both risk legs, weight historical VaR returns by age
   or explicitly document that VaR is a slow structural estimate while ATR is
   the fast adaptive leg.
4. **Daily OHLC cannot resolve intraday ordering.** ATR captures daily range
   and gap risk, but trigger/limit sequencing is approximated. Add realistic
   slippage, commissions and intraday data before formal evaluation.
5. **The 2026 split predates the corrected embargo protocol.** There is no
   purge gap between calibration/validation/OOS, and 2026 data has been
   inspected earlier. Treat this run as exploratory only; the fixed
   chronological split with a 3-month embargo is documented in
   [validation-protocol-2026-12-30.md](validation-protocol-2026-12-30.md).
   A formal test needs a fresh untouched holdout, recorded data-policy
   manifests, approved risk limits and allocation tolerance, and a frozen
   design.
6. **The candidate grid is fixed but was chosen after exploratory work.** To
   make "per-ETF calibration" defensible, freeze the candidate grid and
   selection rule in a decision record before the next unseen holdout.

## Bottom line

The current design is reasonable and internally consistent:

- each ETF selects its own **(VaR confidence, k)** on calibration only;
- **1-month VaR** from the prior 6 months is a better horizon match for a
  3-month hold than 1-day or 6-month VaR;
- **EWMA ATR** adapts the drawdown leg to recent volatility;
- the 2026 validation/OOS windows were not used for parameter selection, but
  they predate the fixed embargo protocol and are not clean Gate-2 evidence.

On the exploratory all-ETF 2026 OOS window, **13 of 32 ETFs beat buy-and-hold,
9 tied, and 10 lost**; mean return was **−6.54% vs −8.59%** (+2.05 pp) and mean
MDD **−14.36% vs −23.15%**. This is exploratory, not Gate-2 evidence.
