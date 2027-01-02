# Pipeline Registry and Portfolio Mandate Policy

Status: canonical
Last reviewed: 2027-01-01
Applies to: every strategy candidate in `research/`, `backtest/`, `paper_trading/` and `live`
Registry schema: version 4

This document defines the central pipeline repository, its portfolio mandate,
research design, risk budget and status model. Stage order and promotion metrics
remain governed by [`validation-gates.md`](validation-gates.md).

## What is a pipeline?

A pipeline is a registered **portfolio mandate plus security-selection and
strategy/model rules**, progressing through the strict sequence
`research → backtest → paper → live → live_production`. Backtest is explicitly
split into IS calibration followed by frozen OOS validation; Gate 4 admits
small-capital live incubation and Gate 5 governs continuing scaled production
monitoring:

```text
research → backtest (IS calibration → frozen OOS validation) → paper → live → live_production
```

Register a distinct design once with a stable ID. A parameter tweak is a new
calibration trial, not a new pipeline. A materially different mandate, universe,
selection rule, model or allocation policy needs a documented reset/fresh holdout
or a new pipeline ID.

The central registry is `governance/pipelines/registry.json`. Allocation policy
definitions live separately in `governance/allocations/policies.json`; a pipeline
selects a policy and records its permitted deviation band at registration.

### Strategy universe

Strategy families are controlled by the focused numbered catalogue at
`governance/strategies/strategy_universe.json`, the strategy-side counterpart of
the shared security universe in `core/universes/`. This is the only set of
strategy families pipelines may use. Each family has a stable convenience
strategy number (currently `#1` `two_tranche_adjustable_stop`, `#2`
`mean_reversion` and `#3` `vwma_volume_breakdown`), while the registry stores
the stable family ID.

**Registration selection requirement:** every pipeline must select one or more
strategy families from this universe and declare them in `strategy_families` as
a non-empty list of catalog IDs (no duplicates, no default). The first entry is
the primary family; additional entries are allowed for genuine multi-sleeve
designs. Validation fails closed on missing or unregistered selection. `fit`
levels (`primary`, `conditional`, `research_only`) describe current
data/execution feasibility, not approval; all stage gates still apply.
High-frequency trading (`high_frequency`) and market making (`market_making`)
are explicitly excluded from the registered set. See
[Strategy universe](strategy-universe.md) for the numbered family definitions,
fit notes and change procedure.

### Registration defaults

The registry's top-level `defaults` object supplies the owner-set default
registration values. A pipeline may omit these fields; validation, `list` and
`show` resolve them from the defaults without rewriting the stored record. Any
explicit pipeline value overrides its default, so existing pipelines keep their
recorded policy, band and universe.

| Default field | Value | Meaning |
|---|---|---|
| `asset_allocation_policy` | `balanced_70_10_20` | 70% stock/equity, 10% bond/fixed income, 20% cash |
| `allocation_tolerance_band_pct_points` | `5` | ±5 **percentage points**, applied to each asset class in the selected policy |
| `allocation_tolerance_status` | `pending_approval` | defaults do not grant gate approval; owner approval is still required |
| `investment_universe` | `ETF_universe` | shared universe in `core/universes/` used when `scope.universe` is omitted |

An explicit allocation policy or band replaces the default; the default band is
a single number that applies to all asset classes of whichever policy is
selected. A per-asset-class map is still accepted for an explicit band. An
omitted `scope` resolves to `{"universe": "ETF_universe"}`; a supplied scope
keeps its symbols/benchmark and defaults only its missing `universe`.

The same default universe is the process default for multi-symbol paper/backtest
selection when no `--universe` or explicit `--symbols` is given; explicit
`--symbols` remains an override. Single-symbol paper/backtest and research modes
validate their symbol against `--universe` or the default `ETF_universe`. The
default values do not approve a pipeline: `allocation_tolerance_status` and
`risk_limits.status` must still be approved before a new gate can pass.

