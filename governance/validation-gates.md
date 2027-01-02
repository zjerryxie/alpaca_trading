# Validation Gates and Metrics

Status: canonical  
Last reviewed: 2027-01-01
Applies to: every strategy in `research/`, `backtest/`, `paper_trading/` and live operation

This is the repository's five-stage validation and promotion policy. It is
adapted from the three-stage quantitative validation pipeline (historical
backtesting → forward paper trading → live small-capital incubation), with
research staging made an explicit first stage and scaled live production
monitoring as the continuing fifth stage.

## Why financial validation differs from non-financial data and industry backtest gates

Financial market data is fundamentally different from non-financial datasets
such as image data or social-media text data. This difference is the reason our
gates are deliberately stricter and differently shaped than generic offline ML
validation or common industry backtest gates.

Non-financial datasets usually provide many exchangeable samples drawn from a
relatively stable data-generating process. Random train/validation/test splits,
cross-validation, accuracy/F1 metrics and occasional test-set reuse are
reasonable defaults there because an unseen random sample is a useful estimate
of generalization. That does not make non-financial evaluation easy, and the
comparison is about the validation design, not the difficulty of the domain.

Financial data provides a different statistical object:

- **One non-stationary realized path.** Each instrument or market has
  essentially one historical path, not millions of independent rows. Regimes,
  volatility, correlations, liquidity and market structure change, so the
  future is not an exchangeable sample from the past.
- **Serial dependence and overlapping labels.** Returns, volatility and
  multi-day holding periods overlap across time. Random splits leak future
  information backwards and across partition boundaries; labels near a split
  boundary can share information with both sides.
- **Low signal-to-noise and adaptive markets.** Genuine edge is small relative
  to noise, while many plausible rules can be searched. Market participants
  adapt, known anomalies decay and a profitable pattern can disappear after it
  is traded.
- **Pervasive leakage and survivorship hazards.** Point-in-time availability,
  corporate actions, delistings, adjusted prices, restated fundamentals and
  timestamp alignment can silently inject look-ahead bias that accuracy on an
  image/text benchmark never encounters in the same form.
- **Costs, capacity and execution are part of the result.** A paper return
  before commissions, spread, slippage, market impact, financing, borrow/short
  constraints and finite capacity is not the return an account can realize.
  Live orders also interact with the market and with operational systems
  (rejects, partial fills, latency and journal reconciliation).
- **Repeated evaluation destroys the holdout.** In a low-signal, short-sample
  setting, trying many designs against the same test window produces lucky
  survivors. A financial test set reused during model selection is a second
  validation set, not evidence of out-of-sample performance.

The practical comparison:

| Dimension | Non-financial ML data (for example images or social-media text) | Financial time-series data | What it requires in this repository |
|---|---|---|---|
| Sampling | Many exchangeable observations; random splits can represent unseen samples | One non-stationary, serially dependent realized path per market | Chronological splits with purge/embargo, never random shuffle |
| Search and overfitting | Large samples still permit overfitting, but new sampled data is plentiful | Small effective sample, low signal-to-noise, many plausible strategies | Pre-registered trials, trial accounting, multiple-testing adjustment |
| Stationarity | Relatively stable target distribution is often assumed | Regime shifts, structural breaks and adaptive participants | Stress windows, rolling risk review and 2020/2022 stress tests for leveraged designs |
| Metric | Held-out accuracy/F1/loss against a static label | Net risk-adjusted return, drawdown, tail risk (VaR/expected shortfall), exposure, benchmark and capacity after costs | Realistic next-bar fills, slippage/cost sweeps, risk limits and matched benchmark |
| Holdout reuse | Repeated test-set evaluation is a known but often tolerated weakness | Reuse creates severe selection bias on a short path | Validation is one bounded pass; OOS is single-use after full design freeze |
| Deployment | Offline model can be retrained and evaluated on fresh samples | Alpha decays; live fills and operations differ from simulation | Forward paper (Gate 3), live incubation (Gate 4) and continuing production monitoring (Gate 5) |

Therefore our gates differ intentionally from generic industry backtest gates:
a single historical backtest with a headline Sharpe or return, a randomly split
or repeatedly reused test set, or a best-of-many parameter search without trial
disclosure is **not** Gate 2 evidence here. Gate 2 is only a frozen,
single-use out-of-sample finding; it is followed by new-forward-data paper
execution (Gate 3), small-capital live incubation (Gate 4) and continuing
production monitoring with a kill switch and demotion path (Gate 5). Passing a
backtest is not a permanent certificate: in a non-stationary market, statistical
edge must be monitored for alpha decay and operational failure continuously.
See [Decision 0015](../docs/decisions/0015-financial-validation-vs-nonfinancial-and-industry-backtests.md)
for the rationale and its consequences.

