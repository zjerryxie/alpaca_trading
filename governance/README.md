# Repository Governance

Status: canonical  
Last reviewed: 2027-01-01
Applies to: `research/`, `backtest/`, `paper_trading/`, `core/`, `docs/`

This folder is the top-level policy and stage-gate authority for the whole
repository. It applies equally to paper trading, historical backtesting and
research staging. Code and tests remain the source of truth for behavior;
`AGENTS.md` remains the behavioral rulebook; this governance layer defines how a
strategy earns the right to advance from one stage to the next.

## Why `governance/`

`governance/` is preferred over `policy/` or `workflow/` because it contains
both:

- **policy** — mandatory safety, evidence and live-capital rules; and
- **workflow gates** — the ordered stages and quantitative exit criteria.

`workflow/` alone sounds procedural and does not imply approval gates;
`policy/` alone sounds static and does not carry the stage sequence. A strategy
must pass through governance before it can run in a later block.

## Non-negotiable rules

1. **Stage order is strict:** `research → backtest → paper → live → live_production`.
   Do not skip a stage, and do not run a later stage while an earlier gate is
   failed or unreviewed. Gate 5 is a continuing live-production monitoring
   gate; passing Gate 4 scales only within documented, monitored limits.
2. **Every stage ends with a gate and a decision.** A stage is not promoted
   because the code runs or a single metric looks good; it is promoted when the
   required evidence, metrics, reports and decision record all exist.
3. **Paper is the default.** Live trading remains locked unless both
   `ALPACA_PAPER=false` and `ALPACA_ALLOW_LIVE=I_UNDERSTAND_LIVE_TRADING` are
   deliberately set, and a governance decision record authorizes small-capital
   incubation.
4. **No market orders.** Execution uses limit orders through
   `paper_trading/execution/broker.py`. Per-order and per-position caps fail
   closed.
5. **Research is staging only.** Research may generate ideas, prototypes and
   in-sample diagnostics, but research results are not evidence and are never
   wired directly into live orders.
6. **Freeze before out-of-sample and paper.** Do not tune parameters on OOS or
   during paper trading. If a strategy changes during paper, the paper clock
   restarts.
7. **Reports are required.** Backtest and paper processes write timestamped
   Markdown + JSON performance reports under `reports/backtest/` and
   `reports/paper_trading/`. Missing reports or unreconciled journals block
   promotion.
8. **No client claims.** This is a personal research/paper project. Never
   describe a result as a fund track record or a profit guarantee.
9. **Every pipeline is registered and mapped to a strategy family.** Each
   strategy pipeline is recorded in the central registry at
   `governance/pipelines/registry.json` with its current stage, lifecycle
   status, per-stage performance, issues and gate decisions. On registration it
   must select one or more families from the focused numbered
   [strategy universe](strategy-universe.md)
   (`governance/strategies/strategy_universe.json`, currently `#1`
   `two_tranche_adjustable_stop`, `#2` `mean_reversion` and `#3`
   `vwma_volume_breakdown`) and declare their IDs in
   `strategy_families`; missing or unlisted families are rejected.
   See [Pipeline registry policy](pipelines.md).
10. **Allocation and risk alerts prompt human review.** Each pipeline registers
    an allocation tolerance band and an owner-approved risk budget. A weight
    outside its allowed range, or a risk threshold reached, must be recorded as
    a timestamped event with alert delivery and manual-review state. Alerts never
    trigger an automatic rebalance or liquidation, and no scheduled rebalance
    review is implemented yet.
11. **Researcher focus is role-specific for quantitative research.** The
    quantitative researcher/strategist focus is the
    [Quantitative Researcher Checklist](quant-researcher-checklist.md): factor
    identification/data hygiene, single-factor IC/ICIR/decay, selection and
    factor-matrix construction, net portfolio simulation/costs/OOS, and return
    attribution/MCTR/implementation shortfall. It applies to quantitative
    research only, **not macro/discretionary or other researchers**, and its
    metrics are pre-registered starting references rather than automatic gates.
    All roles still follow the strategy universe, data policy and validation
    gates.
