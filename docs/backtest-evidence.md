# Backtest and Evidence

Status: canonical  
Last reviewed: 2027-01-01
Source files: `backtest/engine.py`, `backtest/evidence.py`, `backtest/portfolio_engine.py`, `research/strategies/mtf_rsi_pullback/backtest.py`, `governance/data/policy.json`

## Summary

Backtests are exploratory simulations. The engines avoid lookahead by making a
decision at one bar's close and filling at the next bar's open with slippage.
Evidence tooling adds an out-of-sample split, benchmark comparison and a
slippage sweep.

A result is not decision-grade until it has:

1. a registered portfolio allocation/tolerance and approved pipeline risk budget,
2. a reproducible security-selection and strategy/model specification,
3. an IS-only calibration log and frozen full design,
4. an untouched out-of-sample window,
5. realistic costs/slippage, allocation-matched benchmark and risk-limit assessment,
6. a paper record with forward risk monitoring and breach/alert review.

The code supplies mechanical backtest pieces; governance requires operators to
record calibration, freeze, OOS risk events and paper evidence honestly. Automated
risk alert delivery is not yet implemented merely by this policy.
Formal promotion thresholds and the go/no-go decision record are defined in
[Validation gates](../governance/validation-gates.md). Quantitative
researcher/strategist work also follows the
[Quantitative Researcher Checklist](../governance/quant-researcher-checklist.md)
for factor/signal diagnostics, net simulation, attribution and implementation
shortfall; that checklist applies only to quantitative research, not
macro/discretionary or other researchers, and its starting references do not
replace formal gate thresholds.

Data used for evidence must follow the repository
[Data policy](../governance/data-policy.md): approved source collection,
cleaning, normalization, a pre-registered chronological split into calibration /
validation / out-of-sample, explicit data-usage assignment, backup and recorded
storage. Assignments bind calibration to fitting/IS diagnostics, validation to
one pre-registered selection pass per design (not Gate 2 evidence), and
out-of-sample to a single frozen Gate 2 evaluation after full design freeze.
OOS success does not approve product deployment directly; forward paper data
(Gate 3), live production data (Gate 4 incubation and Gate 5 production
monitoring) follow. The existing `split_oos()`
helper is two-way legacy evidence; new formal designs must add the validation
partition or a documented nested walk-forward equivalent, and must record the
split and assignment manifests before fitting. See
[Decision 0012](decisions/0012-data-usage-assignments.md).

## Why our backtest gates differ from generic industry backtests

Financial validation data is not like non-financial data such as image data or
social-media text data. Those datasets typically contain many exchangeable
samples from a stable distribution, where random train/test splits and offline
accuracy metrics estimate generalization to unseen samples. Financial markets
contain one non-stationary, serially dependent realized path per instrument,
with low signal-to-noise, regime shifts, adaptive participants, point-in-time
and survivorship hazards, and labels that overlap across time. Execution costs,
capacity, slippage, liquidity and live operational behavior are part of the
result, not footnotes.

That is why our gates are intentionally different from generic industry
backtest gates. They require chronological splits with purge/embargo (never a
random shuffle), pre-registered trials and multiple-testing/trial accounting,
single pre-registered validation selection, and a single-use OOS window after
full design freeze. They also require realistic next-bar fills and cost sweeps,
risk limits and stress testing, forward paper trading on new data, live
small-capital incubation, and Gate 5 continuing production monitoring with a
kill switch and demotion path. A headline Sharpe from a reused holdout, a
best-of-many parameter search without trial disclosure, or a single historical
backtest is not decision-grade evidence here; a backtest pass is not a
permanent certificate because alpha can decay and operations can fail.

