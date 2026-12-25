# 0005 Extended window and walk-forward OOS for strategy_1

Status: accepted for experimentation  
Date: 2026-12-20  
Source files: `core/strategy_1_config.py`, `backtest/strategy_1.py`, `tests/test_strategy_1.py`

## Decision

`strategy_1` now defaults to a 2018-01-01 → 2026-12-18 window and adds a
walk-forward OOS mode (currently `python -m backtest.cli --mode strategy1-validate`). The model parameters stay frozen at fast `10`, slow `63`,
5 bps slippage and 30% OOS tail. The OOS tail is divided into `--folds` equal
expanding folds (default 5). Each fold inherits the position held at its split
open but is funded with fresh capital.

## Why

The previous default window held only 243 daily bars in a single 2026 regime.
That is too little data to distinguish a real edge from noise, and too short to
support meaningful OOS splits. Extending the window gives the frozen rule
several distinct market periods to trade through. Walk-forward replaces one
lucky split with a distribution of OOS results.

This is **not** parameter calibration. No grid search or parameter selection was
added; changing 10/63 would require fitting on a separate tuning window and a
frozen decision record first.

## Consequences

- Default window start moves from 2026-01-01 to 2018-01-01 in both config and
  CLI.
- New `run_strategy_1_walk_forward()` and `format_walk_forward_report()`.
- New walk-forward CLI mode with `--folds` (default 5); after the block reorg
  this is `--mode strategy1-validate` (the internal dispatcher still accepts
  `walk-forward` as an alias).
- Each fold is compared with SPY and with buy-and-hold of the same ETF, using
  the same entry slippage and capital.
- Cross-fold 0/5/10/25 bps sweep reports the mean OOS return at each level.
- Cached Alpaca IEX daily bars for XLK and TECL start 2020-07-27; SPY starts
  2018-11-01. The requested 2018 start cannot be fully satisfied on the free
  IEX feed.

## Caveats

- With a 30% tail over ~1600 bars, the five folds cover roughly 2025-01 to
  2026-12. This is multiple periods, not a decade of OOS.
- Equal-weight fold means are not a compounded portfolio equity curve; each fold
  is an independent, freshly funded test.
- A backtest remains exploratory until paired with a paper record.

## Related

- [Strategy 1](../profiles/strategy-1.md)
- [Backtest and evidence](../backtest-evidence.md)
- [Research rule](../strategies.md)
