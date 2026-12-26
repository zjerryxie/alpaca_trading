# Validation Gates and Metrics

Status: canonical  
Last reviewed: 2026-12-25  
Applies to: every strategy in `research/`, `backtest/`, and `paper_trading/`

This is the repository's four-stage validation and promotion policy. It is
adapted from the three-stage quantitative validation pipeline (historical
backtesting → forward paper trading → live small-capital incubation), with
research staging made an explicit first stage.

## Stage sequence

```text
1. Research (staging, IS only)
        ↓  Gate 1: frozen thesis + parameters + data/cost model
2. Historical Backtest (OOS / walk-forward, frozen)
        ↓  Gate 2: OOS metrics pass, no contamination, report written
3. Forward Paper Trading (limit orders, live data, frozen rules)
        ↓  Gate 3: duration/sample + paper metrics + parity > 90%
4. Live Small-Capital Incubation (4+ weeks, explicit approval)
        ↓  Gate 4: live slippage/parity/risk pass → scale or revert
```

**Hard ordering rule:** run the stages strictly in sequence. Never start a
later stage while an earlier gate is failed, missing, or under review. Each
stage ends with a documented measurement and an explicit go/no-go decision.

Every distinct strategy pipeline is registered in
[`governance/pipelines/registry.json`](pipelines/registry.json) and carries its
current stage, lifecycle status, per-stage performance, issues and gate
decision records. The registry status model and update rules are in
[Pipeline registry policy](pipelines.md); the registry records the policy, it
never replaces or loosens these gate criteria.

## Stage 1 — Research (staging, not running)

**Goal:** turn an idea into a testable hypothesis and scope definition without
pretending it is evidence.

- Work only in `research/` and `core/` (shared data, contracts, universe scope).
- Use `core/universes/` for symbol scope; do not create block-local universe
  duplicates.
- Run only in-sample (IS) diagnostics. Reserve an untouched OOS window and
  record it before looking at it.
- Define the hypothesis, data source, cost/slippage assumptions, benchmark and
  strategy-specific success thresholds before evaluation.
- Freeze the candidate parameter set in `core/` config/code or an explicit
  decision record. Research never writes production config automatically.
- Output: research note/idea, data/scope definition, IS diagnostic result,
  frozen candidate parameter set and rule specification.

**Gate 1 — admit to backtest:** the thesis is written, data and realistic costs
are available, the IS diagnostic is documented, parameters are frozen, and the
OOS holdout has not been used. Research is still exploratory; passing this gate
only permits formal historical validation.

## Stage 2 — Historical Backtest (OOS / walk-forward)

**Goal:** prove the statistical edge exists across multiple market regimes, not
just in a lucky recent window.

- Use frozen parameters only. Evaluate on an untouched OOS split and/or
  walk-forward folds with realistic costs and slippage.
- Report SPY and same-asset buy-and-hold benchmarks; report max drawdown,
  Sharpe, profit factor, trade count, exposure and slippage sensitivity
  (`0/5/10/25 bps`).
- Use `python -m backtest.cli ...`; the run must produce a Markdown + JSON
  report under `reports/backtest/`.
- No parameter tuning after viewing OOS. If parameters change, discard that
  OOS window and use a fresh holdout.
- Output: backtest report, benchmark/slippage evidence and a decision record
  under `docs/decisions/`.

### Backtest success thresholds (OOS)

| Metric | Default target | Minimum / note |
|---|---:|---|
| Sharpe Ratio | > 1.5 | min 1.0; risk-adjusted return across regimes |
| Max Drawdown (MDD) | < 15%–20% | worst peak-to-trough loss the account can survive |
| Profit Factor | > 1.5 | gross profit / gross loss; buffer against slippage |
| Benchmark | Beat SPY and same-asset buy-and-hold | report excess return, beta and exposure |
| Robustness | Walk-forward folds and slippage sweep do not collapse | single lucky split is not evidence |

For leveraged or high-volatility instruments, a strategy-specific threshold may
be pre-registered before OOS results are viewed; do not loosen thresholds after
seeing results.

**Gate 2 — admit to paper:** all pre-registered backtest thresholds are met (or
a documented, pre-approved exception exists), the OOS window was not tuned, the
parameters are frozen, a report exists under `reports/backtest/`, and a decision
record specifies the paper execution plan (symbols, dollar caps, journal and
reconciliation).

## Stage 3 — Forward Paper Trading

**Goal:** verify forward execution, broker integration, caps, journaling,
reconciliation and parity with the historical backtest on live dates.

- Paper is the default. Use only `paper_trading/` execution paths and
  `AlpacaBroker`: limit orders only, dollar caps failing closed, idempotent
  client IDs, append-only journal and reconciliation.
- Keep strategy rules and parameters frozen for the entire paper period. Do
  not tweak parameters or rules while paper trading; a rule change restarts
  the paper clock.
- Minimum observation period: **4–8 weeks** and **100+ trades** where the
  strategy's frequency supports it. For low-frequency daily strategies that
  cannot generate 100+ trades in 8 weeks, pre-register a minimum sample of
  decision cycles/signals and market regimes in the paper plan; never fabricate
  activity or shorten the 4–8 week time floor.
- Produce a timestamped report under `reports/paper_trading/` and reconcile the
  journal after submissions.