## Pipeline registration fields

Each registered pipeline must include (or inherit from the registry defaults):

| Field | Meaning |
|---|---|
| `id`, `name`, `summary` | Stable ID, display name, concise hypothesis |
| `lifecycle_status`, `current_stage`, `next_step` | Current workflow state and action |
| `registered_at`, `updated_at` | ISO dates |
| `strategy_families` | Required selection from the numbered strategy universe (`governance/strategies/strategy_universe.json`): non-empty list of registered family IDs (displayed as `#number` in the CLI); first entry is primary, additional entries describe multi-sleeve designs |
| `scope` | Eligible data/universe/symbol scope and benchmarks; use `core/universes/`. Omitted scope resolves to the default `ETF_universe`; omitted `scope.universe` uses it too |
| `asset_allocation_policy` | ID from `governance/allocations/policies.json`; allocation is governance policy, not a research tuning choice. Omitted uses the default `balanced_70_10_20` |
| `allocation_tolerance_band_pct_points` | Per-asset-class absolute deviation from policy target, in percentage points (or one number applied to all classes), fixed at registration; combined with any declared policy tactical range. Omitted uses the default 5pp |
| `allocation_tolerance_status` | `pending_approval` or `approved`; no gate can pass until the band is approved. Omitted uses the default `pending_approval` |
| `risk_limits` | Approved capital budget and loss/exposure thresholds; no formal Gate 1/OOS/paper promotion until approved |
| `instrument_risk_profile` | Instrument leverage/inverse flags, maximum leverage, pre-registered stress scenarios and gap/ex-distribution/decay/financing assumptions; required for leveraged/inverse/high-volatility products before Gate 1/2 |
| `live_monitoring` | Production monitoring cadence, parity/slippage/drawdown/tail-risk/alpha-decay/ops triggers, demotion path and kill-switch configuration; required for Gate 4 scaling and Gate 5 live production |
| `research_design` | Selection, model, data/cost design and trial accounting (see below) |
| `source_paths` | Existing repository code/config/evidence paths |
| `stages` | Status, gate, performance, issues, risk events and reports for each stage (`research`, `backtest`, `paper`, `live`, `live_production`) |

### Asset allocation policy and deviation alerts

`governance/allocations/policies.json` is the central catalog of policy targets
and any strategy-permitted tactical ranges. The default policy,
`balanced_70_10_20`, is 70% stock/equity / 10% bond/fixed income / 20% cash. The
`balanced_60_30_10` policy remains an illustrative alternative 60/30/10
allocation; it does not approve any pipeline to use that allocation. The
existing single-ETF pipelines explicitly override the default with
`single_equity_etf_tactical_cash` to reflect their actual long-only ETF/cash
design, not an invented multi-asset portfolio.

At registration, choose the policy (or inherit the default) and set the tolerance
band per asset class (for example ±5 or ±10 **percentage points**, not a relative
percent; 5 means ±5pp, not ±5% of the target), then mark it approved only after
owner review. Existing pipelines carry an explicit provisional ±5pp band marked
`pending_approval` and cannot authorize a new gate/run until approved. The
registry default band is 5pp with the same pending-approval status; an omitted
band does not bypass approval.

A weight is permitted when it is inside the policy's declared tactical range for
that asset class (where one is declared) **or** within the registered band of the
policy target (target ± band). The band is the accounting tolerance around the
target; a declared tactical range is part of the mandate, so a signal-driven
shift inside that range is a model target, not allocation drift. A weight
outside both the declared tactical range and the target band is out of band and
must create a timestamped allocation-drift event, record
target/actual/deviation, include the alert delivery outcome, and notify the
owner for **manual review**. The alert is not an automatic rebalance
instruction. Rebalancing requires a separate human decision and must remain
within the mandate; changing policy or bands requires governance approval and a
new registration/reset record.

Example allocation event (`allocation_events` is a pipeline-level list):

