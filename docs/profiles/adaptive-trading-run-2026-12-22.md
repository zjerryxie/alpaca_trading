# Adaptive trading run record (XLK, 2026-12-22)

Status: exploratory paper-data backtest record (not a track record, not a client claim)  
Profile: `research/strategies/adaptive_trading/`  
Symbol: `XLK` (benchmark `SPY`)

This run used Alpaca **paper** credentials to read market data. The adaptive
profile has no paper order-execution path, so **no orders were submitted** and
no journal was created.

## Configuration used

| Parameter | Value |
|---|---:|
| symbol / benchmark | XLK / SPY |
| regime_slow_window / regime_slope_lookback | 63 / 10 |
| regime_slope_threshold | 1.00% |
| regime_fast_window | 20 (currently unused by the dispatcher) |
| mean_window / band_std_mult | 20 / 2.0 |
| base_stock_pct / tilt_pct | 50% / 30% |
| trend_fast_window / trend_slow_window | 10 / 63 |
| rsi_period / rsi_buy / rsi_sell | 14 / 40 / 70 |
| initial_capital | $10,000 |
| slippage_bps | 5 |
| oos_ratio | 0.30 |
| default window | 2026-01-01 → 2026-12-18 |
| extended window | 2018-01-01 → 2026-12-18 |

Parameters were not tuned for this record. They are the pre-existing profile
defaults.

## Data

Fetched/cached via the Alpaca paper/IEX daily-bar downloader
(`research/strategies/adaptive_trading/data/*.parquet`, gitignored).

| Run | Symbol | Bars | Actual range |
|---|---|---:|---|
| Default window | XLK | 243 | 2026-01-02 → 2026-12-18 |
| Default window | SPY | 243 | 2026-01-02 → 2026-12-18 |
| Extended window | XLK | 1609 | 2020-07-27 → 2026-12-18 |
| Extended window | SPY | 1610 | 2018-11-01 → 2026-12-18 |

Free IEX history for XLK starts 2020-07-27, so the requested 2018 start cannot
be fully satisfied. The extended run still covers multiple regimes, including
the 2022 drawdown.

## Defect found and fixed during this review

`compute_regime()` converted an undefined slope (`NaN`) to **mean reversion**
with `fillna(False)`. The strategy therefore started trading once the SMA(63)
was available, roughly 10 daily bars before the dispatcher's own slope input
(SMA(63) plus a 10-bar lookback) existed. The strategy has a `min_bars` guard
of `63 + 10 + 2 = 75`, but that guard was applied only to the whole frame,
not to the per-bar warmup.

Fix:

- `compute_regime()` now labels an undefined slope as `unknown`.
- `generate_target_weights()` holds the prior target (initially cash) while the
  regime is `unknown`.
- New test: `test_adaptive_does_not_trade_before_regime_is_defined`.

Impact on the default 2026 window: full-window return moved from **+8.54%**
(the previously documented result) to **+3.52%**. The OOS report is unchanged
because the split (2026-09-08) is long after the warmup. The previous 2026
headline was therefore partly an artefact of trading on an undefined regime.

## Stage 1 — Default window (2026-01-01 → 2026-12-18)

Commands:

```bash
python -m research.strategies.adaptive_trading.cli --mode backtest --symbol XLK --use-cache
python -m research.strategies.adaptive_trading.cli --mode evidence --symbol XLK --use-cache
```

Full window (corrected, 243 bars):

| Metric | Strategy | SPY | XLK buy-and-hold |
|---|---:|---:|---:|
| Return | **+3.52%** | +6.44% | +16.62% |
| Max drawdown | -7.50% | -11.63% | -26.16% |
| Sharpe | 0.51 | 0.49 | 0.65 |
| Beta vs SPY | 0.189 | 1.00 | — |

- Final equity: **$10,351.55**; rebalance trades: **53**.
- Annualised alpha vs SPY: **+2.42%**.
- Regime bars: 119 trending, 52 mean-reversion, 72 unknown (warmup).

Evidence (IS 170 bars / OOS 73 bars, split 2026-09-08):

| Segment | Strategy | SPY | XLK buy-and-hold | Max DD | Trades |
|---|---:|---:|---:|---:|---:|
| In-sample | +2.32% | +12.71% | +29.78% | -1.50% | 16 |
| Out-of-sample | +0.80% | -5.06% | -10.44% | -7.50% | 37 |

- OOS inherits a 50% target weight at the split open.
- OOS regimes: 38 trending, 35 mean-reversion.
- OOS slippage sweep (0/5/10/25 bps): **+1.00% / +0.80% / +0.60% / +0.01%**.

The OOS return is positive, but it comes from a defensive ~0.2-beta position
during a falling quarter, not from a tested trend edge. The OOS window is only
73 bars.

## Stage 2 — Extended window (2020-07-27 → 2026-12-18)

Commands:

```bash
python -m research.strategies.adaptive_trading.cli --mode backtest --symbol XLK \
  --start 2018-01-01 --end 2026-12-18 --use-cache
python -m research.strategies.adaptive_trading.cli --mode evidence --symbol XLK \
  --start 2018-01-01 --end 2026-12-18 --use-cache
```

Full window (1609 bars, corrected):

