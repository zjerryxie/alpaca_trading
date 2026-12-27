# Repository Governance

Status: canonical  
Last reviewed: 2026-12-26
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

1. **Stage order is strict:** `research → backtest → paper → live`.
   Do not skip a stage, and do not run a later stage while an earlier gate is
   failed or unreviewed.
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
9. **Every pipeline is registered.** Each strategy pipeline is recorded in the
   central registry at `governance/pipelines/registry.json` with its current
   stage, lifecycle status, per-stage performance, issues and gate decisions.
   See [Pipeline registry policy](pipelines.md).
10. **Allocation and risk alerts prompt human review.** Each pipeline registers
    an allocation tolerance band and an owner-approved risk budget. A weight
    outside its allowed range, or a risk threshold reached, must be recorded as
    a timestamped event with alert delivery and manual-review state. Alerts never
    trigger an automatic rebalance or liquidation, and no scheduled rebalance
    review is implemented yet.

## Stage-gate workflow

The detailed gates, metrics, parity checks and templates are in
[Validation gates](validation-gates.md). The short version:

| Stage | Block | Purpose | Gate to advance |
|---|---|---|---|
| 1. Research | `research/` | Inherit allocation/risk policy; define security selection, model/data-cost design and IS-only diagnostics | Allocation band and risk budget approved; selection/model/calibration protocol documented; OOS reserved |
| 2. Backtest | `backtest/` | IS-only calibration loop, freeze, then untouched OOS measurement with no tuning | Frozen calibration + OOS metrics/risk assessment pass; breaches recorded/reviewed |
| 3. Paper | `paper_trading/` | Prove forward execution, safety controls, risk-limit monitoring and parity | Duration/sample, metrics, >90% parity, risk event review and journal reconciliation pass |
| 4. Live | operational execution | Small-capital incubation of live slippage, fills and operations | Live incubation metrics and parity pass; explicit decision to scale or revert |

Each gate is a **go/no-go** decision. If a gate fails, the strategy stays in
its current stage, returns to research/backtest with a fresh holdout if
parameters change, or is retired. Restart the paper clock after any rule change.

## Pipeline registry

Multiple strategy pipelines share this one policy. Each pipeline is registered
once in the central repository at `governance/pipelines/registry.json` and
tracked from `research` to `live` with:

- overall lifecycle status: `active`, `on_hold`, `blocked`, `completed`,
  `retired`;
- `current_stage`, `next_step` and the stage gate state;
- registered allocation policy, tolerance band and approval state, approved
  risk capital/limits, research selection/model design;
- registry defaults applied when those fields are omitted: `balanced_70_10_20`
  (70% equity / 10% fixed income / 20% cash), a ±5pp tolerance band, and the
  `ETF_universe` investment universe; explicit pipeline values override them;
- IS calibration and frozen OOS sub-stage records, per-stage metrics, reports,
  risk breaches/alert delivery and manual-review decisions.

The schema, status vocabulary, update procedure and validation rules are in
[Pipeline registry policy](pipelines.md). Check the registry with:

```bash
python -m governance.pipeline_registry validate
python -m governance.pipeline_registry list
```

Registration is bookkeeping, not approval; the gates in
[Validation gates](validation-gates.md) still control promotion.

## Required artifacts by stage

- **Research:** registered allocation policy/band and risk limits (or the
  registry defaults), research note, universe/scope from `core/universes/`
  (default `ETF_universe`), security-selection/model/data-cost design, IS
  diagnostic and calibration protocol, reserved OOS window.
- **Backtest:** IS calibration trial log + freeze record; untouched OOS
  `reports/backtest/` Markdown + JSON, benchmark/slippage/risk evidence and
  breach/alert records, plus decision record under `docs/decisions/`.
- **Paper:** `reports/paper_trading/` Markdown + JSON, `logs/` order journal and
  reconciliation, execution parity and risk-limit assessment/breach/alert
  records, and a paper-run record under `docs/profiles/`. The recurring scheduled
  allocation review remains future scope, not an implemented process.
- **Live:** explicit decision record, live safety checklist, small-capital
  incubation log, live-vs-paper/backtest parity review and scaling decision.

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
- [Central pipeline registry](pipelines/registry.json)
- [AGENTS.md](../AGENTS.md)
- [Backtest and evidence](../docs/backtest-evidence.md)
- [Execution safety](../docs/execution-safety.md)
- [Runbook](../docs/runbook.md)
- [AGENTS.md](../AGENTS.md)
