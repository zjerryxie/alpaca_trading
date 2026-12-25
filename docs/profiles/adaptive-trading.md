# Adaptive Trading Profile

Status: experimental research workflow, paper-data backtest/evidence only (no order submission)  
Last reviewed: 2026-12-22  
Source files: `research/strategies/adaptive_trading/`  
Run record: [2026-12-22 XLK run](adaptive-trading-run-2026-12-22.md)  
PDF: [adaptive_trading_review.pdf](../latex/adaptive_trading_review.pdf)

## Summary

`adaptive_trading` is a two-layer regime-switching strategy:

1. **Dispatcher (regime)** — decides whether the market looks **trending** or **mean-reverting/range**.
2. **Underlying strategy** — runs a trend rule in trending regimes and a mean-reversion band rule in range regimes.

It is isolated from the root SMA/momentum stack and from `strategy_1`. It reuses the existing Alpaca data downloader/cache pattern and the project backtest/report conventions.

This is a research prototype, not a track record and not live-trading code.

The 2026-12-22 review found two material issues: the corrected one-year
backtest is weaker than the earlier headline, and the trend layer almost never
activates. See [Critical findings](#critical-findings) and the
[run record](adaptive-trading-run-2026-12-22.md).

## Layer 1 — Dispatcher

The dispatcher uses the slope of the slow SMA:

```text
slow_sma = SMA(close, regime_slow_window)
slope = abs(slow_sma / slow_sma[lookback bars ago] - 1)

if slope >= regime_slope_threshold:
    regime = TRENDING
else:
    regime = MEAN_REVERSION
```

Default: `regime_fast_window=20` (reserved), `regime_slow_window=63`, `regime_slope_lookback=10`, `regime_slope_threshold=1%`.

Interpretation: a clearly sloped slow average means trend; a flat slow average means range/noise.

While the slow SMA or its lookback is still warming up, the slope is `NaN`.
The dispatcher now labels those bars **`unknown`** and the strategy holds its
prior target (initially cash). It must not silently trade as a range strategy
before the slope exists. `regime_fast_window` is currently unused by the
dispatcher.

## Layer 2A — Mean reversion (range regime)

Uses a rolling mean and standard-deviation band around a base stock/cash allocation.

```text
mean = SMA(close, mean_window)
upper = mean + band_std_mult * std
lower = mean - band_std_mult * std

base allocation = 50% stock / 50% cash   (default)

price < lower band  => target 80% stock / 20% cash  (buy low)
price > upper band  => target 20% stock / 80% cash  (sell high)
middle              => target 50% stock / 50% cash
```

Defaults: `mean_window=20`, `band_std_mult=2.0`, `base_stock_pct=0.50`, `tilt_pct=0.30`.

The backtest rebalances to the target weight at the next bar open.

## Layer 2B — Trending regime

Uses SMA trend + RSI timing (long-only / cash):

```text
Buy/long  when fast SMA(10) > slow SMA(63) AND RSI(14) crosses up through 40
Exit/cash when fast SMA(10) < slow SMA(63) OR RSI(14) crosses down through 70
```

Defaults: `trend_fast_window=10`, `trend_slow_window=63`, `rsi_period=14`, `rsi_buy=40`, `rsi_sell=70`.

When the regime switches away from trend, the trend position state is reset.

This entry is an exact event condition: the RSI cross must occur on a bar that
is also classified `trending` and uptrending. In practice that almost never
happens (see [Critical findings](#critical-findings)); the trend sleeve is
effectively dormant.

## Backtest / evidence behavior

- Daily bars, single symbol, next-bar-open execution.
- Weight-based backtest (supports partial allocations for mean-reversion layer).
- Slippage default: 5 bps.
- No commissions/fees/taxes modeled.
- OOS split uses the same warmup pattern as other profiles: indicators computed on full window; OOS accounting starts at split and carries the prior target weight.
- Warmup bars with an `unknown` regime hold cash; the first valid target weight
  is around bar 73 (SMA 63 plus slope lookback 10).
- The engine rebalances **every bar** to the exact target weight. There is no
  no-trade band, so trade counts include daily maintenance rebalances as well as
  signal changes.
- No market orders and no paper/live order submission.

## CLI

```bash
# data check (uses cached bars; downloads via Alpaca paper keys if needed)
python -m research.strategies.adaptive_trading.cli --mode check-data --symbol XLK --use-cache

# full-window backtest
python -m research.strategies.adaptive_trading.cli --mode backtest --symbol XLK --use-cache

# out-of-sample evidence + slippage sweep
python -m research.strategies.adaptive_trading.cli --mode evidence --symbol XLK --use-cache
```

Useful flags:

```text
--symbol XLK|TECL|...
--start 2026-01-01 --end 2026-12-18
--regime-slow 63 --regime-slope-lookback 10 --regime-slope-threshold 0.01
--mean-window 20 --band-std 2.0 --base-stock-pct 0.50 --tilt-pct 0.30
--trend-fast 10 --trend-slow 63 --rsi-period 14 --rsi-buy 40 --rsi-sell 70
--capital 10000 --slippage-bps 5 --oos-ratio 0.30
```

## Latest paper-data backtest (2026-12-22, not evidence)

Data: Alpaca **paper** credentials / IEX daily bars. No orders were submitted;
the profile has no execution adapter. Full detail is in the
[run record](adaptive-trading-run-2026-12-22.md).

Default window 2026-01-02 → 2026-12-18 (243 bars, corrected):

| Metric | Strategy | SPY | XLK buy-and-hold |
|---|---:|---:|---:|
| Return | **+3.52%** | +6.44% | +16.62% |
| Max drawdown | -7.50% | -11.63% | -26.16% |
| Sharpe | 0.51 | 0.49 | 0.65 |
| Beta vs SPY | 0.189 | 1.00 | — |

- Rebalance trades: 53; final equity: $10,351.55.
- OOS (split 2026-09-08, 73 bars): **+0.80%** vs SPY -5.06% and XLK buy-and-hold
  -10.44%; max DD -7.50%.
- OOS slippage sweep (0/5/10/25 bps): +1.00% / +0.80% / +0.60% / +0.01%.

Extended window 2020-07-27 → 2026-12-18 (1609 bars, corrected):

| Metric | Strategy | SPY | XLK buy-and-hold |
|---|---:|---:|---:|
| Return | **+26.57%** | +124.99% | +214.87% |
| Max drawdown | -11.03% | -25.38% | -34.00% |
| Sharpe | 0.50 | 0.93 | 0.82 |
| Beta vs SPY | 0.222 | 1.00 | — |

- OOS (split 2025-01-17, 483 bars): **+0.76%** vs SPY +21.70% and XLK
  buy-and-hold +43.77%; max DD -9.16%.
- OOS slippage sweep (0/5/10/25 bps): +1.58% / +0.76% / -0.05% / -2.43%.

The previously documented 2026 full-window result (+8.54%) is superseded. A
warmup defect let the strategy trade for ~10 bars before the regime slope was
defined; correcting it changed the 2026 result to +3.52%. The OOS numbers are
unchanged because the split is after the warmup.

## Critical findings

1. **The trend sleeve is effectively inert.** Over the extended history, only
   6 of 59 RSI buy-crosses coincided with a `trending` regime and uptrend; those
   produced 13 bars at 100% exposure in 5.4 years. In 2026 there were **zero**
   trend entries despite 119 trending-regime bars.
2. **The strategy is mostly cash.** Average target weight was 18.5% over the
   extended history and 10.6% in 2026. It held weight 0 on 63.8% / 78.6% of bars.
3. **The SPY comparison flatters the low-beta result.** The correct primary
   benchmark is buy-and-hold of the same ETF (plus SPY and cash). The strategy
   underperformed XLK buy-and-hold in both windows.
4. **Turnover is dominated by maintenance rebalancing.** The engine rebalanced
   daily to the exact target: 593 trades from 113 target-weight changes over
   1609 bars. Cost sensitivity is large (0 bps +29.76% vs 25 bps +14.61%).
5. **Warmup is now honest but still a drag.** The first 72 bars are cash and
   are included in reported returns; the report should disclose this or start
   measurement after warmup.
6. **The dispatcher uses absolute slope.** A sharp downtrend is labelled
   `trending`; the long-only trend sleeve then sits in cash. The direction is
   discarded even though it matters for the regime label.

## Enhancement roadmap (v2, proposed, not implemented)

The 2026-12-22 review intentionally did **not** tune new parameters on the same
data. The following are design hypotheses that require a frozen v2 config and a
new holdout (see decision
[0007](../decisions/0007-adaptive-v1-freeze-and-v2-enhancements.md)).

1. **Repair the trend layer.**
   - Use a state condition (e.g. uptrend plus RSI above a recovery level) rather
     than requiring an exact cross to coincide with the regime label.
   - Do not reset trend state solely because the dispatcher flipped; manage the
     long position with a unified exit rule.
   - Consider running the trend and mean-reversion sleeves continuously and
     letting the dispatcher size them, instead of switching tool and forcing an
     exit/re-entry.
2. **Make the dispatcher direction-aware and sticky.**
   - Use signed slope: uptrend / downtrend / range.
   - Add hysteresis (different enter/exit thresholds) and a minimum dwell time
     to cut label churn (46 label changes in 1609 bars).
   - Remove or actually use `regime_fast_window`.
3. **Control turnover.**
   - Add a no-trade band (target vs current weight or drift threshold) and only
     rebalance when the signal changes or the drift is material.
   - Count and report signal trades separately from maintenance rebalances.
   - Model commissions, spread and fees, not just slippage.
4. **Benchmark honestly.**
   - Always report XLK buy-and-hold, SPY, beta, average exposure and cash drag
     alongside the strategy. Treat risk-adjusted and beta-adjusted comparison
     as primary.
5. **Strengthen the evidence.**
   - Extend the default window (as `strategy_1` did) and add walk-forward folds;
     a single 30% tail split is not enough.
   - Evaluate on multiple ETFs/sectors and multiple regimes, and freeze a
     parsimonious parameter set before any OOS run.
   - Add an IS-only `research` mode and decision record for v2 parameters.
6. **Seed exposure deliberately.** Either start reporting after warmup, or
   define an explicit base allocation at the first valid bar; do not count
   warmup cash as strategy performance without disclosing it.
7. **Risk overlays only after the core works.** Volatility targeting, ATR
   stops or a drawdown circuit breaker are candidates, but add them only with a
   frozen parameter set and fresh holdout.
8. **Execution last.** Once v2 is validated on paper, add an Alpaca paper
   adapter following project safety: limit orders only, dollar caps,
   idempotency, journal and reconciliation. Do not add execution to an
   unvalidated rule set.

## Caveats

- Dispatcher can mislabel regimes; wrong regime => wrong tool.
- Mean-reversion can fail in strong trends; trend-following can whipsaw in ranges.
- Many parameters create overfitting risk. Freeze params before OOS.
- One OOS split is not walk-forward validation.
- Weight rebalances can be frequent; model real costs before trusting.
- The trend sleeve is currently dormant; the profile effectively trades a
  low-exposure mean-reversion overlay.
- No live/paper execution adapter yet. Adding execution must follow project safety rules (limit orders only, caps, idempotency, journal, reconcile, paper gate).

## Related

- [Run record 2026-12-22](adaptive-trading-run-2026-12-22.md)
- [Decision 0007: adaptive v1 freeze and v2 enhancements](../decisions/0007-adaptive-v1-freeze-and-v2-enhancements.md)
- [Strategies](../strategies.md)
- [Backtest and evidence](../backtest-evidence.md)
- [Execution safety](../execution-safety.md)
- [Runbook](../runbook.md)
- [Strategy 1](strategy-1.md)
- [MTF RSI Pullback profile](mtf-rsi-pullback.md)
