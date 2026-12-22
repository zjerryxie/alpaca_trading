# Adaptive Trading Profile

Status: experimental research workflow, backtest/evidence only (no order submission)  
Last reviewed: 2026-12-22  
Source files: `profiles/adaptive_trading/`

## Summary

`adaptive_trading` is a two-layer regime-switching strategy:

1. **Dispatcher (regime)** — decides whether the market looks **trending** or **mean-reverting/range**.
2. **Underlying strategy** — runs a trend rule in trending regimes and a mean-reversion band rule in range regimes.

It is isolated from the root SMA/momentum stack and from `strategy_1`. It reuses the existing Alpaca data downloader/cache pattern and the project backtest/report conventions.

This is a research prototype, not a track record and not live-trading code.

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

## Backtest / evidence behavior

- Daily bars, single symbol, next-bar-open execution.
- Weight-based backtest (supports partial allocations for mean-reversion layer).
- Slippage default: 5 bps.
- No commissions/fees/taxes modeled.
- OOS split uses the same warmup pattern as other profiles: indicators computed on full window; OOS accounting starts at split and carries the prior target weight.
- No market orders and no paper/live order submission.

## CLI

```bash
# data check (uses cached bars; downloads via Alpaca paper keys if needed)
python -m profiles.adaptive_trading.cli --mode check-data --symbol XLK --use-cache

# full-window backtest
python -m profiles.adaptive_trading.cli --mode backtest --symbol XLK --use-cache

# out-of-sample evidence + slippage sweep
python -m profiles.adaptive_trading.cli --mode evidence --symbol XLK --use-cache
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

## Observed exploratory run (not evidence)

Window: 2026-01-01 to 2026-12-18 (243 daily bars), $10,000, 5 bps, SPY benchmark, default params. Data from Alpaca paper market-data API; no orders placed.

| Symbol | Full return | Max DD | Rebalances | SPY | OOS return (30% split) | OOS max DD | OOS vs SPY (-5.06%) |
|---|---:|---:|---:|---:|---:|---:|---:|
| XLK | +8.54% | -7.50% | 64 | +6.44% | +0.80% | -7.50% | +5.86% |
| TECL | +9.36% | -15.88% | 37 | +6.44% | -9.40% | -14.52% | -4.34% |

3-month slice (2026-09-18 to 2026-12-18, 65 bars, XLK only, carried prior 50% weight): +0.61%, max DD -7.50%, 29 actions (15 buys/14 sells), while XLK buy-and-hold was -11.25% and SPY -4.50%.

Interpretation: XLK looked smoother and defensive; TECL failed OOS. The strategy is more active than SMA crossover (higher slippage/fee sensitivity). Results are exploratory only.

## Caveats

- Dispatcher can mislabel regimes; wrong regime => wrong tool.
- Mean-reversion can fail in strong trends; trend-following can whipsaw in ranges.
- Many parameters create overfitting risk. Freeze params before OOS.
- One OOS split is not walk-forward validation.
- Weight rebalances can be frequent; model real costs before trusting.
- No live/paper execution adapter yet. Adding execution must follow project safety rules (limit orders only, caps, idempotency, journal, reconcile, paper gate).

## Related

- [Strategies](../strategies.md)
- [Backtest and evidence](../backtest-evidence.md)
- [Execution safety](../execution-safety.md)
- [Runbook](../runbook.md)
- [Strategy 1](strategy-1.md)
- [MTF RSI Pullback profile](mtf-rsi-pullback.md)
