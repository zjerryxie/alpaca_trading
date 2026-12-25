# 0007 Adaptive v1 freeze, warmup fix and v2 enhancement gate

Status: accepted for experimentation  
Date: 2026-12-22  
Source files: `research/strategies/adaptive_trading/strategy.py`, `tests/test_adaptive_trading.py`

## Decision

- Keep the adaptive profile's v1 numeric defaults frozen.
- Fix only the warmup correctness defect: an undefined slow-SMA slope is now
  labelled `unknown`, and the strategy holds its prior target (initially cash)
  until the slope exists. This does not change any frozen parameter.
- Do not adopt new parameters based on the 2026-12-22 review. The existing
  in-sample and OOS windows have now been used for design analysis, so they
  cannot be reused as evidence for a tuned v2.
- The v2 ideas in the profile roadmap are hypotheses. Implementing and
  evaluating them requires a separate frozen config, a new holdout, and a new
  decision record.

## Why

The 2026-12-22 review found:

1. `compute_regime()` treated an undefined slope as mean-reversion, so the
   strategy traded about 10 bars before its own regime input existed. Fixing
   this moved the default 2026 full-window result from +8.54% to +3.52%. The
   OOS split is after the warmup, so OOS results are unchanged.
2. The trend sleeve is effectively inert: 6 entry events and 13 bars at 100%
   exposure over 1609 bars; zero entries in the 2026 window.
3. The strategy averaged only 18.5% target weight over the extended history and
   underperformed XLK buy-and-hold in both windows.
4. Daily exact-weight rebalancing produced 593 trades from 113 target-weight
   changes, making costs material.

These are design and evidence problems, not parameter-calibration problems.
Changing windows or thresholds now would fit the same observed data.

## Consequences

- `compute_regime()` returns `unknown` during warmup; `generate_target_weights()`
  holds cash until the first valid regime.
- New test `test_adaptive_does_not_trade_before_regime_is_defined`.
- The 2026-12-22 run record supersedes the earlier exploratory 2026 headline.
- No execution adapter was added; no orders were submitted.
- The v2 roadmap is documented in
  [adaptive-trading.md](../profiles/adaptive-trading.md).

## v2 acceptance gate

Before a v2 result can be called evidence, it needs:

1. a frozen parameter/design set,
2. a fresh out-of-sample window or walk-forward folds not used to design v2,
3. realistic costs (commission/spread/slippage),
4. buy-and-hold of the same ETF, SPY and cash benchmarks,
5. a paper record with reconciled limit-only orders.

## Caveats

- This decision freezes v1 only as a research baseline. It is not an endorsement
  of v1 as a tradable strategy.
- The free IEX history for XLK starts 2020-07-27, so "extended" still means only
  about 5.4 years.
- A bug fix is not parameter selection, but the corrected results are still
  exploratory because the same data was already inspected.

## Related

- [Adaptive trading profile](../profiles/adaptive-trading.md)
- [Adaptive run record 2026-12-22](../profiles/adaptive-trading-run-2026-12-22.md)
- [Backtest and evidence](../backtest-evidence.md)
- [Decision 0005: extended window and walk-forward OOS](0005-walk-forward-oos.md)