## Stage sequence

```text
1. Research (mandate, selection/model design, IS diagnostics)
        ↓  Gate 1: allocation/risk approved + frozen design/protocol + OOS reserved
2. Historical Backtest (IS calibration loop → frozen OOS / walk-forward)
        ↓  Gate 2: frozen OOS metrics/risk pass, no contamination, report written
3. Forward Paper Trading (limit orders, live data, frozen rules)
        ↓  Gate 3: duration/sample + paper metrics + parity > 90%
4. Live Small-Capital Incubation (4+ weeks, explicit approval)
        ↓  Gate 4: live slippage/parity/risk pass → scale to monitored production or revert
5. Live Production Monitoring (scaled capital, ongoing review)
        ↓  Gate 5: continuing parity/slippage/risk/decay review → continue, scale down or demote
```

**Hard ordering rule:** run the stages strictly in sequence:
`research → backtest → paper → live → live_production`. Never start a
later stage while an earlier gate is failed, missing, or under review. Each
stage ends with a documented measurement and an explicit go/no-go decision.
Gate 5 is a continuing production-monitoring gate: passing Gate 4 authorizes
only documented small-capital scaling under monitoring, never unmonitored live
operation.

Every distinct strategy pipeline is registered in
[`governance/pipelines/registry.json`](pipelines/registry.json) and carries its
current stage, lifecycle status, strategy family/families, instrument risk
profile, multiple-testing trial accounting, live monitoring configuration,
per-stage performance, issues and gate decision records. Every pipeline must map
to registered families in the focused [strategy universe](strategy-universe.md)
(`governance/strategies/strategy_universe.json`); unlisted families are rejected.
The registry status model and update rules are in
[Pipeline registry policy](pipelines.md); the registry records the policy, it
never replaces or loosens these gate criteria.

Every dataset also follows the repository [Data policy](data-policy.md):
collection from an approved source, cleaning, normalization, chronological split
into calibration / validation / out-of-sample partitions, explicit
**data-usage assignment** (partition → stage / purpose / reuse / gate), backup
and approved storage. Formal research/backtest work must record the source,
split and assignment manifests before fitting or opening the out-of-sample
partition. The canonical machine-readable policy is `governance/data/policy.json`;
validate and inspect it with:

```bash
python -m governance.data_policy validate
python -m governance.data_policy assignments
```

Assignment rules: calibration and validation never count as Gate 2 evidence;
validation is one pre-registered selection pass per design and is not for
parameter fitting; out-of-sample is single-use after full design freeze and
supports Gate 2 only; forward paper data supports Gate 3; live production data
supports Gate 4 small-capital incubation and Gate 5 ongoing production
monitoring.

## Cross-cutting evidence requirements

### Multiple-testing and trial accounting

Every design must disclose its search effort, not only the surviving candidate.

- Pre-register the calibration objective, constraints, parameter ranges and the
  maximum/planned number of trials before searching.
- Record every actual trial (including failed or abandoned trials) in the
  calibration trial log with parameters, data slice, code/config version,
  metrics and report path. The registry fields `pre_registered_trials` and
  `actual_trials` (in `research_design.trial_accounting`) must both be recorded
  and repeated in the Gate 2 report/decision record.
- When more than one configuration, feature, threshold or model form is tested,
  disclose a multiple-testing adjustment or trial-count-adjusted significance
  (for example a Deflated Sharpe Ratio, Bonferroni/Benjamini–Hochberg adjustment
  or an explicit trial-count sensitivity) alongside the raw metric. If an
  adjustment is not applicable, record `not_applicable` with the reason.
- Do not hide unsuccessful trials, restart the trial count after a design tweak,
  or report an unadjusted in-sample best result as Gate 2 evidence.

### Leveraged, inverse and high-volatility instruments

Leveraged and high-volatility instruments (for example 3x leveraged ETFs such
as TECL/TQQQ or stop-based designs) carry path-dependent risks that a simple
price backtest can miss. Before Gate 1 and throughout Gate 2:

- Record an `instrument_risk_profile` in the pipeline registry (leverage
  factor, inverse flag, whether the instrument is leveraged, and status).