### Paper trading success thresholds

| Metric | Target | Why it matters |
|---|---:|---|
| Sharpe Ratio | Within 20–30% of backtest | detects decay or execution drag |
| Max Drawdown (MDD) | Does not exceed backtest MDD | forward risk must stay inside validated envelope |
| Profit Factor | > 1.3 | survives small slippage/fill differences |
| Execution Parity | > 90% signal match | paper decisions match the backtest over the same dates |
| System Uptime / reliability | 99.9%+ and zero unhandled crashes | survives market open/close and scheduled/streaming failures |
| Safety controls | Zero cap breaches, zero market orders, complete journal/reconciliation | execution guardrails proven in forward operation |

For the current daily/scheduled processes, uptime means successful expected
runs vs. scheduled runs. If a streaming/24-5 overnight architecture is promoted
through `research/`, the same gate applies to WebSocket feed continuity,
reconnect handling, overnight/extended-hours restrictions and feed switches.

### Paper-to-backtest parity (the most important check)

At the end of the paper period:

1. Run the historical backtester over the **exact dates** the paper process was
   active, using the same frozen rules and costs.
2. Compare paper and backtest equity curves side by side, plus signal/decision
   match rate and fill/slippage differences.
3. Reconcile the order journal and record unresolved rejections, partial fills
   or gaps.

If paper closely matches the backtest, the live pipeline reflects the model and
Gate 3 can pass. If paper underperforms, investigate before risking money:

- look-ahead bias or decisions made from an unfinished bar's close;
- underestimated spreads/slippage (especially extended-hours or overnight);
- missed/rejected orders, partial fills, stale data or connectivity gaps.

Do not tune parameters to hide a parity gap. Fix the implementation and rerun a
clean paper period.

**Gate 3 — admit to live small-capital incubation:** paper duration/sample is
complete, paper metrics meet thresholds, execution parity is > 90%, the journal
is reconciled, there are zero unhandled crashes or safety breaches, and a
decision record explicitly authorizes small-capital live incubation.

## Stage 4 — Live Small-Capital Incubation

**Goal:** confirm real-world slippage, fills and operational reliability before
scaling position size.

- Live remains locked by default. Moving to live requires both
  `ALPACA_PAPER=false` and `ALPACA_ALLOW_LIVE=I_UNDERSTAND_LIVE_TRADING`, plus
  an explicit governance/decision record; never leave the live phrase set by
  accident.
- Start with small capital and the existing per-order/per-position caps,
  idempotent client IDs, journal and reconciliation. No market orders.
- Minimum incubation: **4+ weeks** (longer if the strategy's holding period
  requires more cycles).
- Track real slippage vs. paper/backtest, fill rates, order rejections, MDD,
  profit factor, execution parity and operational uptime.
- If a streaming/24-5 overnight setup is ever used, explicitly measure thinner
  overnight liquidity and extended-hours spread/slippage before scaling.

### Live incubation thresholds

- Live MDD stays within the backtest/paper envelope and all risk caps hold.
- Live results remain consistent with paper/backtest after real slippage and
  costs; execution parity is tracked against the paper/backtest baseline.
- Drawdown, slippage or operational incidents trigger review and a revert to
  paper if unresolved.
- Scaling beyond small capital requires a new explicit decision record; never
  scale automatically from a single good week.

**Gate 4 — scale or revert:** after 4+ weeks, review live vs. paper/backtest
slippage and parity, risk metrics, incident log and reconciliation. Pass →
document scaling limits; fail → return to paper/backtest with no live capital
increase.

## Metric definitions and evidence discipline

- **Sharpe Ratio:** annualized risk-adjusted return; record the return series
  and annualization basis.
- **Max Drawdown (MDD):** largest peak-to-trough equity decline; report peak
  date, trough date and recovery status.
- **Profit Factor:** gross profits ÷ gross losses over the evaluation window.
- **Execution Parity:** percentage of signals/decisions matching between paper
  (or live) and the parallel historical backtest over the exact same dates.
- **System Uptime / reliability:** successful expected process runs ÷ total
  expected runs, with zero unhandled crashes; for streaming systems include
  connection uptime and reconnect behavior.
- **Gate evidence:** every gate decision must point to the report paths,
  reconciliation record and decision doc. Failed or missing evidence fails
  closed; the strategy stays in its current stage.

## Required documentation trail

| Stage | Minimum artifacts |
|---|---|
| 1 Research | `research/ideas/` note or strategy research note; scope from `core/universes/`; frozen candidate params |
| 2 Backtest | `reports/backtest/` Markdown + JSON; benchmark/slippage sweep; `docs/decisions/` record |
| 3 Paper | `reports/paper_trading/` Markdown + JSON; `logs/` journal + reconciliation; parity comparison; `docs/profiles/` run record |
| 4 Live | explicit live approval decision record; incubation log; live-vs-paper/backtest parity and scaling decision |

## Related

- [Governance overview](README.md)
- [Pipeline registry policy](pipelines.md)
- [AGENTS.md](../AGENTS.md)
- [Architecture](../docs/architecture.md)
- [Backtest and evidence](../docs/backtest-evidence.md)
- [Execution safety](../docs/execution-safety.md)
- [Runbook](../docs/runbook.md)
- [Testing](../docs/testing.md)
