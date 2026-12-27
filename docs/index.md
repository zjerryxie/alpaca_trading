# Alpaca Trading Knowledge Base

Status: canonical entry point  
Last reviewed: 2026-12-26

## What this is

This directory is the searchable knowledge base for the **personal-account**
`alpaca_trading` prototype. It explains what the project knows, why it is shaped
this way, and where to verify details in code.

`AGENTS.md` remains the **behavioral rulebook**. This knowledge base explains
architecture and operation; it does not override safety rules. If a document and
the code/tests disagree, inspect the code and tests first, then update the doc.

## Scope

- Personal Alpaca account only.
- Paper-first; live trading is locked by default.
- US stocks/ETFs first.
- No client data, no client identities, no IBKR Gateway code, no client reports.
- Results here are exploratory, not a fund track record.

## Start here

0. [Governance policy](../governance/README.md), [validation gates](../governance/validation-gates.md) and [pipeline registry policy](../governance/pipelines.md) — repo-wide stage order, go/no-go criteria, per-pipeline allocation tolerance bands and risk budgets, and alert/manual-review rules.
1. [Architecture](architecture.md) — module boundaries and data flow.
2. [Execution safety](execution-safety.md) — mandatory trading invariants.
3. [Config](config.md) — environment variables, defaults and gates.
4. [Data](data.md) — market-data feeds and Parquet caches.
5. [Strategies](strategies.md) — signal and target-weight contracts.
6. [Backtest and evidence](backtest-evidence.md) — honest evaluation rules.
7. [Runbook](runbook.md) — safe commands and operating sequence.
8. [Testing](testing.md) — how invariants are verified.
9. [Troubleshooting](troubleshooting.md) — common failures.
10. [Glossary](glossary.md) — project vocabulary.

## Topic index

### Blocks
- [Paper trading block](../paper_trading/) — forward-looking executable process
- [Backtest block](../backtest/) — historical executable process
- [Research block](../research/) — staging only, not running
- [Research README](../research/README.md)
- [Research idea: streaming + VectorBT](../research/ideas/streaming-and-vectorbt.md)
- [Research idea: adaptive v2](../research/ideas/adaptive-v2.md)
- [Shared ETF universe](../core/universes/ETF_universe.json)

### Governance
- [Governance overview](../governance/README.md) — top-level policy and stage-gate workflow
- [Validation gates and metrics](../governance/validation-gates.md) — research → backtest → paper → live criteria
- [Pipeline registry policy](../governance/pipelines.md) — central pipeline repository, registration defaults (70/10/20 allocation, ±5pp band, `ETF_universe`), owner-approved risk budgets, alert/manual-review rules, lifecycle/stage statuses, issues and performance fields
- [Allocation policy catalog](../governance/allocations/policies.json) — strategic target weights, declared tactical ranges and illustrative allocations; the default is `balanced_70_10_20` (70/10/20)
- [Central pipeline registry](../governance/pipelines/registry.json) — registered pipelines with current stage, lifecycle status, allocation/risk approval, performance, decisions and breach events

### Core system
- [Architecture](architecture.md)
- [Config](config.md)
- [Data](data.md)
- [Shared universes](universes.md)
- [Strategies](strategies.md)
- [Backtest and evidence](backtest-evidence.md)
- [Execution safety](execution-safety.md)
- [Order journal and reconciliation](order-journal.md)

### Operations
- [Runbook](runbook.md)
- [Troubleshooting](troubleshooting.md)
- [Testing](testing.md)

### Profiles
- [Strategy 1: TECL SMA crossover](profiles/strategy-1.md) — promoted paper/backtest workflow
- [Adaptive trading (regime + mean-reversion/trend)](profiles/adaptive-trading.md) — research staging prototype
- [Adaptive trading run record (2026-12-22)](profiles/adaptive-trading-run-2026-12-22.md)
- [Hybrid SMA+RSI prototype](../research/strategies/hybrid_sma_rsi/) — research staging
- [MTF RSI Pullback profile](profiles/mtf-rsi-pullback.md) — research staging

### Decision records
- [0001 Paper-first by default](decisions/0001-paper-first.md)
- [0002 Limit orders only](decisions/0002-limit-orders-only.md)
- [0003 Portable strategy contract](decisions/0003-portable-strategy-contract.md)
- [0004 Isolated MTF profile](decisions/0004-isolated-mtf-profile.md)
- [0005 Extended window and walk-forward OOS](decisions/0005-walk-forward-oos.md)
- [0006 Three-stage SMA workflow](decisions/0006-three-stage-sma-workflow.md)
- [0007 Adaptive v1 freeze, warmup fix and v2 enhancement gate](decisions/0007-adaptive-v1-freeze-and-v2-enhancements.md)
- [0008 Pipeline allocation tolerance bands and risk budgets](decisions/0008-allocation-tolerance-and-risk-budgets.md)
- [0009 Pipeline and scope defaults](decisions/0009-pipeline-scope-defaults.md)

### Reference
- [Glossary](glossary.md)
- Architecture PDF: `docs/Alpaca_End_to_End_Trading_Workflow_v2.pdf`
- Adaptive trading review PDF: `docs/latex/adaptive_trading_review.pdf`
- [README](../README.md)
- [AGENTS.md](../AGENTS.md)

## Safety invariants

These are repeated everywhere on purpose. Do not weaken them to get a fill.

1. `ALPACA_PAPER=true` is the default.
2. Live requires both `ALPACA_PAPER=false` and
   `ALPACA_ALLOW_LIVE=I_UNDERSTAND_LIVE_TRADING`.
3. There is no market-order path; orders are limit orders or marketable limits.
4. Per-order and per-position dollar caps raise before submission.
5. Every order is journalled under a `client_order_id` and can be reconciled.
6. Credentials and account identifiers never enter the repo or these docs.
7. Strategies do not talk to brokers; broker adapters execute.

## Source-of-truth order

When sources conflict:

1. `AGENTS.md` — behavioral rules.
2. Code and tests — actual behavior.
3. These docs — explanation.
4. README — quick start.
5. PDF — historical architecture reference.

## For AI agents

At session start, read `AGENTS.md` and this file. Then follow the relevant topic
link. When answering, cite the doc path or source file. If you change execution,
config or strategy contracts, update the matching doc in the same change.

This `index.md` is not automatically magical. It becomes useful when the AI
tooling is told to read it, or when it is included in a retrieval index.
`AGENTS.md` and `.clinerules` now point here.

## Maintenance

- One concept per Markdown file.
- Use stable headings and explicit `Source files:`.
- Keep secrets out; `.env`, `logs/`, cache files and data files stay ignored.
- Treat stale docs as bugs.
- A backtest stays exploratory until it has frozen parameters, an OOS window,
  realistic costs, a benchmark and a paper record.
- Stage promotion follows `governance/validation-gates.md`; never skip a gate
  or loosen thresholds after seeing results.