- For leveraged/inverse products, pre-register and report stress scenarios
  covering at least the **2020 COVID crash** (`2020_covid_crash`) and the
  **2022 bear market** (`2022_bear`), plus any strategy-specific flash-crash or
  gap scenario. Stress windows cannot be chosen after viewing results.
- Document **overnight gap and stop/slippage assumptions**: daily OHLC cannot
  resolve intrabar stop, target or trailing order sequencing; state the
  conservative fill rule and test gap/slippage sensitivity (including
  larger-than-default gaps where relevant).
- Document **ex-distribution gap handling** for quarterly distributions,
  annual capital-gains distributions and split adjustments. Use split-adjusted
  price triggers and cash distributions consistently; do not substitute
  dividend-adjusted OHLC for price triggers.
- Model **volatility decay, ETF expense ratios, financing/margin debit costs**
  and commissions/fees where applicable. A leveraged ETF's headline index return
  is not the strategy return.
- Gate 1 requires the profile and assumptions to be documented and approved;
  Gate 2 requires measured stress/scenario results and cost/decay assumptions,
  not just a headline OOS return.

## Stage 1 — Research (staging, not running)

**Goal:** turn an idea into a testable hypothesis and scope definition without
pretending it is evidence.

- Work only in `research/` and `core/` (shared data, contracts, universe scope).
- Use `core/universes/` for symbol scope; do not create block-local universe
  duplicates. On registration select one or more numbered strategy families
  (currently `#1` `two_tranche_adjustable_stop`, `#2` `mean_reversion` and `#3` `vwma_volume_breakdown`) from the focused strategy universe; unlisted families are not
  allowed in a pipeline.
- **Quantitative researcher focus:** quantitative researcher/strategist work
  follows the [Quantitative Researcher Checklist](quant-researcher-checklist.md)
  (factor/data hygiene, IC/ICIR/decay, selection/collinearity/monotonicity, net
  simulation/costs/OOS, attribution/MCTR/implementation shortfall). This role
  checklist applies only to quantitative research, not macro/discretionary or
  other researchers, and its starting references do not replace the Gate 1/2
  thresholds in this document. Pre-register chosen thresholds and mark
  `not_applicable` items with reasons.
- Run only in-sample (IS) diagnostics. Reserve an untouched OOS window and
  record it before looking at it.
- Follow the [Data policy](data-policy.md): record the approved data source,
  cleaning/normalization logs and a chronological split manifest with disjoint
  calibration, validation and out-of-sample partitions (or record validation as
  `not_used` with justification). Record the data-usage assignment IDs
  (`calibration_fit`, `validation_selection`, `out_of_sample_final`) and their
  stages/gates, including purge/embargo spans where holding horizons overlap
  partition boundaries. Back up raw snapshots and split manifests and record the
  approved storage target.
- Record the `instrument_risk_profile` and pre-registered stress scenarios for
  leveraged/inverse/high-volatility products as described above.
- Record `research_design.trial_accounting` with the planned trial protocol,
  maximum/planned trial count and intended multiple-testing adjustment. Record
  actual trials as calibration proceeds.
- Inherit asset-class targets from the registered governance allocation policy;
  research does not choose or tune policy weights. At registration, record the
  allowed percentage-point tolerance band and pipeline risk limits (capital
  budget, daily tail risk (VaR or expected shortfall), drawdown and exposure
  constraints). Unless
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
- Output: research note, registered strategy family/families, scope/security
  selection, model specification, data/cost model and data-policy manifest
  (source, cleaning, normalization, split, data-usage assignments, backup/
  storage), instrument risk profile (leveraged stress/gap/decay assumptions),
  trial accounting protocol, IS-only diagnostics, initial parameters,
  calibration protocol and reserved OOS definition. Quantitative researcher work
  also records the [Quantitative Researcher Checklist](quant-researcher-checklist.md)
  assessment with pre-registered thresholds and `not_applicable` justifications.

**Gate 1 — admit to formal backtest:** the pipeline is registered to a valid
strategy family/families, the allocation policy/band is registered, risk capital
and thresholds are explicitly approved, the thesis/selection/model design and
realistic data/cost assumptions are documented, the instrument risk profile and
leveraged stress assumptions are documented where applicable, the trial
accounting protocol is pre-registered, the data-policy lifecycle record, split
manifest (calibration/validation/OOS) and data-usage assignment IDs are
recorded, the IS diagnostic and calibration protocol are recorded, and the OOS
holdout is reserved and untouched. Passing Gate 1 permits IS calibration; it
does not permit OOS inspection or paper trading.

