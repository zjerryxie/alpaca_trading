# Backtest and Evidence

Status: canonical  
Last reviewed: 2026-12-22  
Source files: `backtest/engine.py`, `backtest/evidence.py`, `backtest/portfolio_engine.py`, `research/strategies/mtf_rsi_pullback/backtest.py`

## Summary

Backtests are exploratory simulations. The engines avoid lookahead by making a
decision at one bar's close and filling at the next bar's open with slippage.
Evidence tooling adds an out-of-sample split, benchmark comparison and a
slippage sweep.

A result is not decision-grade until it has:

1. a frozen parameter set,
2. an out-of-sample window,
3. realistic costs/slippage,
4. a benchmark,
5. a paper record.

The code supplies mechanical pieces 2–4. You must assemble 1 and 5 honestly.
Formal promotion thresholds and the go/no-go decision record are defined in
[Validation gates](../governance/validation-gates.md).

## Single-symbol engine

`BacktestEngine.run()`:

1. Calls `strategy.generate_signals(df)`.
2. Shifts signals by one bar: `signal.shift(1)`.
3. On `sig == 1` and flat, buys with all cash at `open * (1 + slippage_rate)`.
4. On `sig == -1` and long, sells all shares at `open * (1 - slippage_rate)`.
5. Marks equity to that bar's `close`.

Default slippage is `5 bps`. Initial capital is usually `10_000`.

Report fields:

- total return,
- final equity,
- Sharpe ratio (`sqrt(252)` annualization),
- max drawdown,
- trade count,
- benchmark return,
- excess return,
- beta,
- annualized alpha.

Benchmark closes are reindexed to the strategy index with `ffill().bfill()`.
Beta/alpha are computed only when the aligned benchmark variance is positive.

## Evidence tooling

`backtest/evidence.py`:

- `split_oos(df, oos_ratio)` — positional tail split; default OOS ratio `0.3`.
- `slippage_sweep()` — reruns the same strategy at `0, 5, 10, 25 bps`.
- `run_evidence()` — returns in-sample report, OOS report and OOS sweep.

The split is positional, not calendar-based. The sweep changes only costs; it
must not be used to choose parameters on the reporting window.

## Portfolio engine

`PortfolioBacktestEngine`:

- Takes `{symbol: OHLCV frame}` and a `PortfolioStrategy`.
- Rebalances every `rebalance_every` bars, except the final bar.
- Computes weights at bar T using history up to T.
- Executes pending deltas at bar T+1 open.
- Sells before buys to release cash.
- Tracks fractional shares internally for smooth equity accounting.
- Applies slippage to open prices.
- Reports return, final equity, Sharpe, max drawdown, rebalance count and
  benchmark excess.

It does **not** compute beta/alpha. Residual weight stays as cash in this
engine; BIL parking belongs to the execution-layer `PortfolioRebalancer`.

## MTF profile engine

`research/strategies/mtf_rsi_pullback/backtest.py` models the isolated
Daily-trend + 4H-RSI strategy:

- Decisions at 4H bar close execute at the next 4H bar open.
- ATR stop-losses and take-profits are checked on subsequent bars.
- If stop and target are both touched in one bar, stop-loss is checked first.
- Gap-down stops fill at `open`, conservatively.
- Entries are capped by `max_concurrent_positions`.
- Entry priority is deepest prior RSI pullback, then symbol.
- Trade records include `exit_reason`:
  `stop_loss`, `trailing_stop`, `take_profit`, `rsi_exit`, `end_of_test`.
- Reports include win rate and profit factor in addition to standard metrics.

In `run_mtf_evidence()`:

- The OOS split timestamp is chosen from the 4H timeline.
- Daily bars before the split are retained for indicator warmup
  (SMA200/EMA50).
- OOS trade evaluation and equity accounting start strictly at the split.
- The OOS slippage sweep uses the same frozen config.

## strategy_1 evidence

`backtest/strategy_1.py` adds a simpler OOS mode for the single-ETF SMA
workflow:

```bash
python -m backtest.cli --mode strategy1-evidence --symbol TECL
python -m backtest.cli --mode strategy1-evidence --symbol XLK
```

It uses `split_oos()` from `backtest/evidence.py` with the tail `oos_ratio`
(default `0.30`). Signals are computed on the full window first, then the IS and
OOS sub-frames reuse those signals. This prevents a 63-day SMA from losing its
warmup history. The last IS target position is filled at the first OOS open, so
a carried long position is not ignored. The slippage sweep reruns only the OOS
frame at `0/5/10/25 bps`.

`--mode strategy1-validate` (`run_strategy_1_walk_forward()`)
keeps the same frozen parameters and divides the OOS tail into `--folds` equal
expanding folds. Each fold is evaluated only on its own OOS bars, inherits the
position held at its split open, and starts from the same fresh capital. Results
are reported per fold and as an equal-weight summary against SPY and
buy-and-hold of the same ETF, plus a cross-fold slippage sweep. The default
window is `2018-01-01` to `2026-12-18` so the folds span multiple regimes. No
parameter is fitted in this mode.

`--mode strategy1-research` (`run_strategy_1_research()`) is the separate calibration
stage. It searches a small fast/slow grid on IS bars only, ranks by IS Sharpe,
and reserves the OOS tail. It never writes config. A candidate must be
deliberately frozen before `strategy1-validate` or `paper_trading.cli --strategy strategy_1` uses it.

## Cost model limits

- Slippage is modeled; commissions and exchange fees are not.
- Parquet cache freshness matters. Use `--use-cache` only when intentional.
- Benchmark alignment uses forward/backward fill and can mask missing days.
- Root portfolio backtest uses fractional shares; live orders are whole-share.
- A profile backtest is still experimental until paired with a paper record.

## Warmup, exposure and turnover traps

The 2026-12-22 adaptive review highlighted three traps that apply to any
profile (see the [run record](profiles/adaptive-trading-run-2026-12-22.md)):

- **Warmup regimes must be explicit.** Do not let an undefined indicator fall
  through to a default regime. Label warmup `unknown` and hold cash; otherwise
  the strategy can trade before its own inputs exist.
- **Report exposure and beta.** A strategy that averages 10–20% invested and is
  mostly cash can look "defensive" while beating SPY in a falling window, yet
  trail buy-and-hold of the same asset over a full cycle. Report average target
  weight, cash fraction and beta next to returns.
- **Trade counts include maintenance rebalancing.** A weight engine that resets
  to the exact target every bar can generate hundreds of trades from a handful
  of signal changes. Add a no-trade band or drift threshold before attributing
  cost drag to the signal.

## Recommended workflow

1. Stage the idea in `research/`; run IS-only research (`--mode strategy1-research` for strategy_1) if parameter selection is needed.
2. Copy the chosen parameters into `core/` config/code deliberately and freeze them.
3. Run validation (`--mode strategy1-validate`, walk-forward OOS) or evidence (`--mode strategy1-evidence` / `--mode evidence`) with a benchmark.
4. Inspect OOS and the slippage sweep. Do not tune parameters afterward.
5. Run paper trading (`python -m paper_trading.cli`) with the same parameters.
6. Reconcile the journal and compare fills where possible.
7. Only then discuss the result as evidence, and still call it exploratory.

See [Runbook](runbook.md).

## Related

- [Strategies](strategies.md)
- [Testing](testing.md)
- [MTF RSI Pullback profile](profiles/mtf-rsi-pullback.md)