```json
{
  "event_id": "alloc-2026-12-26-001",
  "occurred_at": "2026-12-26T16:00:00Z",
  "asset_class": "fixed_income",
  "target_pct": 30.0,
  "actual_pct": 37.0,
  "deviation_pct_points": 7.0,
  "allowed_band_pct_points": 5.0,
  "alert_message": "Allocation drift: fixed income 37.0% vs target 30.0% (deviation 7.0pp, band 5.0pp).",
  "alert_status": "sent",
  "alert_channel": "owner email",
  "review_status": "pending"
}
```

`review_status` is `pending` until the owner explicitly dispositions the alert as
`reviewed` (decision recorded) or `resolved` (action completed). An alert with a
failed or unresolved delivery must stay visible and be escalated manually; no
automated trading retry is implied.

A scheduled recurring portfolio rebalance review is **future scope, not
implemented now**. Until an approved review process exists, out-of-band events
require event-driven manual review; no automatic periodic rebalance is implied.

### Risk capital and limits

Every pipeline must register a risk budget before it can pass Gate 1 or begin
formal OOS/paper evaluation. At minimum it records:

- **Capital budget (USD):** maximum capital allocated to the pipeline. This is
  not permission to exceed broker/order/position caps. Optional
  `capital_sleeves` records per-symbol sub-budgets for completely separated
  sleeves; their sum must not exceed the pipeline capital budget.
- **Daily tail-risk limit (`daily_var`):** one-trading-day VaR or expected
  shortfall (CVaR/conditional VaR), with a documented method, confidence,
  horizon and lookback (for example 99% historical expected shortfall over 504
  trading days) as a maximum loss percentage of the approved capital budget.
  The JSON key `daily_var` is retained for schema compatibility; set
  `daily_var.measure` to `var` (default if omitted) or `expected_shortfall`.
  Expected shortfall is the average tail loss beyond the confidence quantile,
  not the quantile itself. Record whether the threshold is fixed at Gate 1 and
  the data window it uses; if fixed, do not recalculate it during the test.
- **Fixed max drawdown limit (`max_drawdown`):** optional fixed peak-to-trough
  loss cap as a percentage of allocated capital and/or USD per sleeve, with
  scope and basis. It may be used instead of or alongside the rolling limit.
- **Rolling drawdown limit (`rolling_drawdown`):** maximum peak-to-trough loss
  over a rolling 21-trading-day window as a percentage of the approved capital
  budget. Also report since-inception/max evaluation-window drawdown so a rolling
  window cannot hide a prior loss.
- **Exposure limits:** maximum gross exposure/leverage and maximum single-security
  exposure (and issuer concentration where relevant). These are hard constraints,
  not performance objectives.

Risk thresholds are **owner-approved configuration**, not defaults that this
repository silently invents. A registration may have `risk_limits.status:
"pending_approval"` while design is being completed, but it cannot pass a new
Gate 1 or start formal OOS/paper with missing limits. Historical pipeline gates
recorded before schema v2 are retained as legacy decisions; they do not waive
risk approval for any new run or promotion.

"Reached" means the observed value is at or beyond the registered limit
(for example, daily tail-risk loss or drawdown equal to or greater than the
threshold); it does not require the limit to be exceeded. The same rule applies
to allocation weights at the band boundary.

Sortino ratio is a useful **downside-risk performance metric**, not a standalone
loss limit: report it with Sharpe when return data supports it, but do not use it
as a stop/alert threshold. Expected shortfall (CVaR) is supported through
`daily_var.measure: expected_shortfall`; Expected shortfall is not a worst-case
loss guarantee, so stress tests remain required. An owner may later add a
pre-registered minimum Sortino/Sharpe quality threshold as a separate, explicitly
approved gate criterion; schema v2 does not treat either ratio as a risk-stop
metric.