## Stage 2 — Historical Backtest (OOS / walk-forward)

**Goal:** calibrate only on IS data, freeze the full design, then measure it on
untouched OOS data without tuning.

### 2A — Model calibration (IS only; loop permitted)

- Start from the Gate 1 design and initial parameters. Tune only within
  pre-registered search ranges/objective/constraints using the **calibration**
  partition (`calibration_fit`) only.
- Use the **validation** partition (`validation_selection`) for exactly one
  pre-registered selection/early-stopping/walk-forward validation pass per
  design; never use it for parameter fitting, and never touch OOS to select a
  candidate. After the selection pass, freeze the full design. If parameters
  change after validation inspection, treat validation as contaminated and
  record a fresh validation partition.
- Every trial records parameters, data slice, code/config version, metrics and
  report path. Prefer stable parameter regions to a sharp best-score peak.
- Update `research_design.trial_accounting` with the actual trial count and
  multiple-testing disclosure; include every failed/abandoned trial.
- End with a documented frozen parameter set and design checkpoint; this
  checkpoint freezes allocation reference/band, universe, selection/model rules,
  costs and parameters. Do not write production config automatically.
- If calibration has no credible robust candidate, stay at backtest/research or
  retire; do not inspect OOS to guide tuning.

### 2B — OOS validation (frozen; no loop)

- Run the frozen design **once** on the pre-reserved untouched OOS split
  (`out_of_sample_final`) and/or predeclared walk-forward folds, with realistic
  costs and slippage. Record the split manifest hash, freeze decision and OOS
  consumption timestamp. Out-of-sample is single-use Gate 2 evidence only; it
  does not approve deployment to product. Existing two-way IS/OOS splits remain
  legacy evidence; new formal designs must include the validation partition or
  a documented nested walk-forward equivalent. See [Data policy](data-policy.md).
- Report the allocation-matched policy benchmark and sleeve/same-asset benchmarks
  where applicable; report drawdown, Sharpe/Sortino, profit factor, trade count,
  turnover, exposure, slippage sensitivity (`0/5/10/25 bps`) and risk-limit
  assessment/breaches.
- For leveraged/inverse/high-volatility products, report the pre-registered
  `2020_covid_crash` and `2022_bear` stress-window results, overnight gap/stop
  slippage tests, ex-distribution gap treatment and modeled volatility decay/
  financing/expense costs.
- Disclose total pre-registered and actual trials and the multiple-testing
  adjustment/trial-count-adjusted significance (or `not_applicable` reason) in
  both the report and the decision record.
- The OOS report records the registered daily tail-risk measure (VaR or expected
  shortfall), drawdown (rolling 21-trading-day where registered and fixed
  max-drawdown/evaluation-window MDD), exposure limits and every breach. A breach
  triggers a timestamped alert/event record and manual review; no automatic
  rebalance or liquidation is inferred.
- Use `python -m backtest.cli ...`; write Markdown + JSON under
  `reports/backtest/`, with risk-event records linked from the registry.
- No parameter/security/model/allocation tuning after viewing OOS. If the design
  changes, mark that OOS contaminated, discard it for promotion, and reserve a
  fresh holdout before another evaluation.

**Output:** full calibration trial log + trial accounting/multiple-testing
disclosure + validation selection record + freeze decision, data-policy source/
split/assignment/backup/storage manifests, instrument risk/stress evidence for
leveraged products, untouched single-use OOS report, benchmark/slippage/risk
evidence and a decision record under `docs/decisions/`. Gate 2 establishes the
strategy's statistical/backtest edge and advances only to forward paper trading
with new forward data (Gate 3) and then live incubation (Gate 4); it does not
directly deploy to product.

### Backtest success thresholds (OOS)

| Metric | Default target | Minimum / note |
|---|---:|---|
| Sharpe Ratio | > 1.5 | min 1.0; risk-adjusted return across regimes |
| Max Drawdown (MDD) | < 15%–20% | worst peak-to-trough loss the account can survive |
| Profit Factor | > 1.5 | gross profit / gross loss; buffer against slippage |
| Benchmark | Beat SPY and same-asset buy-and-hold | report excess return, beta and exposure |
| Robustness | Walk-forward folds and slippage sweep do not collapse | single lucky split is not evidence |
| Multiple-testing | Trial count disclosed and adjusted significance reported | raw best-of-many result is not evidence |

For leveraged or high-volatility instruments, a strategy-specific threshold may
be pre-registered before OOS results are viewed; do not loosen thresholds after
seeing results. Stress-window losses, gap slippage and volatility decay must be
reported even when they are outside the headline OOS window.

