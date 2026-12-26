# Pipeline Registry Policy

Status: canonical
Last reviewed: 2026-12-25
Applies to: every strategy candidate in `research/`, `backtest/`, `paper_trading/` and `live`
Source files: `governance/pipelines/registry.json`, `governance/pipeline_registry.py`

This document defines the **central pipeline repository** and the status model
used to track each distinct strategy pipeline from research to live.

`governance/validation-gates.md` remains the authority for the stage sequence,
metrics and gate criteria. This document adds the registry record that says
**which pipelines exist, where each one is, what stopped or moved it, what each
stage measured, and what decision was made**.

## What is a pipeline?

A **pipeline** is one registered strategy candidate moving through the strict
stage sequence:

```text
research → backtest → paper → live
```

Register a pipeline once, with a stable unique `id`, and update that same
record as it advances. Do not create a new pipeline for each run, symbol or
parameter tweak. A materially different strategy design (for example a v2 rule
set after a failed v1) should either be a new pipeline id or a clearly recorded
reset on the existing pipeline with a fresh holdout and decision record.

The central repository is:

```text
governance/pipelines/registry.json
```

There is exactly one registry. Pipelines are not tracked in ad-hoc notes or
profile files alone; those documents hold evidence and narrative, while the
registry holds the canonical machine-readable status.

## Pipeline record

Each entry in `pipelines` has these required fields:

| Field | Meaning |
|---|---|
| `id` | Stable lowercase snake_case identifier, unique across the registry |
| `name` | Human-readable pipeline name |
| `summary` | One-sentence hypothesis / purpose |
| `lifecycle_status` | Overall state: `active`, `on_hold`, `blocked`, `completed`, `retired` |
| `current_stage` | Where the pipeline currently sits: `research`, `backtest`, `paper`, `live` |
| `next_step` | Concrete next action, or why it is stopped / on hold |
| `registered_at`, `updated_at` | ISO dates (`YYYY-MM-DD`) |
| `scope` | Symbols/universe/benchmark scope; uses `core/universes/` names |
| `source_paths` | Repo paths holding the pipeline's code/config/evidence |
| `stages` | One record for each of `research`, `backtest`, `paper`, `live` |

### `stages` record

Each stage contains:

```json
{
  "status": "active",
  "updated_at": "2026-12-25",
  "gate": {
    "status": "pending",
    "outcome": null,
    "decided_at": null,
    "decision_id": null,
    "decision_path": null,
    "summary": "Gate not yet evaluated."
  },
  "performance": {
    "metrics": {},
    "report_paths": [],
    "notes": ""
  },
  "issues": [],
  "notes": ""
}
```

- **`performance`** records the actual measured numbers for that stage (Sharpe,
  max drawdown, profit factor, execution parity, uptime, slippage sweep,
  duration/sample, etc.) and links to reports. Use `null` for a metric that was
  not measured; never invent a number. Runtime reports may live under the
  gitignored `reports/` tree, while tracked decision/profile docs may also be
  listed. Include a short `notes` explanation when evidence is exploratory.
- **`issues`** is a list of open or resolved problems at that stage. Each item
  requires `id`, `severity`, `status`, `summary`, `opened_at` and
  `resolved_at` (`null` unless `closed`).
- **`gate`** records the stage go/no-go result and its decision trail.

## Status vocabulary

### Pipeline `lifecycle_status`

| Value | Meaning |
|---|---|
| `active` | Pipeline is being worked or is advancing through its current stage |
| `on_hold` | Intentionally paused (waiting for time, data, review, or design work); no active advancement |
| `blocked` | A gate failed or a high/critical open issue prevents advancement; remediation or retirement is required |
| `completed` | Live incubation and final gate passed; scaling decision accepted (terminal success at `live`) |
| `retired` | Withdrawn, failed, or de-scoped; kept for history and not advanced |

### Stage `status`

| Value | Meaning |
|---|---|
| `not_started` | Stage has not begun (only valid after `current_stage`) |
| `active` | Work is underway at this stage |
| `on_hold` | Paused at this stage |
| `gate_passed` | Gate passed; stage evidence exists and the pipeline may advance |
| `failed` | Gate failed or evidence is insufficient; pipeline cannot advance |
| `completed` | Stage fully closed (used for completed live incubation) |

### Gate `status` and `outcome`

