# Strategy Universe

Status: canonical  
Last reviewed: 2027-01-02  
Source files: `governance/strategies/strategy_universe.json`, `governance/strategy_universe.py`, `governance/pipelines/registry.json`  
Applies to: every pipeline registered in `governance/pipelines/registry.json`

## Purpose

The **strategy universe** is the focused set of strategy families this workspace
is allowed to research and register. It is the strategy-side counterpart of the
shared security universe in `core/universes/ETF_universe.json`:

- security universe — which symbols may be used;
- strategy universe — which strategy families may be used by a pipeline.

A pipeline must declare `strategy_families` using only IDs listed in
`governance/strategies/strategy_universe.json`. The pipeline validator fails
closed on a missing, empty, duplicate or unregistered family ID. Registration in
the strategy universe is **taxonomy and focus control only** — it does not
approve a strategy, allocation, risk budget, gate pass or order execution. The
normal `research → backtest → paper → live → live_production` gates still apply.

This deliberately narrow focus set is not a claim that other approaches can
never work. It defines what this personal Alpaca ETF/daily-bar repository will
work on now. On 2027-01-01 the prior registered pipelines and strategy families
were cleared and the universe was reset to the single TECL/TQQQ two-tranche
adjustable-stop family; see
[Decision 0016](../docs/decisions/0016-cleanup-and-register-tecl-tqqq-two-tranche.md).

## Registered strategy families

| No. | ID | Family | Core idea | Typical horizon | Fit for current stack |
|---|---|---|---|---|---|
| **#1** | `two_tranche_adjustable_stop` | Two-tranche adjustable stop | Long/flat split position: Tranche A uses a fixed downside stop plus fixed profit target; Tranche B holds a fixed stop until a trigger, then permanently converts to a trailing stop from the running high-water mark | days to months (intrabar protection on daily bars) | **conditional** |
| **#2** | `mean_reversion` | Mean reversion | Long-only/flat or portfolio counter-trend strategy that buys oversold declines and exits at a rolling mean; the initial pilot trades a single unleveraged SPY ETF with volatility-scaled bands and optional RSI confirmation | 2–10 trading days (daily bars) | **primary** |
| **#3** | `vwma_volume_breakdown` | Time-of-day VWMA volume breakdown | Read-only exit-alert overlay for existing long positions: Session VWAP, EXPMA(5/10) and KDJ(9,3,3) provide early warnings, overbought-trim alerts and deep-oversold suppression, while VWMA(5/10/20) bearish stack, KDJ death cross, minimum downward gap and time-of-day-normalized volume conviction confirm a breakdown; closing-auction bars excluded | intraday 15-minute bars, exit alert only | **conditional** |

The JSON catalogue is canonical; it also records aliases, hypothesis, signal
examples, data/execution requirements and evidence focus for the family.

`two_tranche_adjustable_stop` is `conditional` because the current scope is 3x
leveraged TECL/TQQQ: Gate 1/2 require pre-registered `2020_covid_crash` and
`2022_bear` stress scenarios, overnight gap/stop slippage, ex-distribution gap
handling and volatility-decay/financing modeling. The current paper adapter does
not implement the resting OCA/trailing-stop order lifecycle, so the prototype
remains research staging only.

`mean_reversion` is `primary` for its initial single-asset, long-only SPY ETF
pilot because that design fits the current daily-bar paper/backtest stack.
Short legs and cross-sectional stock portfolios are research extensions that
require separately approved data and execution designs.

`vwma_volume_breakdown` is `conditional` because it is an intraday alert-only
overlay on 3x leveraged TECL/TQQQ. It requires approved intraday data-policy
manifests/splits, alert-delivery/manual-review procedure, separate entry and
execution designs, and the same 2020/2022 stress, gap/slippage, ex-distribution
and decay/financing analysis as the other leveraged TECL/TQQQ family. It does
not replace strategy #1's static-stop protection.

### Strategy numbers

Every registered family carries a stable positive integer `number` for
convenient reference (`#1`, `#2`, ...). The numbers are assigned in catalogue
order and must be unique. They are a convenience shorthand in policy, docs and
CLI output; the registry JSON continues to store the stable family **id** in
`strategy_families` so that renaming a display label or reordering docs cannot
break pipeline records. For example, strategy family `#1` is
`two_tranche_adjustable_stop`. This is separate from a pipeline ID such as
`two_tranche_adjustable_stop` (which is one specific registered pipeline
instance, not a family number).

