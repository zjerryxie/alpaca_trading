# 0009 Pipeline and scope defaults

Status: accepted  
Date: 2026-12-26  
Source files: `governance/pipelines/registry.json`,
`governance/allocations/policies.json`, `governance/pipeline_registry.py`,
`core/universes/__init__.py`, `paper_trading/cli.py`, `backtest/cli.py`

## Decision

The registry now defines owner-set registration defaults:

| Setting | Default |
|---|---|
| Allocation | 70% stock/equity, 10% bond/fixed income, 20% cash (`balanced_70_10_20`) |
| Allocation tolerance band | ±5 percentage points |
| Investment universe | `ETF_universe` |

Defaults apply only when a pipeline omits the corresponding field. An explicit
pipeline value overrides the default, so existing pipelines keep their recorded
allocation policy, band and universe.

### Registration behavior

- `asset_allocation_policy` may be omitted and resolves to
  `balanced_70_10_20`.
- `allocation_tolerance_band_pct_points` may be omitted and resolves to a single
  5pp band; a single number applies to every asset class in the selected policy,
  while an explicit per-class map is still accepted.
- `allocation_tolerance_status` defaults to `pending_approval`. Defaults never
  imply gate approval; a new gate still requires approved risk limits and
  allocation tolerance.
- `scope.universe` defaults to `ETF_universe`; an omitted `scope` resolves to
  `{"universe": "ETF_universe"}` while a supplied scope keeps its explicit
  symbols and benchmark.
- `python -m governance.pipeline_registry list` and `show` display the effective
  record after defaults are applied.

### Process scope behavior

When neither `--universe` nor explicit `--symbols` is given, paper and backtest
multi-symbol modes use `ETF_universe`. Explicit `--symbols` remains an override.
Single-symbol paper/backtest and research modes validate their symbol against
`--universe` or the default `ETF_universe`; an explicit different universe file
is the override. Reports record the effective universe when a universe (explicit
or default) was used.

## Why

The shared universe loader already named `ETF_universe` as its default, but the
paper/backtest CLIs still fell back to a small hard-coded `AAPL/MSFT/SPY` list,
and pipeline registration required repeating an allocation and band even when the
owner wanted one standard baseline. These defaults make the common case explicit
and consistent while preserving deliberate overrides.

## Consequences

- `governance/pipelines/registry.json` schema remains version 2; its top-level
  `defaults` object is validated alongside the policy catalog and `ETF_universe`
  file.
- A pipeline may omit allocation, band, status and universe fields; validation
  resolves them before checking the rest of the record.
- `balanced_70_10_20` is the default policy; `balanced_60_30_10` remains an
  alternative, and single-ETF pipelines explicitly use
  `single_equity_etf_tactical_cash`.
- Paper/backtest invocation with no symbol scope now expands to all 32
  `ETF_universe` instruments instead of three hard-coded symbols. Review dollar
  caps and intended exposure before such a run.
- Default allocation tolerance remains `pending_approval`; no pipeline gains a
  gate pass, approval or permission to trade from these defaults.

## Follow-ups

- Owner approval of any per-pipeline allocation tolerance and risk limits
  remains required.
- Research prototypes default to the shared universe; their legacy/starter
  research scopes remain explicit overrides. Promotion still uses the registry
  defaults and shared universe rules.

## Related

- [Pipeline registry policy](../../governance/pipelines.md)
- [Allocation policy catalog](../../governance/allocations/policies.json)
- [Central pipeline registry](../../governance/pipelines/registry.json)
- [Shared universes](../universes.md)
- [Runbook](../runbook.md)