| `gate.status` | `gate.outcome` | Meaning |
|---|---|---|
| `not_evaluated` | `null` | No gate decision yet |
| `pending` | `null` or `hold` | Under review or waiting on more evidence |
| `passed` | `go` | Gate criteria met and explicit decision record exists |
| `failed` | `no_go` | Gate criteria not met; stay/return or retire |

A `passed` gate must name a real decision document under `docs/decisions/`
(`decision_id`, `decision_path`, `decided_at`, and `summary`). A failed gate
must include a summary explaining the failed criteria; its decision record is
added when the no-go/hold outcome is formally recorded.

When a pipeline advances, mark the passed stage `gate_passed` (or `completed`
once fully closed), move `current_stage` to the next stage, and keep every later
stage `not_started` with a `not_evaluated` gate. Never mark a later stage active
while an earlier gate is failed, missing or pending.

### Issue severity and status

- **Severity:** `low`, `medium`, `high`, `critical`.
- **Status:** `open`, `mitigated`, `closed`.
- A `closed` issue requires `resolved_at`. High/critical open issues at the
  current stage normally make the pipeline `blocked` or `on_hold`.

## Registration and update procedure

1. **Register** a new strategy candidate by adding one entry to
   `governance/pipelines/registry.json` at `current_stage: "research"` with
   `lifecycle_status: "active"`, all later stages `not_started`, source paths,
   scope and the hypothesis summary.
2. **Record work** by updating the current stage's `status`, `performance`,
   `issues`, `notes`, and `updated_at`. Keep the registry and the linked
   profile/run/decision docs consistent in the same change.
3. **Record gate decisions** in `docs/decisions/` first, then set the stage
   `gate` and update `lifecycle_status`, `current_stage` and `next_step`.
   A gate can never pass without the evidence in
   `governance/validation-gates.md` and an explicit decision record.
4. **Stop / pause / retire** explicitly:
   - `on_hold` — intentional pause, state why in `next_step` and the stage.
   - `blocked` — failed gate or high/critical open issue; state the remediation.
   - `retired` — no further promotion; keep the record for history.
5. **Validate** before committing:

```bash
python -m governance.pipeline_registry validate
python -m governance.pipeline_registry list
python -m governance.pipeline_registry show <pipeline-id>
```

## Enforcement rules

`governance/pipeline_registry.py` rejects a registry that:

- has duplicate or malformed pipeline ids;
- omits any stage or uses an unknown status/severity/outcome;
- has a non-`not_started` stage after `current_stage`;
- has a stage before `current_stage` whose gate is not `passed`;
- marks a gate `passed` without `outcome: go`, a date, and an existing
  decision document path;
- marks a stage `gate_passed`/`completed` without a passed gate, or `failed`
  without a failed gate;
- marks `lifecycle_status: completed` before `live` has a passed gate;
- marks `lifecycle_status: blocked` without a failed current gate or an open
  high/critical issue;
- closes an issue without a `resolved_at` date;
- points `source_paths` at paths that do not exist.

The registry never weakens `AGENTS.md` safety rules or
`governance/validation-gates.md` thresholds. A pipeline can be `active` in
research without being evidence; registration is not approval to trade.

## Example

```json
{
  "id": "example_pipeline",
  "name": "Example SMA candidate",
  "summary": "Hold an ETF when its fast SMA is above its slow SMA.",
  "lifecycle_status": "active",
  "current_stage": "research",
  "next_step": "Run IS-only diagnostic and document the thesis.",
  "registered_at": "2026-12-25",
  "updated_at": "2026-12-25",
  "scope": {"symbols": ["XLK"], "benchmark": "SPY"},
  "source_paths": ["research/strategies/example_pipeline"],
  "stages": {
    "research": {
      "status": "active",
      "updated_at": "2026-12-25",
      "gate": {
        "status": "not_evaluated",
        "outcome": null,
        "decided_at": null,
        "decision_id": null,
        "decision_path": null,
        "summary": "Gate 1 not evaluated."
      },
      "performance": {"metrics": {}, "report_paths": [], "notes": ""},
      "issues": [],
      "notes": "Idea staged."
    },
    "backtest": {"status": "not_started", "...": "..."},
    "paper": {"status": "not_started", "...": "..."},
    "live": {"status": "not_started", "...": "..."}
  }
}
```

## Related

- [Governance overview](README.md)
- [Validation gates and metrics](validation-gates.md)
- [Central pipeline registry](pipelines/registry.json)
- [AGENTS.md](../AGENTS.md)