### Quantitative researcher focus

The [Quantitative Researcher Checklist](quant-researcher-checklist.md) applies
to quantitative researcher/strategist work on registered quantitative strategy
families. It is not the macro/discretionary researcher checklist; other
research roles have their own focus while still following this universe, the
data policy and stage gates. Checklist references are starting points, not
automatic gates. Any family marked `research_only` remains a research hypothesis
until execution design is separately approved.

### Fit vocabulary

- **primary** — fits the current daily-bar, long-only ETF paper/backtest stack
  and is expected to be the initial focus.
- **conditional** — allowed, but needs a specific data/execution design and
  pre-registered controls before Gate 1 (for example leveraged/high-volatility
  stress data, PIT macro data or thin cross-section caveats).
- **research_only** — registered as a research hypothesis only; the current
  long-only `PortfolioStrategy`/paper path cannot execute the required
  shorting/hedging/intraday legs. Requires an explicitly approved execution and
  data design before any backtest/paper promotion.

## Pipeline registration

When registering a strategy pipeline, you must select its family/families from
this universe. In `governance/pipelines/registry.json`, every pipeline must
include the stable IDs, for example:

```json
"strategy_families": ["two_tranche_adjustable_stop"]
```

Rules:

- Selection is mandatory: the list must be non-empty, contain no duplicates, and
  every entry must be a registered family ID in
  `governance/strategies/strategy_universe.json` (shown as `#number` in the CLI
  and docs).
- The first entry is the primary family; additional entries are allowed for a
  genuine multi-sleeve design.
- There is no default family. A pipeline must explicitly choose one at
  registration, just as it must explicitly map its security scope. Validation
  fails closed on missing, duplicate or unregistered selections.
- Changing a pipeline's strategy family is a material design change and may
  require a new pipeline ID, fresh holdout or reset under
  [Pipeline registry policy](pipelines.md).

Current registrations:

| Pipeline | Strategy families |
|---|---|
| `two_tranche_adjustable_stop` | #1 `two_tranche_adjustable_stop` |
| `spy_mean_reversion` | #2 `mean_reversion` |
| `vwma_volume_breakdown` | #3 `vwma_volume_breakdown` |

`high_frequency` and `market_making` remain recorded under `excluded` in the
catalogue with revisit conditions rather than silently pretending they are
supported.

## Commands

```bash
# Validate the strategy universe catalogue
python -m governance.strategy_universe validate

# List registered families with their strategy numbers and fit
python -m governance.strategy_universe list

# Inspect one family by stable id or convenience number
python -m governance.strategy_universe show two_tranche_adjustable_stop
python -m governance.strategy_universe show 1
python -m governance.strategy_universe show '#1'

# Validate pipelines (also verifies every strategy_families entry)
python -m governance.pipeline_registry validate
python -m governance.pipeline_registry list
```

## Adding or changing a family

1. Propose the family in `research/ideas/` with an economic hypothesis,
   typical horizon, data requirements, execution requirements and fit for the
   current stack.
2. Obtain owner approval and update `governance/strategies/strategy_universe.json`
   (new `families` entry or explicit migration of an existing one).
3. Keep IDs lowercase snake_case, `number` a unique positive integer (use the
   next available number) and both stable; record aliases rather than renaming an
   existing ID casually.
4. Update this document, `governance/pipelines.md` and tests
   (`tests/test_strategy_universe.py`, `tests/test_pipeline_registry.py`).
5. Run:

```bash
python -m pytest -q
python -m governance.strategy_universe validate
python -m governance.pipeline_registry validate
```

To remove a family, first retire or re-map every pipeline referencing it; do not
leave dangling `strategy_families` IDs.

## Related

- [Governance overview](README.md)
- [Pipeline registry policy](pipelines.md)
- [Quantitative Researcher Checklist](quant-researcher-checklist.md)
- [Central pipeline registry](pipelines/registry.json)
- [Strategy universe catalogue](strategies/strategy_universe.json)
- [Shared investment universes](../docs/universes.md)
- [Strategies](../docs/strategies.md)
- [Decision 0010: strategy universe](../docs/decisions/0010-strategy-universe.md)
- [Decision 0013: quantitative researcher checklist](../docs/decisions/0013-quant-researcher-checklist.md)
- [Decision 0016: cleanup and TECL/TQQQ registration](../docs/decisions/0016-cleanup-and-register-tecl-tqqq-two-tranche.md)
- [AGENTS.md](../AGENTS.md)