12. **Data follows the data policy and usage assignment.** Every dataset moves
    through collection (source) → cleaning → normalization → split into
    calibration / validation / out-of-sample → data-usage assignment → backup →
    storage (local cache, MySQL, ...). Formal work must record provenance, split
    manifest, assigned partition/stage, backup/restore status and approved
    storage target. Calibration and validation never count as Gate 2 evidence;
    out-of-sample is single-use after design freeze and supports Gate 2 only;
    forward paper data supports Gate 3; live production data supports Gate 4
    incubation and Gate 5 ongoing monitoring. See
    [Data policy](data-policy.md).
13. **Disclose the search and stress the tails.** Gate 2 requires pre-registered
    and actual trial counts plus a multiple-testing adjustment/trial-count
    disclosure, not just the surviving candidate. Leveraged/inverse/high-
    volatility designs must pre-register and report the 2020 COVID crash and
    2022 bear stress windows, overnight gap/stop slippage, ex-distribution gap
    handling and volatility-decay/financing costs before Gate 1/Gate 2.
14. **Production monitoring has a kill switch and demotion path.** Gate 4/5
    require configured `live_monitoring`, a documented manual or automated kill
    switch, and the demotion path: scale down → Gate 4 incubation → Gate 3 paper.
    No automatic rebalancing or liquidation is permitted unless separately
    approved, and no market orders.