When a registered risk threshold is reached or breached, stop treating the run
as ordinary performance: create a risk event with the metric, threshold,
observed value, timestamp, pipeline/phase, report path, alert channel and
notification delivery status (`sent`, `failed`, or `pending_manual`). Record the
manual review state and decision. The alert prompts human review; it does not
automatically rebalance or liquidate. Every formal OOS result and paper period
must explicitly record risk assessment and all breaches (an empty event list
means no breaches only when assessment status is `assessed`).

The registry/schema specifies this record. Automated risk monitoring and alert
transport are not yet implied by documentation alone; until implemented and
verified, the responsible operator must manually calculate/check limits, record
the event and send the alert through the approved channel. A failed/unavailable
notification must be recorded and escalated manually.

## Research design

Research inherits the registered allocation mandate. It must not choose asset
class weights. Its job is to document reproducible **security selection** within
the mandate, the strategy/model, and the data/cost assumptions.

`research_design` records:

- **Security selection:** eligible securities per sleeve, eligibility/ranking
  rule, point-in-time/survivorship safeguards, liquidity and concentration
  constraints, and review/replacement rule. Identify specific issuers/instruments
  where applicable; “30% bonds” alone is not a bond selection policy.
- **Strategy/model:** model type, precise signal/decision/rebalance rules, cash
  behavior, position sizing, constraints and initial parameters.
- **Data/cost model:** data source/feed/adjustments, available history and
  entitlements, point-in-time handling, benchmark(s), commissions, spread,
  slippage and other relevant costs, plus the [Data policy](data-policy.md)
  lifecycle record (source/collection manifest, cleaning, normalization,
  calibration/validation/OOS split manifest, data-usage assignment IDs, backup/
  restore and storage target). Calibration fits; validation is one pre-registered
  selection pass per design and never Gate 2 evidence; out-of-sample is single-use
  after full design freeze and supports Gate 2 only; forward paper data supports
  Gate 3 and live production data supports Gate 4 incubation and Gate 5
  continuing production monitoring.
- **Diagnostics chosen and rationale:** use methods appropriate to the design;
  correlation, regressions, factor attribution, liquidity/credit analysis,
  regime checks or other diagnostics are tools, not a one-size-fits-all checklist.
- **Trial accounting and multiple testing:** record `trial_accounting` with
  `pre_registered_trials`, `actual_trials`, `adjustment_method` (for example
  `deflated_sharpe`, `bonferroni`, `benjamini_hochberg`, `other`,
  `not_applicable` with reason, or `not_disclosed_legacy` for historical
  records), `adjusted_significance` and `notes`. Pre-register the maximum/planned
  trial count before Gate 1; update actual trials during calibration. Gate 2
  reports and decision records must disclose both counts and any
  trial-count-adjusted significance; a best-of-many raw result is not evidence.
- **Instrument risk profile:** every pipeline records `instrument_risk_profile`
  with status (`pending_assessment`/`assessed`), `leveraged`, `max_leverage`,
  `inverse`, `stress_scenarios`, `overnight_gap_and_stop_slippage`,
  `ex_distribution_gap_handling`, `volatility_decay_and_financing_modeled` and
  notes. Leveraged/inverse products must pre-register and report at least the
  `2020_covid_crash` and `2022_bear` stress scenarios, gap/stop slippage,
  ex-distribution gap handling and volatility-decay/financing costs before
  passing Gate 1/Gate 2.

For cross-sectional equity selection, correlation/cluster analysis and
factor-exposure/regression checks may be useful. Name models correctly (Fama–
French 3/5 factor; Carhart 4-factor adds momentum); do not add them mechanically
when there is no cross-sectional hypothesis. For bonds, analyze credit quality,
spread, duration, issuer concentration, liquidity and rate sensitivity rather
than applying equity factor models. For a single-ETF timing rule, explain why a
simple instrument/liquidity/exposure review is sufficient. Any selected
features, lookbacks, ranking thresholds or factor weights are model choices and
must avoid look-ahead/survivorship bias.

