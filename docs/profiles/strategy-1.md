# Strategy 1: TECL Single-ETF SMA Crossover

Status: active research workflow, paper-capable (Alpaca paper only)  
Last reviewed: 2026-12-25  
Source files: `core/strategy_1_config.py`, `backtest/strategy_1.py`, `paper_trading/strategy_1.py`

## Summary

`strategy_1` is a named workflow for one simple idea:

> Hold the selected ETF when its 2-week average is above its 3-month average;
> otherwise stay in cash.

The default symbol is TECL, but the CLI accepts any Alpaca-supported ETF, for
example `--symbol XLK`. The workflow uses daily bars, one symbol, the existing
SMA crossover strategy, the existing next-bar-open backtest engine, and an
Alpaca paper-only limit-order adapter.

It has three explicit stages:

1. **Research** — IS-only parameter search. Diagnostic, not evidence.
2. **Validate** — walk-forward OOS on the frozen parameters.
3. **Paper** — latest frozen signal sent as capped limit orders to Alpaca paper.

No stage changes model parameters automatically. A research winner must be
copied into frozen config/code before validation or paper use.

## Windows

| Parameter | Value | Meaning |
|---|---:|---|
| `fast_window` | 10 daily bars | about 2 weeks |
| `slow_window` | 63 daily bars | about 3 months |
| `walk_forward_folds` | 5 | equal expanding OOS folds in walk-forward mode |

The numbers are **trading bars**, not calendar days:

- 2 weeks x 5 trading days = 10
- 3 months x 21 trading days = 63

They make sense as a conventional fast/slow starting point. They are not magic
numbers. TECL is volatile, so a 10/63 crossover can produce noisy whipsaws. Do
not tune these windows on the same window used to report the result.

## Backtest window

Default:

```text
2018-01-01 through 2026-12-18, inclusive
```

The longer window exists so walk-forward OOS spans multiple market regimes.
The earlier `2026-01-01` start was a single-regime year and too short for
parameter research.

The end date is converted to end-of-day UTC so the December 18 daily bar is
included.

## CLI

```bash
python -m backtest.cli --mode strategy1-research --symbol XLK
python -m backtest.cli --mode strategy1-validate --symbol XLK --folds 5
python -m backtest.cli --mode strategy1-evidence --symbol XLK
python -m paper_trading.cli --strategy strategy_1 --symbol XLK --dollars 1000
python -m backtest.cli --mode strategy1 --use-cache
python -m backtest.cli --mode strategy1-validate --use-cache
```

The CLI names are `strategy1-validate` and `strategy1-research`; internally
`run_strategy1_workflow()` still accepts `validate` and `walk-forward` as
aliases. `strategy1` remains a single full-window diagnostic.

Useful overrides:

```bash
python -m backtest.cli --mode strategy1 \
  --symbol TECL \
  --benchmark SPY \
  --fast 10 \
  --slow 63 \
  --start 2018-01-01 \
  --end 2026-12-18 \
  --capital 10000 \
  --slippage-bps 5

python -m paper_trading.cli --strategy strategy_1 \
  --symbol TECL --dollars 1000
```

`research` ranks IS candidates; it does not evaluate OOS and does not write
config. `validate` is walk-forward OOS on frozen parameters. `evidence` is the
single-split IS/OOS report with a slippage sweep. `paper` submits only limit
orders through the broker adapter and uses the isolated journal
(`logs/strategy_1/orders.jsonl`).

## Out-of-sample evidence

`--mode strategy1-evidence` reserves the tail fraction of the window for OOS testing.

```bash
python -m backtest.cli --mode strategy1-evidence --symbol TECL --oos-ratio 0.30
python -m backtest.cli --mode strategy1-evidence --symbol XLK --oos-ratio 0.30
```

Defaults:

| Setting | Value |
|---|---:|
| `oos_ratio` | 0.30 |
| Split | last ~30% of daily bars |
| OOS start | inherits last IS target, filled at split open |
| Indicators | computed on full window, earlier bars used only for SMA warmup |
| Sweep | 0 / 5 / 10 / 25 bps on OOS |