15. **Financial data is not i.i.d. and gates differ from generic industry
    backtests.** Unlike image or social-media text datasets, financial markets
    are one non-stationary, serially dependent, adaptive realized path with low
    signal-to-noise, overlapping labels and execution costs. Random splits leak
    the future; reused test sets become validation sets. Our gates therefore
    require chronological splits with purge/embargo, pre-registered trials and
    multiple-testing accounting, single-use OOS after full freeze, realistic
    fills/costs/risk, forward paper and live incubation, and continuing Gate 5
    production monitoring. A generic industry-style single backtest with a
    headline Sharpe is not decision-grade here. See
    [Validation gates](validation-gates.md#why-financial-validation-differs-from-non-financial-data-and-industry-backtest-gates).

## Stage-gate workflow

The detailed gates, metrics, parity checks and templates are in
[Validation gates](validation-gates.md). The short version:

| Stage | Block | Purpose | Gate to advance |
|---|---|---|---|
| 1. Research | `research/` | Inherit allocation/risk policy and data policy; define security selection, model/data-cost design and IS-only diagnostics | Allocation band and risk budget approved; data source/cleaning/normalization/split manifest and data-usage assignment IDs documented; selection/model/calibration protocol documented; calibration/validation/OOS reserved |
| 2. Backtest | `backtest/` | IS-only calibration loop, single validation selection pass, freeze, then single-use untouched OOS measurement with no tuning | Frozen calibration + validation selection + untouched OOS metrics/risk assessment pass; breaches recorded/reviewed; data backup/storage recorded |
| 3. Paper | `paper_trading/` | Prove forward execution, safety controls, risk-limit monitoring and parity with new forward data (execution/safety test, not alpha proof) | Duration/sample, metrics, >90% parity, risk event review and journal reconciliation pass |
| 4. Live | operational execution | Small-capital incubation of live slippage, fills and operations | Live incubation metrics and parity pass; explicit decision to scale within documented limits or revert |
| 5. Live production | operational execution | Scaled live production monitoring: parity/slippage drift, drawdown/tail risk, alpha decay, incidents and kill switch | Gate 5 continuing review: monitoring configured, thresholds met, risk/ops events dispositioned, continue/scale-down/demote decision |

Each gate is a **go/no-go** decision. If a gate fails, the strategy stays in
its current stage, returns to research/backtest with a fresh holdout if
parameters change, or is retired. Restart the paper clock after any rule change.
Gate 5 failure/hold follows the documented demotion path: scale down → Gate 4
incubation → Gate 3 paper.

## Pipeline registry

Multiple strategy pipelines share this one policy. Each pipeline is registered
once in the central repository at `governance/pipelines/registry.json` and
tracked from `research` to `live` with:

- overall lifecycle status: `active`, `on_hold`, `blocked`, `completed`,
  `retired`;
- `current_stage` (`research`, `backtest`, `paper`, `live`, `live_production`),
  `next_step` and the stage gate state;
- registered strategy families from the focused strategy universe;
- registered allocation policy, tolerance band and approval state, approved
  risk capital/limits, research selection/model design, trial accounting and
  instrument risk profile;
- live monitoring configuration, demotion path and kill switch;
- registry defaults applied when those fields are omitted: `balanced_70_10_20`
  (70% equity / 10% fixed income / 20% cash), a ±5pp tolerance band, and the
  `ETF_universe` investment universe; explicit pipeline values override them;
- IS calibration and frozen OOS sub-stage records, per-stage metrics, reports,
  risk breaches/alert delivery and manual-review decisions, including Gate 5
  production monitoring decisions.

The schema, status vocabulary, update procedure and validation rules are in
[Pipeline registry policy](pipelines.md). Check the registry with:

```bash
python -m governance.pipeline_registry validate
python -m governance.pipeline_registry list
```

Registration is bookkeeping, not approval; the gates in
[Validation gates](validation-gates.md) still control promotion.

## Required artifacts by stage

- **Research:** registered strategy family/families from
  `governance/strategies/strategy_universe.json`, registered allocation
  policy/band and risk limits (or the registry defaults), research note,
  universe/scope from `core/universes/` (default `ETF_universe`),
  security-selection/model/data-cost design, instrument risk profile and
  leveraged stress assumptions where applicable, pre-registered trial
  accounting/multiple-testing protocol, data-policy lifecycle record
  (source manifest, cleaning/normalization logs, calibration/validation/OOS
  split manifest, data-usage assignment IDs, backup and storage target), IS
  diagnostic and calibration protocol, reserved OOS window; for quantitative
  researcher work, the Quantitative Researcher Checklist record (with
  `not_applicable` items justified and pre-registered thresholds).
- **Backtest:** IS calibration trial log + trial accounting/multiple-testing
  disclosure + freeze record; validation selection record (single pass);
  untouched single-use OOS `reports/backtest/` Markdown + JSON,
  benchmark/slippage/risk evidence, leveraged stress/gap/ex-distribution/decay
  evidence where applicable, breach/alert records, plus decision record under
  `docs/decisions/`. OOS supports Gate 2 only.
- **Paper:** `reports/paper_trading/` Markdown + JSON, `logs/` order journal and
  reconciliation, execution parity and risk-limit assessment/breach/alert
  records, and a paper-run record under `docs/profiles/`. The recurring scheduled
  allocation review remains future scope, not an implemented process.
- **Live:** explicit decision record, live safety checklist, small-capital
  incubation log, live-vs-paper/backtest parity review, scaling/monitoring
  configuration and kill-switch readiness.
- **Live production:** periodic monitoring reports under `reports/live/` (or
  documented equivalent), parity/slippage/drawdown/tail-risk/decay/ops metrics,
  risk/ops event and alert-disposition records, kill-switch test/readiness and
  Gate 5 continue/scale-down/demote decision record.

## Change control

- Changing strategy rules during paper restarts the paper period from zero.
- Changing parameters after seeing OOS contaminates that OOS window; discard it
  and use a fresh holdout.
- A governance or gate change requires updating this folder and the linked docs
  in the same change.
- Safety rules in `AGENTS.md` and execution guards in
  `paper_trading/execution/broker.py` are never weakened to satisfy a gate.

## Related

- [Governance overview](README.md)
- [Validation gates and metrics](validation-gates.md)
- [Pipeline registry policy](pipelines.md)
- [Strategy universe policy](strategy-universe.md)
- [Strategy universe catalog](strategies/strategy_universe.json)
- [Data policy](data-policy.md)
- [Data policy catalog](data/policy.json)
- [Quantitative Researcher Checklist](quant-researcher-checklist.md)
- [Decision 0012: data-usage assignments](../docs/decisions/0012-data-usage-assignments.md)
- [Decision 0013: quantitative researcher checklist](../docs/decisions/0013-quant-researcher-checklist.md)
- [Decision 0014: Gate 5 production monitoring, leverage stress and trial accounting](../docs/decisions/0014-gate-5-production-monitoring-leverage-and-trial-accounting.md)
- [Decision 0015: Financial validation vs non-financial data and industry backtest gates](../docs/decisions/0015-financial-validation-vs-nonfinancial-and-industry-backtests.md)
- [Central pipeline registry](pipelines/registry.json)
- [AGENTS.md](../AGENTS.md)
- [Backtest and evidence](../docs/backtest-evidence.md)
- [Execution safety](../docs/execution-safety.md)
- [Runbook](../docs/runbook.md)
- [AGENTS.md](../AGENTS.md)