See [Validation gates](../governance/validation-gates.md#why-financial-validation-differs-from-non-financial-data-and-industry-backtest-gates),
[Data policy](../governance/data-policy.md#4-data-split-calibration-validation-out-of-sample)
and [Decision 0015](decisions/0015-financial-validation-vs-nonfinancial-and-industry-backtests.md).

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

The split is positional, not calendar-based (time-ordered), and currently
two-way (`in_sample` / `out_of_sample`) for backward compatibility. The sweep
changes only costs; it must not be used to choose parameters on the reporting
window. New formal designs use the calibration / validation / out-of-sample
partition rules in [Data policy](../governance/data-policy.md).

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

`--mode strategy1-research` (`run_strategy_1_research()`) is an exploratory IS-only
diagnostic: it searches a small fast/slow grid, ranks candidates and reserves
the OOS tail. It never writes config and is not, by itself, the formal Stage 2A
calibration/freeze record. Formal calibration trials and the chosen frozen
candidate must be recorded under the pipeline's backtest sub-stage before
`strategy1-validate` is treated as Gate 2 OOS evidence.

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

## Risk-limit assessment for OOS

Risk thresholds are declared in the pipeline registry
(`risk_limits`), not invented by the backtest engine. For a formal OOS result
record, against the approved limits:

- **Daily tail risk:** the registered measure — one-day historical VaR or
  expected shortfall (CVaR) at the registered confidence and lookback (for
  example 99% expected shortfall over 504 trading days) — as a percentage of the
  approved capital budget. If fixed at Gate 1, use the frozen threshold.
- **Drawdown:** the registered fixed max-drawdown cap and/or rolling
  21-trading-day drawdown, plus the maximum evaluation-window/since-inception
  drawdown so a prior loss is not hidden by the rolling window.
- **Exposure:** maximum gross exposure and single-security/issuer concentration
  against the registered caps.
- **Sortino and Sharpe:** report both as downside/total-risk performance
  diagnostics where return data supports them. Schema v2 does not treat either
  ratio as a loss limit or automatic alert threshold.

A reached threshold (observed value at or beyond the limit) requires a risk
event record with metric, threshold, observed value, timestamp, report path,
alert message, delivery outcome and manual-review state. A formal OOS sub-stage
must carry `risk_assessment_status: "assessed"` and all breach events; an empty
event list with `not_run` is not evidence of no breach. Automated monitoring and
alert transport are not implemented yet, so the operator performs the
calculation, records the event and sends the alert manually. See
[Pipeline registry policy](../governance/pipelines.md#risk-capital-and-limits).

## Recommended workflow

1. Register the pipeline's allocation policy/tolerance (or inherit the 70/10/20 default, ±5pp band and `ETF_universe` scope) and get its risk budget/limits approved.
2. Stage security-selection, model, data/cost and benchmark design in `research/`; record the data-policy source/cleaning/normalization/split manifests and assignment IDs; run only exploratory calibration diagnostics and reserve validation/OOS.
3. In backtest Stage 2A, log calibration-partition trials, run the single pre-registered validation selection pass, then select a robust candidate and record the full-design freeze.
4. Run Stage 2B validation (`--mode strategy1-validate` / evidence) once on untouched OOS after full design freeze; record consumption timestamp, the registered daily tail-risk measure, drawdown, exposures and any breaches/alerts. OOS is Gate 2 evidence only.
5. Inspect OOS and slippage results. Do not tune afterward; changed designs require a fresh holdout. Gate 2 does not directly deploy to product.
6. Run forward paper trading only after Gate 2, using new forward data, the same frozen design and recording forward risk events/alert delivery.
7. Reconcile journal, parity and manual risk-breach dispositions before considering Gate 4 live approval; configure live monitoring/kill switch before scaling and pass Gate 5 continuing production review.

See [Runbook](runbook.md).

## Related

- [Strategies](strategies.md)
- [Data policy](../governance/data-policy.md)
- [Quantitative Researcher Checklist](../governance/quant-researcher-checklist.md)
- [Testing](testing.md)
- [MTF RSI Pullback profile](profiles/mtf-rsi-pullback.md)