| Metric | Strategy | SPY | XLK buy-and-hold |
|---|---:|---:|---:|
| Return | **+26.57%** | +124.99% | +214.87% |
| Max drawdown | -11.03% | -25.38% | -34.00% |
| Sharpe | 0.50 | 0.93 | 0.82 |
| Beta vs SPY | 0.222 | 1.00 | — |

- Final equity: **$12,657.22**; rebalance trades: **593**.
- Annualised alpha vs SPY: **+0.89%**.

Evidence (IS 1126 bars / OOS 483 bars, split 2025-01-17):

| Segment | Strategy | SPY | XLK buy-and-hold | Max DD | Trades |
|---|---:|---:|---:|---:|---:|
| In-sample | +24.48% | +83.04% | +115.62% | -11.03% | 408 |
| Out-of-sample | **+0.76%** | +21.70% | +43.77% | -9.16% | 183 |

- OOS slippage sweep (0/5/10/25 bps): **+1.58% / +0.76% / -0.05% / -2.43%**.
- Full-window sweep: +29.76% at 0 bps, +26.57% at 5 bps, +14.61% at 25 bps.
  Most of the cost difference comes from **daily maintenance rebalancing**, not
  from signal changes.

## Diagnostics

All diagnostics below use the corrected strategy.

| Diagnostic | 2026 window | Extended window |
|---|---:|---:|
| Average target weight | 10.6% | 18.5% |
| Average target weight after warmup | 15.0% | 19.3% |
| Bars at weight 0 (cash) | 191 / 243 (78.6%) | 1027 / 1609 (63.8%) |
| Bars at weight 1 (fully invested) | **0** | **13** |
| Trend-regime bars | 119 | 968 |
| Average target weight in trend regime | **0.0%** | **1.3%** |
| Target-weight changes | 13 | 113 |
| Rebalance trades | 53 | 593 |
| Regime-label changes | 6 | 46 |
| Warmup bars held in cash | 72 | 72 |
| First non-zero target | 2026-04-17 | 2020-11-05 |

### The trend layer is effectively inert

- The full history contains 59 RSI buy-crosses, but only **6** coincide with
  both an up-trending SMA pair and a `trending` regime. Those 6 events produce
  only 13 bars at 100% exposure in 5.4 years.
- In the 2026 window, **zero** trend entries occurred. There were 10 RSI
  buy-crosses and 119 trending-regime bars, but none overlapped.
- Reason: the trend layer requires an exact RSI cross at the same bar the
  dispatcher says "trending". Pullbacks deep enough to push RSI through 40
  often flatten the slow-SMA slope and move the dispatcher to
  mean-reversion; by the time the regime returns to trending, the cross is
  gone. The trend state is also reset on every regime switch.
- Consequence: "regime-switching trend + mean-reversion" is in practice a
  **low-exposure mean-reversion overlay**. The trend sleeve contributes almost
  nothing.

### Other defects / weak points

- **Warmup drag:** the first 72 bars (≈3.5 months) are in cash. That is
  reasonable for indicator warmup, but the reported return includes it and the
  early-window cash drag is not disclosed separately.
- **Daily exact-weight rebalancing:** the engine rebalances to the target weight
  every bar. 593 trades were generated from only 113 target-weight changes.
  A realistic implementation would use a no-trade band or drift threshold.
- **Wrong benchmark emphasis:** the headline compares a ~0.2-beta, cash-heavy
  strategy with 100% SPY. On the extended OOS it also loses badly to buy-and-hold
  XLK. Beta, exposure and a buy-and-hold benchmark should be reported together.
- **`regime_fast_window` is dead:** it is accepted, validated, documented and
  passed through, but `compute_regime()` never uses it. It enlarges the
  parameter surface without adding behaviour.
- **Signed direction is discarded:** the dispatcher uses `abs(slope)`, so a
  sharp downtrend is labelled "trending". The long-only trend sleeve then holds
  cash, which is safe, but the label no longer means what the docs imply.
- **Short single split:** the default window is one 2026 regime and the OOS is
  73 bars. That cannot support a conclusion about edge.

## Interpretation (exploratory)

- The corrected 2026 result is **+3.52%**, below both SPY (+6.44%) and XLK
  buy-and-hold (+16.62%). It looked defensive (max DD -7.50%) because it was
  mostly in cash.
- Over the available 2020-2026 history, the strategy returned **+26.57%**
  versus **+214.87%** for XLK buy-and-hold and **+124.99%** for SPY. It also had
  a lower Sharpe (0.50 vs 0.82 for XLK) and an OOS return of +0.76% against
  +43.77% for XLK.
- The one positive note is that it remains low-beta and shallow-drawdown.
  That is a risk-profile result, not evidence of a return edge.
- This is **not** decision-grade evidence. There is no frozen v2 parameter set,
  no walk-forward, no commissions/spread model, and no paper trading record.

## Next steps

See the enhancement roadmap in
[adaptive-trading.md](adaptive-trading.md) and decision
[0007](../decisions/0007-adaptive-v1-freeze-and-v2-enhancements.md).

- [Adaptive trading profile](adaptive-trading.md)
- [Backtest and evidence](../backtest-evidence.md)
- [Strategy 1 run record](strategy-1-run-2026-12-20.md)
