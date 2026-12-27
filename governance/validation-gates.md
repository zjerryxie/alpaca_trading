# Validation Gates and Metrics

Status: canonical  
Last reviewed: 2026-12-26
Applies to: every strategy in `research/`, `backtest/`, and `paper_trading/`

This is the repository's four-stage validation and promotion policy. It is
adapted from the three-stage quantitative validation pipeline (historical
backtesting → forward paper trading → live small-capital incubation), with
research staging made an explicit first stage.

## Stage sequence

```text
1. Research (mandate, selection/model design, IS diagnostics)
        ↓  Gate 1: allocation/risk approved + frozen design/protocol + OOS reserved
2. Historical Backtest (IS calibration loop → frozen OOS / walk-forward)
        ↓  Gate 2: frozen OOS metrics/risk pass, no contamination, report written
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
- Inherit asset-class targets from the registered governance allocation policy;
  research does not choose or tune policy weights. At registration, record the
  allowed percentage-point tolerance band and pipeline risk limits (capital
  budget, daily VaR, rolling drawdown and exposure constraints). Unless
  explicitly overridden, the registry defaults are a 70% equity / 10% fixed
  income / 20% cash allocation, a ±5pp band and the `ETF_universe` scope.
- Define the hypothesis, data source, cost/slippage assumptions, benchmark and
  strategy-specific success thresholds before evaluation.
- Document reproducible security-selection rules per sleeve and the diagnostics
  appropriate to the strategy (e.g. correlation/regression/factor attribution,
  or liquidity/credit/duration analysis). These are selected by relevance, not
  mandatory rituals.
- Specify the model form, decision/rebalance rules, cash behavior, initial
  parameters, IS calibration objective/trial protocol and reserved untouched OOS
  window. The final parameter freeze occurs after Stage 2A calibration, not in
  research.
- Output: research note, scope/security selection, model specification, data/cost
  model, IS-only diagnostics, initial parameters, calibration protocol and
  reserved OOS definition.

**Gate 1 — admit to formal backtest:** the allocation policy/band is registered,
risk capital and thresholds are explicitly approved, the thesis/selection/model
design and realistic data/cost assumptions are documented, the IS diagnostic
and calibration protocol are recorded, and the OOS holdout is reserved and
untouched. Passing Gate 1 permits IS calibration; it does not permit OOS
inspection or paper trading.

## Stage 2 — Historical Backtest (OOS / walk-forward)

**Goal:** calibrate only on IS data, freeze the full design, then measure it on
untouched OOS data without tuning.

### 2A — Model calibration (IS only; loop permitted)

- Start from the Gate 1 design and initial parameters. Tune only within
  pre-registered search ranges/objective/constraints using IS/training bars.
- Every trial records parameters, data slice, code/config version, metrics and
  report path. Prefer stable parameter regions to a sharp best-score peak.
- End with a documented frozen parameter set and design checkpoint; this
  checkpoint freezes allocation reference/band, universe, selection/model rules,
  costs and parameters. Do not write production config automatically.
- If calibration has no credible robust candidate, stay at backtest/research or
  retire; do not inspect OOS to guide tuning.

### 2B — OOS validation (frozen; no loop)

- Run the frozen design once on the pre-reserved untouched OOS split and/or
  predeclared walk-forward folds, with realistic costs and slippage.
- Report the allocation-matched policy benchmark and sleeve/same-asset benchmarks
  where applicable; report drawdown, Sharpe/Sortino, profit factor, trade count,
  turnover, exposure, slippage sensitivity (`0/5/10/25 bps`) and risk-limit
  assessment/breaches.
- The OOS report records daily VaR, rolling 21-trading-day drawdown, evaluation
  window/since-inception drawdown, exposure limits and every breach. A breach
  triggers a timestamped alert/event record and manual review; no automatic
  rebalance or liquidation is inferred.
- Use `python -m backtest.cli ...`; write Markdown + JSON under
  `reports/backtest/`, with risk-event records linked from the registry.
- No parameter/security/model/allocation tuning after viewing OOS. If the design
  changes, mark that OOS contaminated, discard it for promotion, and reserve a
  fresh holdout before another evaluation.

**Output:** full calibration trial log + freeze decision, untouched OOS report,
benchmark/slippage/risk evidence and a decision record under `docs/decisions/`.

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
a documented, pre-approved exception exists), calibration is frozen, the OOS
window was not tuned, allocation and risk limits were assessed with breaches
recorded/reviewed, reports exist under `reports/backtest/`, and a decision record
specifies the paper execution plan (symbols, dollar caps, journal, reconciliation
and risk-alert handling). A breach does not disappear because aggregate returns
pass; it requires documented manual disposition before promotion.

## Stage 3 — Forward Paper Trading

**Goal:** verify forward execution, broker integration, caps, journaling,
reconciliation and parity with the historical backtest on live dates.

- Paper is the default. Use only `paper_trading/` execution paths and
  `AlpacaBroker`: limit orders only, dollar caps failing closed, idempotent
  client IDs, append-only journal and reconciliation.
- Keep the allocation mandate, selection rules, strategy rules and parameters
  frozen for the entire paper period. A material change restarts the paper clock
  and may require a new OOS holdout.
- Monitor registered daily VaR, rolling drawdown and exposure limits. Each
  threshold breach must be timestamped, recorded in the paper report/journal,
  alert the owner (record delivery failure too), and remain pending manual review
  until explicitly dispositioned. Do not automatically rebalance or liquidate.
- Compare actual asset-class weights with the registered tolerance bands and any
  declared policy tactical ranges; a weight outside both creates an allocation
  alert for a manual rebalance decision.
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
decision record explicitly authorizes small-capital live incubation. Risk-limit
breaches and alert delivery/manual dispositions must be included in the decision evidence.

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
- **Sortino Ratio:** annualized excess return divided by downside deviation;
  report it with Sharpe where return data supports it. It is a performance
  diagnostic, not a loss limit or automatic alert threshold in schema v2.
- **Max Drawdown (MDD):** largest peak-to-trough equity decline; report peak
  date, trough date and recovery status.
- **Daily VaR:** one-trading-day historical VaR at the registered confidence
  (default 95%) and lookback (default 252 trading days), measured against the
  approved capital budget; a reached limit creates a risk event for manual
  review.
- **Rolling drawdown:** peak-to-trough loss over the registered rolling
  21-trading-day window (reported with since-inception/evaluation-window maximum
  drawdown); a reached limit creates a risk event for manual review.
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
| 1 Research | Research note; registered allocation policy/band and approved risk budget; scope from `core/universes/`; selection/model/data-cost design; IS diagnostics and calibration protocol; reserved OOS window |
| 2 Backtest | IS calibration trial log + freeze record; untouched OOS Markdown + JSON under `reports/backtest/`; benchmark/slippage/risk assessment and breach/alert records; `docs/decisions/` record |
| 3 Paper | `reports/paper_trading/` Markdown + JSON; `logs/` journal + reconciliation; parity and risk-limit assessment/breach/alert records; `docs/profiles/` run record |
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
