# 0008 Pipeline allocation tolerance bands and risk budgets

Status: accepted; risk-measure scope amended by decision 0017  
Date: 2026-12-26  
Source files: `governance/pipelines.md`, `governance/validation-gates.md`,
`governance/pipeline_registry.py`, `governance/pipelines/registry.json`,
`governance/allocations/policies.json`

## Decision

Every strategy pipeline now carries two owner-approved governance controls,
registered before it can pass a new gate or begin formal OOS/paper evaluation:

1. **Allocation tolerance band.** The pipeline selects a policy from
   `governance/allocations/policies.json` and records a per-asset-class tolerance
   band in **absolute percentage points** (for example ±5pp or ±10pp, not a
   relative percent). A weight is permitted when it is inside the policy's
   declared tactical range (where one exists) or within the target ± band.
   Outside both, the weight creates a timestamped allocation-drift event with
   target, actual, deviation, allowed band, alert message, delivery outcome and
   manual-review state.
2. **Risk budget.** The pipeline records an approved capital budget and numeric
   limits for:
   - daily historical VaR (starting at 95% confidence, one-trading-day horizon,
     252-trading-day lookback), as a maximum loss percentage of capital;
   - rolling drawdown over a 21-trading-day window, as a percentage of capital
     (plus evaluation-window/since-inception maximum drawdown for context);
   - maximum gross exposure and single-security/issuer exposure caps.

Sortino ratio is a reported downside-risk performance metric, not a standalone
loss limit in registry schema v2. Sharpe and Sortino are reported together when
data supports them; an owner may later add a pre-registered minimum quality
threshold for either ratio as a separate gate criterion, but it is not a
stop/alert threshold now. Expected shortfall/CVaR was deferred in this record
and is now supported through `daily_var.measure: expected_shortfall` by
decision 0017.

Reaching a registered risk limit (observed value at or beyond the threshold)
requires a risk event with the metric, threshold, observed value, timestamp,
pipeline/phase, report path, alert channel, delivery outcome and manual-review
state. Formal OOS sub-stages and paper stages must record risk assessment and
all events; an empty event list is only "no breach" when the assessment status
is `assessed` (or `not_assessed_legacy` with an explicit historical exemption).

A scheduled recurring portfolio rebalance review is **future scope, not
implemented now**. Out-of-band and limit events are event-driven and reviewed
manually until such a process is approved.

## Why

The previous registry recorded performance, issues and gate decisions but did
not connect the portfolio mandate to actual weights or to a capital-at-risk
budget. Without that, a pipeline could be promoted while quietly drifting from
its approved allocation or without any pre-registered loss threshold. The band
and budget make deviations and breaches explicit, require an alert trail, and
keep the response under human control instead of implying an automatic
rebalance or liquidation.

## Consequences

- `governance/pipelines/registry.json` schema v2 requires the allocation policy,
  tolerance band, approval status, risk budget, allocation events and per-stage
  risk events; `python -m governance.pipeline_registry validate` checks them.
- Approved risk limits require explicit capital, VaR, drawdown and exposure
  thresholds; a new gate pass requires approved allocation tolerance and risk
  limits.
- Formally evaluated OOS sub-stages require completed frozen calibration; a
  risk-assessment status of `assessed` requires approved risk limits.
- Existing pipelines were backfilled with provisional ±5pp bands and null risk
  thresholds in `pending_approval` state. Existing legacy gates and legacy risk
  assessments are preserved through explicit exemption records and do not waive
  approval for any new run or promotion.
- Automated risk monitoring and alert transport are not implemented by this
  decision. Until they are, the responsible operator calculates the metrics,
  records the event and sends the alert through the approved channel; failed
  delivery remains visible and is escalated manually.
- The policy does not approve any particular band or threshold, does not add an
  automatic rebalance, and does not create a periodic review schedule.

## Follow-ups

1. Owner approval of concrete per-pipeline bands, capital budgets, VaR,
   drawdown and exposure limits.
2. Implement and test automated risk/allocation monitoring and alert delivery
   (recording `sent`/`failed` rather than only `pending_manual`).
3. Define a scheduled recurring rebalance-review process and its approval,
   separate from this decision.
4. Revisit whether a Sortino floor, CVaR or other risk metric should become a
   mandatory limit in a later schema version.

## Related

- [Pipeline registry policy](../../governance/pipelines.md)
- [Validation gates](../../governance/validation-gates.md)
- [Allocation policy catalog](../../governance/allocations/policies.json)
- [Central pipeline registry](../../governance/pipelines/registry.json)
- [Backtest and evidence](../backtest-evidence.md)
- [Runbook](../runbook.md)