## Research stage (IS only)

`--mode strategy1-research` searches a small grid of fast/slow SMA windows on the IS slice
only. The default research grid is fast `5,10,15,20` and slow `40,50,63,100,126`.
It ranks candidates by IS Sharpe and prints top candidates, rejected candidates,
the best IS candidate and the currently frozen configuration.

- This is a **diagnostic**, not evidence.
- The OOS tail is reserved and never used for scoring.
- Research never writes config. To adopt a winner, deliberately edit
  `Strategy1Config` / CLI defaults, record the decision, then run validation.
- A single best Sharpe can be noise. Prefer a plateau of neighboring windows and
  keep the number of tested candidates small.

## Walk-forward validation (OOS)

`--mode strategy1-validate` keeps the parameters frozen and splits the OOS tail into
`--folds` equal, expanding folds (default 5).

- The IS window grows by one fold at a time; the OOS folds never overlap.
- Signals are computed once on the full window, so each fold keeps its SMA
  warmup from earlier bars. Only the fold's OOS bars are evaluated.
- Each fold inherits the target position held at its split open, filled at that
  open. Each fold is funded with the same fresh capital, so returns are
  comparable across folds and against the slippage sweep.
- Every fold reports the strategy against both **SPY** and **buy-and-hold of the
  same ETF**. Buy-and-hold uses the same entry slippage and capital.
- The summary is an equal-weight mean across folds: mean/median/worst/best OOS
  return, mean excess vs SPY and vs buy-and-hold, and the count of folds ahead
  of each benchmark.
- The slippage sweep reruns all folds at 0 / 5 / 10 / 25 bps and reports the
  mean OOS return at each level.

Walk-forward is validation, not calibration: no parameter is fitted or selected
in this stage. Use it to see whether the frozen rule holds across several OOS
periods.

Why not simply run the engine on the OOS slice? A 63-day SMA needs 63 prior
daily bars. A bare OOS slice would leave too few bars to trade. This workflow
computes SMA signals once on the full window, then evaluates only the OOS bars.
Earlier bars are available at decision time, so this is not lookahead.

The OOS report carries the last in-sample target position into the first OOS
open. If the strategy was long at the split, it buys at that open and then
follows OOS signals. This avoids a false "flat start" result.

Use the same frozen `fast`, `slow`, `start`, `end`, `capital` and `slippage-bps`
values for both symbols. Do not tune windows after seeing OOS results.

## Data behavior

By default the workflow fetches exact-window daily bars from Alpaca and caches
them under:

```text
data/strategy_1/{SYMBOL}_1Day.parquet
```

With `--use-cache`, it reads those cached files. If all bars are cached, no
Alpaca credentials are needed. If data is missing, it fetches from Alpaca, which
requires `.env` credentials.

The cache path is gitignored by the `data/*.parquet` rule.

## Engine behavior

- Single ETF, long-or-cash only.
- Signal at bar close; fill at next bar open.
- Slippage default: 5 bps.
- Benchmark: SPY by default.
- Initial capital: $10,000 by default.
- No commissions are modeled in backtests.
- Backtest/evidence/validation submit no orders.
- Paper mode submits limit orders only, with per-order dollar caps,
  idempotent IDs and journaling through `AlpacaBroker`.
- Paper mode is gated to Alpaca paper; live unlocking is not part of this workflow.

## Caveats

- TECL is a 3x leveraged ETF; backtest prices reflect that, but the engine does
  not model borrow costs, fees or tax.
- A backtest is exploratory until paired with OOS evidence, realistic costs, a
  benchmark and a paper record.
- Walk-forward adds multiple OOS windows but still tests one frozen rule; it is
  not parameter calibration and not a paper record.
- Research ranking can overfit IS. Do not promote a research winner without a
  separate untouched validation result.
- This workflow is paper-only for execution; no live-order path is provided.

## Related

- [Run record: 2026-12-20 XLK](strategy-1-run-2026-12-20.md)
- [Strategies](../strategies.md)
- [Backtest and evidence](../backtest-evidence.md)
- [Data](../data.md)
- [Runbook](../runbook.md)
