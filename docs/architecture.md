# Architecture

Status: canonical  
Last reviewed: 2026-12-28  
Source files: `governance/`, `governance/strategies/strategy_universe.json`, `governance/data/policy.json`, `core/`, `paper_trading/`, `backtest/`, `research/`, `integrations/`

## Summary

The repository is split into **three operational blocks** plus a shared `core/`
library, all governed by the top-level `governance/` policy:

| Block | Location | Mode | Responsibility | Must not do |
|---|---|---|---|---|
| 1. Paper trading | `paper_trading/` | Forward-looking, executable | Refresh bars, derive latest signals, submit paper limit orders, reconcile, report | Hold research prototypes or bypass broker safety |
| 2. Backtest | `backtest/` | Historical, executable | Run backtests/evidence/walk-forward, write performance reports | Submit orders |
| 3. Research | `research/` | Staging, **not running** | Ideas, prototypes, new data/scope proposals | Be scheduled or wired into operational runners |
| Shared core | `core/` | Library | Config, data, contracts, shared universe scope, promoted strategies, reporting | Submit orders directly |
| Reporting mirror | `integrations/` | Read/publish | Build snapshots, write `alpaca_*` rows to MySQL, deploy/serve a read-only web view | Place/modify orders, call a broker, or touch `console_*` / legacy `zxie24$Trading` |
| Governance | `governance/` | Policy / gates / registry | Repo-wide stage order, promotion gates, metrics, focused strategy universe, data policy, pipeline registry and decision criteria | Execute trades or weaken safety rules |

Strategies emit intents; broker adapters execute them. The same strategy
contract can later be ported to `myInvestment` with a different adapter.

## Layout

```text
governance/
  README.md              repo-wide policy and stage-gate workflow
  validation-gates.md    stage metrics, thresholds, parity and decision trail
  pipelines.md           central pipeline repository policy, allocation bands and risk budgets
  strategy-universe.md   focused numbered strategy family taxonomy and registration rule
  strategies/strategy_universe.json  canonical strategy family catalogue
  data-policy.md         data lifecycle (collect/clean/normalize/split/backup/store) and split contract
  data/policy.json       canonical machine-readable data policy
  allocations/policies.json  strategic allocation targets and declared tactical ranges
  pipelines/registry.json  registered pipelines, allocation/risk approval, stage performance, issues, decisions
  pipeline_registry.py   loader, validator and CLI for the registry
  strategy_universe.py   loader, validator and CLI for the strategy universe
  data_policy.py         loader, validator and CLI for the data policy

core/
  config.py              env/caps/paper-live gate
  data.py                Alpaca historical bars + Parquet cache
  contracts.py           BaseStrategy / PortfolioStrategy / TargetWeights
  strategies/            promoted SMA + portfolio strategies
  strategy_1_config.py   frozen strategy_1 configuration
  universes/             shared universe loader + JSON scope files (e.g. ETF_universe.json)
  reporting.py           Markdown + JSON report writer

paper_trading/
  cli.py                 python -m paper_trading.cli
  runner.py              forward execution + report payloads
  strategy_1.py          strategy_1 paper executor
  execution/
    broker.py            AlpacaBroker (limit-only, capped, journalled)
    journal.py           append-only order journal
    fills.py             Alpaca-vs-IBKR CSV fill comparison

backtest/
  cli.py                 python -m backtest.cli
  runner.py              SMA/evidence/portfolio/strategy_1 runners
  engine.py              next-bar-open single-symbol engine
  portfolio_engine.py    weight-target portfolio engine
  evidence.py            OOS split, benchmark, slippage sweep
  strategy_1.py          strategy_1 historical workflows

research/
  README.md              staging rules and promotion path
  ideas/                 feasibility studies (e.g. streaming/VectorBT, adaptive v2)
  strategies/            experimental prototypes (not production runners)

integrations/
  config.py              env + server-private credential resolution, MySQL URI parser
  remote.py              SSH/SFTP with timestamped backups
  snapshot.py            local reports/journal/registry -> JSON snapshot
  mysql_store.py         alpaca_* DDL, SSH-tunnel connection, upserts
  publish.py             web2py deploy, HTTP push, live verification
  cli.py                 python -m integrations.cli
  webapp/                deployed web2py model/controller/view (redwood app)
```

## Data flows

### Block 1 — Paper trading (forward)

```text
.env -> core/config.py -> paper_trading/cli.py
  <- core/universes/ (shared symbol scope; --universe, --symbols, or default ETF_universe)
  -> core/data.py (fresh closed bars)
  -> promoted strategy in core/
  -> paper_trading/runner.py
  -> AlpacaBroker -> Alpaca paper API
  -> OrderJournal + reconcile()
  -> reports/paper_trading/*.md + *.json
```

### Block 2 — Backtest (historical)

```text
.env (only if fetching) -> core/data.py -> data/*.parquet
backtest/cli.py
  -> backtest/runner.py or backtest/strategy_1.py
  -> backtest/engine.py / portfolio_engine.py / evidence.py
  -> reports/backtest/*.md + *.json
```