**Gate 2 — admit to paper:** all pre-registered backtest thresholds are met (or
a documented, pre-approved exception exists), calibration is frozen, the OOS
window was not tuned, multiple-testing/trial accounting is disclosed, leveraged
stress/gap/decay assumptions and results are documented, allocation and risk
limits were assessed with breaches recorded/reviewed, reports exist under
`reports/backtest/`, and a decision record specifies the paper execution plan
(symbols, dollar caps, journal, reconciliation and risk-alert handling). A
breach does not disappear because aggregate returns pass; it requires documented
manual disposition before promotion.

## Stage 3 — Forward Paper Trading

**Goal:** verify forward execution, broker integration, caps, journaling,
reconciliation and parity with the historical backtest on live dates. Paper is
primarily an **execution, safety and operational test**, not statistical proof
of alpha; statistical edge is established at Gate 2 and monitored continuously
at Gate 5.

- Paper is the default. Use only `paper_trading/` execution paths and
  `AlpacaBroker`: limit orders only, dollar caps failing closed, idempotent
  client IDs, append-only journal and reconciliation. No market orders.
- Keep the allocation mandate, selection rules, strategy rules and parameters
  frozen for the entire paper period. A material change restarts the paper clock
  and may require a new OOS holdout.
- Monitor registered daily tail-risk (VaR or expected shortfall), drawdown and
  exposure limits. Each threshold breach must be timestamped, recorded in the
  paper report/journal,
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
scaling position size. Like paper, this stage is primarily an execution, safety
and operational test; statistical edge remains a Gate 2 finding and is monitored
continuously at Gate 5.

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
document scaling limits, configure live production monitoring and move to Stage
5 under Gate 5; fail → return to paper/backtest with no live capital increase.
Gate 4 does not authorize unmonitored production scale.

## Stage 5 — Live Production Monitoring (Gate 5)

**Goal:** keep scaled live operation within the validated envelope, detect
decay or operational drift early, and demote deliberately. This is a continuing
monitoring stage, not a one-time finish line.

- Pre-register the review cadence and `live_monitoring` configuration in the
  pipeline registry before Gate 4 scale approval: parity metric, slippage-drift
  threshold, drawdown/tail-risk breach limits, alpha-decay trigger, data/operations
  incident trigger and kill-switch procedure.
- Monitor at least: rolling live-vs-backtest/paper **execution parity**,
  **slippage drift** vs the validated baseline, MDD/drawdown breaches,
  daily tail-risk/exposure/allocation limits, alpha-decay indicators (e.g. rolling
  Sharpe/profit factor below the pre-registered trigger), data freshness/feed
  incidents, order rejects/partial fills and journal reconciliation.
- Every monitored threshold reached creates a timestamped risk/ops event with
  metric, threshold, observed value, report path, alert delivery status and
  manual review/disposition. Alert thresholds are never loosened after observing
  a breach; changing thresholds requires a new governance decision.
- **Kill switch:** maintain a documented manual or automated kill switch with
  named owner and procedure. It may halt new entries/cancel resting orders or
  otherwise fail closed; it must respect the limit-orders-only and dollar-cap
  rules. Automated liquidation or rebalancing is not permitted unless separately
  approved through governance; emergency exits still use approved limit-order
  paths and manual review.
- **Demotion path:** if a risk, parity, slippage, decay or operations trigger is
  reached or unresolved, the documented path is: scale down → Gate 4
  small-capital incubation → Gate 3 paper → return to research/backtest with a
  fresh holdout if the design changes. Demotion requires an explicit decision
  record; no automatic capital increase is ever implied.

### Live production monitoring thresholds

- Live MDD, daily tail risk (VaR or expected shortfall) and exposure stay within
  the registered risk limits and the backtest/paper envelope; breaches are
  recorded and dispositioned.
- Execution parity remains within the pre-registered tolerance of the validated
  baseline; slippage drift remains below the registered threshold.
- Alpha-decay trigger is not reached; if it is reached, manual review and
  demotion/retirement decision are recorded.
- Uptime/reliability remains 99.9%+, zero unhandled crashes, zero cap breaches,
  zero market orders and complete journal reconciliation.
- All data/operations incidents are timestamped, reviewed and dispositioned.

