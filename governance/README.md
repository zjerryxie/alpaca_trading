# Repository Governance

Status: canonical  
Last reviewed: 2026-12-25  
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

## Stage-gate workflow

The detailed gates, metrics, parity checks and templates are in
[Validation gates](validation-gates.md). The short version:

| Stage | Block | Purpose | Gate to advance |
|---|---|---|---|
| 1. Research | `research/` | Form hypothesis, define scope/data, run IS-only diagnostics | Documented thesis, data/cost model and frozen candidate parameters |
| 2. Backtest | `backtest/` | Prove edge out-of-sample / walk-forward on historical data | Backtest OOS metrics meet thresholds; no OOS tuning; report written |
| 3. Paper | `paper_trading/` | Prove forward execution, safety controls and parity with backtest | Paper duration/sample, metrics and >90% parity check pass; journal reconciled |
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
- per-stage performance metrics, report paths, issues and decision trail.

The schema, status vocabulary, update procedure and validation rules are in
[Pipeline registry policy](pipelines.md). Check the registry with:

```bash
python -m governance.pipeline_registry validate
python -m governance.pipeline_registry list
```

Registration is bookkeeping, not approval; the gates in
[Validation gates](validation-gates.md) still control promotion.

## Required artifacts by stage

- **Research:** research note or `research/ideas/` entry, universe/scope from
  `core/universes/`, IS-only diagnostic evidence, frozen candidate parameter set.
- **Backtest:** `reports/backtest/` Markdown + JSON report, benchmark and
  slippage evidence, and a decision record under `docs/decisions/`.
- **Paper:** `reports/paper_trading/` Markdown + JSON reports, `logs/` order
  journal reconciliation, execution parity comparison over the exact paper dates,
  and a paper-run record under `docs/profiles/`.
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
