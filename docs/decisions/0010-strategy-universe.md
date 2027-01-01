# 0010 Focused strategy universe

Status: accepted  
Date: 2026-12-28  
Source files: `governance/strategies/strategy_universe.json`,
`governance/strategy_universe.py`, `governance/pipeline_registry.py`,
`governance/pipelines/registry.json`

## Decision

Add a canonical **strategy universe** catalogue at
`governance/strategies/strategy_universe.json`. It is the strategy-side
counterpart of the shared security universe in `core/universes/` and defines the
only strategy families pipelines may use.

Every pipeline in `governance/pipelines/registry.json` now declares a required
`strategy_families` list. Validation rejects a missing/empty list, duplicate
entries and any family ID not registered in the catalogue. The first family is
the primary family; multiple entries are allowed for a genuine multi-sleeve
design. There is no default family: registration must select from the strategy
universe.

Each registered family also has a stable positive integer `number` (`#1`..`#8`)
for convenient reference in docs, policy and CLI output. The number is a display
shorthand; the registry stores the stable family ID. `governance.strategy_universe
show` accepts an ID, `1`, or `#1`.

Registry schema version moves from 2 to 3 to record the new required field.

### Registered families (initial focus set)

| No. | ID | Family |
|---|---|---|
| #1 | `trend_momentum` | Trend-following & momentum |
| #2 | `mean_reversion` | Mean reversion |
| #3 | `volatility_harvesting` | Volatility harvesting & risk premium |
| #4 | `relative_value_arbitrage` | Relative-value & valuation arbitrage |
| #5 | `statistical_arbitrage` | Statistical arbitrage |
| #6 | `factor_risk_premia` | Factor & risk-premia investing |
| #7 | `event_driven_macro` | Event-driven & macro regime |
| #8 | `machine_learning` | Machine learning & adaptive models |

`high_frequency` and `market_making` are explicitly listed under `excluded`, not
as registered families.

Existing pipelines are mapped as:

- `strategy_1` → #1 `trend_momentum`
- `adaptive_trading` → #2 `mean_reversion` (primary), #1 `trend_momentum`
- `hybrid_sma_rsi` → #1 `trend_momentum`
- `mtf_rsi_pullback` → #1 `trend_momentum`

## Why

The repository already registers individual strategy pipelines and a shared
security universe, but there was no controlled taxonomy describing which kinds
of strategy are in scope. A focus set prevents ad-hoc strategy families from
entering the registry and makes research feasibility explicit.

The initial draft list was refined before adoption:

- split mean reversion from volatility harvesting/rebalancing;
- split relative-value/valuation arbitrage from statistical arbitrage;
- removed high-frequency trading and market making because the Alpaca paper
  path, limit-only/capped orders, daily IEX bars and lack of low-latency
  infrastructure cannot support them;
- added event-driven/macro regime;
- tightened factor search to documented factor/risk-premia investing;
- kept machine learning as a conditional cross-cutting family with explicit
  leakage/overfitting controls;
- recorded that LLM/agent output is research input, not a strategy family or
  automatic signal.

## Consequences

- New pipelines must choose registered `strategy_families`; unknown IDs fail
  validation.
- `fit` values (`primary`, `conditional`, `research_only`) describe current
  feasibility but do not grant approval or replace the stage gates.
- Adding/removing/renaming a family requires a catalogue update plus tests and
  docs; existing pipelines must be re-mapped before removing a family.
- Registration remains bookkeeping. Allocation tolerance, risk budgets, gate
  decisions, paper safety and broker invariants are unchanged.
- The strategy universe is a formal registry control; no execution, broker or
  data code changed.

## Related

- [Strategy universe policy](../../governance/strategy-universe.md)
- [Strategy universe catalogue](../../governance/strategies/strategy_universe.json)
- [Pipeline registry policy](../../governance/pipelines.md)
- [Central pipeline registry](../../governance/pipelines/registry.json)
- [Decision 0009: pipeline and scope defaults](0009-pipeline-scope-defaults.md)