Research diagnostics are exploratory and use IS data only. Reserve the OOS
holdout before analysis; do not choose securities, factors, windows or rules by
looking at that holdout. Gate 1 freezes the allocation reference/band, universe,
selection rule, model form, initial parameters, cost/data assumptions and
calibration protocol. Changes after OOS inspection require a fresh untouched
holdout.

## Backtest sub-stages

The registry's `backtest.sub_stages` has exactly two records:

1. **`calibration` — IS only.** Iterate model parameters using in-sample/training
   data only. Log every trial, parameter set, objective/constraints, data range,
   code/config version, metrics and report. The chosen candidate should be a
   robust region/plateau, not just a single best score. End with a frozen
   parameter set and explicit freeze record. Record pre-registered and actual
   trial counts plus the multiple-testing adjustment in `trial_accounting`.
2. **`oos_validation` — untouched OOS, frozen.** Run the frozen design once on
   the reserved OOS window and/or predeclared walk-forward folds. No tuning or
   model selection loop is allowed here. Report benchmark, realistic costs,
   slippage sweep, drawdown, Sharpe/Sortino, profit factor, exposure, turnover,
   sample size, multiple-testing/trial disclosure, leveraged stress and cost
   evidence where applicable, and risk-limit assessments/events.

Allowed loop:

```text
IS calibration → IS backtest → review pre-registered objective → tune → repeat
                              ↓ freeze parameters/design
untouched OOS validation → measure once; no tuning loop
```

The calibration objective and constraints must be declared before searching;
“optimal” does not mean highest backtest return. If OOS results cause a rule or
parameter change, that OOS is contaminated: record it, discard it for promotion,
recalibrate on IS, and reserve a fresh holdout. Gate 2 only evaluates the frozen
OOS sub-stage. Walk-forward tuning is allowed only as nested train-before-test
folds specified before the run; each fold's evaluation segment remains unseen by
its own calibration.

## Stage records and risk-event schema

Every pipeline contains one record per top-level stage (`research`, `backtest`,
`paper`, `live`, `live_production`) with `status`, `updated_at`, `gate`,
`performance`, `issues`, `risk_events` and `notes`.

Stage 3 paper and Stage 4 incubation are primarily execution, safety and
operational tests; statistical edge is a Gate 2 finding and is monitored
continuously in Stage 5. Gate 5 is a continuing production-monitoring gate:
`live_monitoring` must be configured before Gate 4 scaling/Gate 5, with review
cadence, parity metric, slippage-drift threshold, drawdown/tail-risk breach limits,
alpha-decay trigger, data/operations incident trigger, demotion path
(`scale_down` → `gate4_incubation` → `gate3_paper`) and a kill switch
(`mode`, `owner`, `procedure`, `auto_rebalance: false`). Automated liquidation
or rebalancing is not permitted unless separately approved; no market orders.

Each risk event records at least:

```json
{
  "event_id": "unique-id",
  "occurred_at": "ISO timestamp",
  "metric": "daily_expected_shortfall_pct_capital",
  "threshold": 2.0,
  "observed": 2.4,
  "alert_message": "Daily expected-shortfall threshold exceeded.",
  "alert_status": "sent",
  "alert_channel": "approved channel or manual escalation",
  "review_status": "pending"
}
```

Backtest calibration and OOS sub-stage records separately identify `data_split`,
`parameters_frozen`, `status`, trial/report paths, metrics, `risk_events` and
`risk_assessment_status`. For a completed formal OOS evaluation, risk status must
be `assessed`; `not_assessed_legacy` is only for explicitly labeled historical
runs predating this policy. Paper reports likewise must calculate and record
risk status/events. An empty `risk_events` array without a completed assessment
is not proof of no breach.

## Status vocabulary

### Pipeline `lifecycle_status`

| Value | Meaning |
|---|---|
| `active` | Work is advancing at current stage |
| `on_hold` | Intentionally paused |
| `blocked` | Gate failed or high/critical issue blocks advancement |
| `completed` | Live production monitoring gate passed and pipeline is operating within documented limits |
| `retired` | Withdrawn or de-scoped; retained for history |