Backtests never submit orders. Paper processes never run historical research
prototypes. Reports are gitignored runtime artifacts.

### Block 3 — Research (staging, not running)

```text
core/universes/       shared symbol scope used by all three blocks
research/ideas/       proposals and feasibility studies
research/strategies/  experimental prototypes (exploratory only)
```

Research has no production entrypoint and is not scheduled. Promotion requires
freezing a design, running historical evidence in `backtest/`, and only then
adding a paper integration in `paper_trading/`.

All blocks use the same data lifecycle from
[Data policy](../governance/data-policy.md): approved source collection →
cleaning → normalization → chronological split (calibration / validation /
out-of-sample) → data-usage assignment (partition → allowed stage/reuse/gate) →
backup → approved storage (local cache or MySQL reporting mirror). Calibration
supports fitting/IS diagnostics, validation is one pre-registered selection pass
per design, out-of-sample is single-use after full design freeze and supports
Gate 2 only, forward paper data supports Gate 3, and live production data
supports Gate 4 incubation and Gate 5 ongoing production monitoring. The policy
is metadata and review control; no ingestion/migration
engine is implemented by it.

### Reporting mirror (not a trading block)

```text
reports/*, logs/**/*.jsonl, governance/pipelines/registry.json,
core/universes/ETF_universe.json -> integrations/snapshot.py
  -> MySQL zxie24$redwood (alpaca_report/order/pipeline/snapshot) via SSH tunnel
  -> redwood web2py /alpaca/index, /alpaca/data, /alpaca/health (read-only)
```

`integrations/` only mirrors artifacts. It never imports the broker or places
orders, and the web endpoints are read-only except for the Basic-Auth-only
snapshot push. See [MySQL and web publishing integration](integrations.md).

## Governance and promotion

Block numbers describe runtime responsibility, not promotion order. Strategy
promotion order is `research → backtest → paper → live → live_production` as
defined in `governance/validation-gates.md`; each stage ends with a measured
go/no-go gate, with Gate 5 continuing production monitoring, kill switch and
demotion requirements.
Governance policy does not execute trades and never relaxes the broker boundary.

### Allocation and risk policy layer

`governance/allocations/policies.json` defines strategic target weights and
optional tactical ranges. Each registered pipeline selects one policy, a
per-asset tolerance band in percentage points and an approval state, plus an
owner-approved risk budget (capital budget, daily tail risk (VaR or expected
shortfall), drawdown and exposure limits). Registry defaults apply when a pipeline omits
these fields: 70% stock/equity, 10% bond/fixed income, 20% cash, a ±5pp band and
the `ETF_universe` scope. Explicit pipeline values override them. Those records
are policy metadata, not strategy parameters; changing them requires approval and
a registration/reset record.

The registry schema can record out-of-band allocation events and risk-limit
events, each with the alert message, alert delivery outcome and manual-review
state. Automated risk monitoring and alert transport are **not implemented yet**:
the operator calculates/checks the limits, records the event and sends the alert
through the approved channel. No event triggers an automatic rebalance or
liquidation, and a scheduled recurring rebalance review is future scope.

## Shared universe scope

`core/universes/` is the single source of truth for symbol scope. Paper trading
and backtest accept `--universe <Name>` (or explicit `--symbols`), research
prototypes can use the same universe as their scan/validation scope, and
single-symbol workflows validate against it when `--universe` is supplied.
Universe files are not duplicated per block. See [Shared universes](universes.md).
Strategy family scope is governed separately by the numbered strategy universe in
`governance/strategies/strategy_universe.json` (see
[Strategy universe policy](../governance/strategy-universe.md)).

## Broker boundary

`paper_trading/execution/broker.py` is the only Alpaca trading adapter. It owns:

- paper/live adapter gate,
- limit-order construction,
- dollar caps,
- idempotency IDs,
- order journaling,
- cancel/replace/status/reconcile.

Strategies never construct `LimitOrderRequest`. `PortfolioRebalancer` builds
`OrderIntent` objects, not broker orders.

## Relationship to `myInvestment`

- `myInvestment` + IBKR: client accounts, multi-client controls, audit,
  UAT/prod, futures/options/global.
- `alpaca_trading`: personal Alpaca sandbox, one account, US ETF/stock research.

Share **strategy logic**, not broker code. A result here is exploratory; a
decision-grade result belongs in `myInvestment` with the IBKR data/cost model.

## Boundaries to preserve

- No client identities, account numbers, IBKR Gateway code or client reports.
- No secrets in the repo.
- No market orders for live.
- No parameter tuning on the same window used to report performance.
- Keep research separate from `paper_trading/` and `backtest/`.
- Keep universe scope shared in `core/universes/`, not copied per block.
- Follow `governance/validation-gates.md` when promoting a strategy between stages.
- Keep data, strategy, backtest and execution modules separate.
- `integrations/` and the web2py mirror stay reporting-only: no broker calls,
  no order placement, no writes outside `alpaca_*` mirror tables.

## Verification

- [Testing](testing.md) lists the invariant tests.
- [Runbook](runbook.md) gives the safe operating sequence.
- [Execution safety](execution-safety.md) details the mandatory guards.