**Gate 5 — continue in live production:** the monitoring window/cadence review
is complete, all live production thresholds are met, monitoring and kill switch
are configured and verified, risk/ops events are dispositioned, and a decision
record states whether to continue at the current scale, scale down, hold, or
demote. Passing Gate 5 continues monitored live production only within the
documented limits; scaling beyond those limits requires a new explicit decision
record. Failing or holding Gate 5 must demote along the documented path.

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
- **Expected Shortfall (CVaR):** average one-trading-day loss in the tail beyond
  the registered confidence threshold over the registered lookback (for example
  99% expected shortfall over 504 trading days), measured against the approved
  capital budget; fixed at Gate 1 when configured. A reached limit creates a risk
  event for manual review. It is not a worst-case loss guarantee; supplement with
  stress tests.
- **Max drawdown limit:** fixed peak-to-trough loss cap, optionally per sleeve as
  a percentage of allocated capital and/or a USD amount; report alongside
  evaluation-window MDD and any rolling 21-trading-day drawdown metric.
- **Rolling drawdown:** peak-to-trough loss over the registered rolling
  21-trading-day window (reported with since-inception/evaluation-window maximum
  drawdown); a reached limit creates a risk event for manual review.
- **Profit Factor:** gross profits ÷ gross losses over the evaluation window.
- **Execution Parity:** percentage of signals/decisions matching between paper
  (or live) and the parallel historical backtest over the exact same dates.
- **Slippage Drift:** change in realized slippage versus the validated/paper
  baseline over the monitoring window, in basis points or prescribed units.
- **Alpha-decay trigger:** pre-registered deterioration indicator (for example
  rolling Sharpe/profit factor below a threshold or persistent negative excess
  return) that prompts manual review and possible demotion; it is not an
  automatic rebalance instruction.
- **Trial accounting / multiple testing:** count of pre-registered trials,
  actual trials and the disclosed adjustment method (e.g. Deflated Sharpe,
  Bonferroni/Benjamini–Hochberg or trial-count sensitivity).
- **Stress-window result:** performance/risk under a pre-registered scenario
  such as `2020_covid_crash` or `2022_bear`, including gap/slippage and
  distribution effects where relevant.
- **System Uptime / reliability:** successful expected process runs ÷ total
  expected runs, with zero unhandled crashes; for streaming systems include
  connection uptime and reconnect behavior.
- **Gate evidence:** every gate decision must point to the report paths,
  reconciliation record and decision doc. Failed or missing evidence fails
  closed; the strategy stays in its current stage.

## Required documentation trail

| Stage | Minimum artifacts |
|---|---|
| 1 Research | Research note; registered strategy family/families; allocation policy/band and approved risk budget; scope from `core/universes/`; instrument risk profile including leveraged stress/gap/decay assumptions where applicable; symbol/strategy trial accounting protocol; data-policy source/cleaning/normalization/calibration-validation-OOS split/assignment/backup/storage manifests; selection/model/data-cost design; IS diagnostics and calibration protocol; reserved OOS window |
| 2 Backtest | IS calibration trial log + pre-registered/actual trial accounting and multiple-testing disclosure; single validation selection record; freeze record; untouched single-use OOS Markdown + JSON under `reports/backtest/`; benchmark/slippage/risk assessment and breach/alert records; leveraged stress/gap/ex-distribution/volatility-decay/financing results where applicable; `docs/decisions/` record; data backup/storage records |
| 3 Paper | `reports/paper_trading/` Markdown + JSON; `logs/` journal + reconciliation; parity and risk-limit assessment/breach/alert records; `docs/profiles/` run record |
| 4 Live | explicit live approval decision record; live safety checklist; incubation log; live-vs-paper/backtest parity and scaling/ monitoring-configuration decision |
| 5 Live production | periodic monitoring reports under `reports/live/` (or documented equivalent) with parity/slippage/drawdown/tail-risk/decay/ops metrics; risk/ops event and alert-disposition records; kill-switch test/readiness record; Gate 5 continue/scale-down/demote decision record |

## Related

- [Governance overview](README.md)
- [Quantitative Researcher Checklist](quant-researcher-checklist.md)
- [Pipeline registry policy](pipelines.md)
- [AGENTS.md](../AGENTS.md)
- [Architecture](../docs/architecture.md)
- [Backtest and evidence](../docs/backtest-evidence.md)
- [Execution safety](../docs/execution-safety.md)
- [Runbook](../docs/runbook.md)
- [Testing](../docs/testing.md)
- [Decision 0014: Gate 5 production monitoring, leverage stress and trial accounting](../docs/decisions/0014-gate-5-production-monitoring-leverage-and-trial-accounting.md)