### Stage / sub-stage status

Top-level stage values: `not_started`, `active`, `on_hold`, `gate_passed`,
`failed`, `completed`. Backtest sub-stage values: `not_started`, `active`,
`on_hold`, `failed`, `completed`. OOS cannot begin before calibration is
completed and parameters are frozen.

### Gate status

`not_evaluated` means no decision; `pending` means under review/hold; `passed`
requires outcome `go` and a decision document; `failed` requires outcome
`no_go` and a summary. A passed gate is not inferred from performance fields.

## Registration, updates and validation

1. Add one pipeline at `current_stage: "research"`; select one or more
   registered `strategy_families` from the numbered strategy universe (required;
   no default), explicitly choose allocation policy and tolerance band or let the
   registry defaults apply,
   record risk limits (pending approval is allowed while designing, not when
   passing Gate 1), record `instrument_risk_profile`, `trial_accounting` in
   `research_design`, and `live_monitoring` (may be `not_configured` until the
   pipeline approaches Gate 4; required before Gate 4 scaling/Gate 5), fill
   `research_design`, set source paths, and initialize later stages/sub-stages
   (including `live_production`) as `not_started`. To use a new strategy family,
   first add it to the strategy universe with owner approval and docs/tests.
2. Update the current stage, sub-stage, metrics, reports, trial accounting,
   issues and risk events as work occurs. Keep JSON and linked evidence/decision
   docs synchronized.
3. Record freeze and gate decisions in `docs/decisions/` before changing the
   registry state. A Gate 2 pass needs both frozen calibration and untouched OOS
   evidence plus trial/multiple-testing disclosure; a risk breach must remain
   visible and be manually dispositioned. Gate 4 scaling/Gate 5 need configured
   `live_monitoring` and a kill switch; Gate 5 decisions record continue, scale
   down or demote.
4. Check the registry:

```bash
python -m governance.pipeline_registry validate
python -m governance.pipeline_registry list
python -m governance.pipeline_registry show <pipeline-id>
```

Validation rejects malformed statuses, missing/duplicate/unknown
`strategy_families` references, unknown allocation-policy references, invalid
weights/bands, invalid registry defaults, incomplete approved risk thresholds,
leveraged profiles missing required stress/gap assumptions, Gate 2+ without
trial-count/multiple-testing disclosure, OOS without frozen calibration, missing
risk-event delivery/review fields, unconfigured monitoring or kill switch for
Gate 4/5, automatic-rebalance kill switches, stage skipping, invalid gates and
nonexistent source/decision paths.
`list` and `show` display the effective record after defaults are applied.
Registration is bookkeeping, not approval to trade; it never overrides
`AGENTS.md` safety rules or stage gates.

## Related

- [Governance overview](README.md)
- [Validation gates](validation-gates.md)
- [Strategy universe policy](strategy-universe.md)
- [Strategy universe catalog](strategies/strategy_universe.json)
- [Data policy](data-policy.md)
- [Data policy catalog](data/policy.json)
- [Decision 0012: data-usage assignments](../docs/decisions/0012-data-usage-assignments.md)
- [Decision 0014: Gate 5 production monitoring, leverage stress and trial accounting](../docs/decisions/0014-gate-5-production-monitoring-leverage-and-trial-accounting.md)
- [Allocation policy catalog](allocations/policies.json)
- [Central pipeline registry](pipelines/registry.json)
- [Decision 0008: allocation tolerance bands and risk budgets](../docs/decisions/0008-allocation-tolerance-and-risk-budgets.md)
- [Decision 0009: pipeline and scope defaults](../docs/decisions/0009-pipeline-scope-defaults.md)
- [Decision 0010: strategy universe](../docs/decisions/0010-strategy-universe.md)
- [AGENTS.md](../AGENTS.md)
