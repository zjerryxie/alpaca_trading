# Alpaca Trading Knowledge Base

Status: canonical entry point  
Last reviewed: 2027-01-02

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

0. [Governance policy](../governance/README.md), [validation gates](../governance/validation-gates.md), [pipeline registry policy](../governance/pipelines.md), [strategy universe](../governance/strategy-universe.md) and [data policy](../governance/data-policy.md) — repo-wide stage order, go/no-go criteria, registered strategy families, per-pipeline allocation tolerance bands and risk budgets, data lifecycle (source → clean → normalize → split → data-usage assignment → backup → storage) and alert/manual-review rules.
1. [Architecture](architecture.md) — module boundaries and data flow.
2. [Execution safety](execution-safety.md) — mandatory trading invariants.
3. [Config](config.md) — environment variables, defaults and gates.
4. [Data](data.md) — data lifecycle policy, market-data feeds and Parquet caches.
5. [Strategies](strategies.md) — signal and target-weight contracts.
6. [Backtest and evidence](backtest-evidence.md) — honest evaluation rules.
7. [Runbook](runbook.md) — safe commands and operating sequence.
8. [Testing](testing.md) — how invariants are verified.
9. [Troubleshooting](troubleshooting.md) — common failures.
10. [Glossary](glossary.md) — project vocabulary.
11. [MySQL and web publishing integration](integrations.md) — read-only report/order/pipeline mirror, access helpers, deployment and web endpoints (`mysql-web-integration` skill).

## Topic index

### Blocks
- [Paper trading block](../paper_trading/) — forward-looking executable process
- [Backtest block](../backtest/) — historical executable process
- [Research block](../research/) — staging only, not running
- [Research README](../research/README.md)
- [Research idea: streaming + VectorBT](../research/ideas/streaming-and-vectorbt.md)
- [Research idea: adaptive v2](../research/ideas/adaptive-v2.md)
- [Research idea: two-tier trailing stop (stop-loss blueprint)](../research/ideas/two-tier-trailing-stop.md)
- [Research idea: volatility-scaled trailing stop-limit (risk management tool)](../research/ideas/volatility-trailing-stop-limit.md)
- [Research idea: volatility premium, tranching and delta-hedged trailing stops](../research/ideas/tranched-trailing-stop-call-option.md) — proposal plus exploratory Delta-stop MOC prototype (`research/strategies/delta_stop_moc.py`) and calibration diagnostic comparison (`research/strategies/compare_delta_stops.py`) linking `k × sigma` to option-premium intuition, partial exposure scaling and utility calibration (not paper/live)
- [Research prototype: two-tranche adjustable stop (TECL / TQQQ)](../research/strategies/two_tranche_adjustable_stop.py) — exploratory TECL/TQQQ fixed-entry and SMA multi-trade backtest plus parameter sweep ([profile](profiles/two-tranche-adjustable-stop-2026-12-31.md); not paper/live, not Gate-2 evidence)
- [Research prototype: Session VWAP + VWMA/EXPMA/KDJ breakdown monitor (TECL / TQQQ)](../research/strategies/vwma_volume_breakdown.py) — read-only intraday exit-alert tiers with [#3 family note](../research/ideas/vwma-volume-breakdown.md), [CLI](../research/vwma_monitor.py) and [exploratory profile](profiles/vwma-volume-breakdown-2027-01-01.md) (not paper/live, not Gate-2 evidence)
- [Research idea: end-to-end quantitative trading workflow (MySQL persistence)](../research/ideas/quant-workflow.md)
- [Research idea: QuantConnect LEAN feasibility review](../research/ideas/lean-review.md)
- [Research idea: TradingAgents feasibility review](../research/ideas/tradingagents-review.md)
- [Shared ETF universe](../core/universes/ETF_universe.json) (default, 32 US ETFs)
- [Shared stock universe](../core/universes/Stock_universe.json) (single-stock research scope: MU)

### Governance
- [Governance overview](../governance/README.md) — top-level policy and stage-gate workflow
- [Validation gates and metrics](../governance/validation-gates.md) — research → backtest → paper → live → live_production criteria (Gates 1–5)
- [Pipeline registry policy](../governance/pipelines.md) — central pipeline repository, required `strategy_families` mapping, registration defaults (70/10/20 allocation, ±5pp band, `ETF_universe`), owner-approved risk budgets, alert/manual-review rules, lifecycle/stage statuses, issues and performance fields
- [Strategy universe policy](../governance/strategy-universe.md) — focused numbered taxonomy currently registering `#1` `two_tranche_adjustable_stop`, `#2` `mean_reversion` and `#3` `vwma_volume_breakdown`; high-frequency/market making excluded; pipeline registration must select from this universe
- [Strategy universe catalog](../governance/strategies/strategy_universe.json) — canonical machine-readable strategy family definitions, fit levels and requirements
- [Data policy](../governance/data-policy.md) — repository-wide lifecycle: data collection (source) → cleaning → normalization → split (calibration / validation / out-of-sample) → data-usage assignment → backup → storage (MySQL, local Parquet cache, ...); approved sources, split/backup rules, stage/gate assignments and MySQL write scope
- [Data policy catalog](../governance/data/policy.json) — canonical machine-readable data lifecycle, split partitions, data-usage assignments (partition → stage/reuse/gate), source approvals, storage targets and security rules
- [Quantitative Researcher Checklist](../governance/quant-researcher-checklist.md) — quantitative-only researcher/strategist focus: factor/data hygiene, IC/ICIR/decay, factor selection/matrix, net simulation/OOS, attribution/MCTR/implementation shortfall; not macro/discretionary researchers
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
- [MySQL and web publishing integration](integrations.md) — read-only report/order/pipeline mirror on the Redwood web2py app; access helpers, CLI, web routes and deployment rules

### Profiles
- [Strategy 1: TECL SMA crossover](profiles/strategy-1.md) — promoted paper/backtest workflow
- [Adaptive trading (regime + mean-reversion/trend)](profiles/adaptive-trading.md) — research staging prototype
- [Adaptive trading run record (2026-12-22)](profiles/adaptive-trading-run-2026-12-22.md)
- [Hybrid SMA+RSI prototype](../research/strategies/hybrid_sma_rsi/) — research staging
- [MTF RSI Pullback profile](profiles/mtf-rsi-pullback.md) — research staging
- [Buy-with-stop-loss profile](profiles/buy-with-stop-loss.md) — research staging + exploratory backtest (not Gate-2 evidence)
- [Buy-with-stop-loss MU calibration experiment (2026-12-30)](profiles/buy-with-stop-loss-mu-calibration-2026-12-30.md) — learning run: 3-month rolling calibration → optimizer → validation → OOS → developer/PM decision split (exploratory, not Gate-2 evidence)
- [ETF EWMA-ATR + calibrated 1-month VaR stop-loss experiment (2026-12-30)](profiles/etf-ewma-atr-var-stop-loss-2026-12-30.md) — exploratory quarterly ETF sleeves: per-ETF calibration over VaR confidence and k, 1-month VaR + EWMA ATR OR rule, OOS 13 beat / 9 tie / 10 lose vs B&H (not Gate-2 evidence)
- [ETF MOC EWMA-volatility + calibrated 1-month VaR stop strategy (2026-12-30)](profiles/etf-moc-ewma-var-stop-loss-2026-12-30.md) — exploratory close-based MOC proxy: per-ETF calibration over VaR confidence and k, 1-month VaR + 126-session EWMA close-to-close volatility, OOS 17 beat / 3 tie / 11 lose across 31 qualifying ETFs, purged walk-forward validation with 3-month embargo, slippage sweep, execution-path review, and applied single-stock MU results (wider k grid, peer pooling, earnings/re-entry rules; rejected LOWO split retained as diagnostic; not Gate-2 evidence)
- [Chronological validation protocol (2026-12-30)](profiles/validation-protocol-2026-12-30.md) — fixed calibration/validation/OOS split with 3-month embargo, logged 3-trial validation loop, continuous `4 < k < 12` / `0 <= w <= 1` last-resort fallback, reject-for-security gate that blocks OOS, and corrected MU linear-blend check (OOS locked to 2027; exploratory)
- [Session VWAP + VWMA/EXPMA/KDJ breakdown (TECL / TQQQ) exploratory monitor (2027-01-01)](profiles/vwma-volume-breakdown-2027-01-01.md) — read-only 15-minute exit-alert tiers, exploratory IEX diagnostics and limitations (not Gate-2 evidence)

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
- [0010 Focused strategy universe](decisions/0010-strategy-universe.md)
- [0011 Repository-wide data policy](decisions/0011-data-policy.md)
- [0012 Data-usage assignments](decisions/0012-data-usage-assignments.md)
- [0013 Quantitative researcher checklist](decisions/0013-quant-researcher-checklist.md)
- [0014 Gate 5 production monitoring, leverage stress and trial accounting](decisions/0014-gate-5-production-monitoring-leverage-and-trial-accounting.md)
- [0015 Financial validation vs non-financial data and industry backtest gates](decisions/0015-financial-validation-vs-nonfinancial-and-industry-backtests.md)
- [0016 Cleanup and register the TECL/TQQQ two-tranche pipeline](decisions/0016-cleanup-and-register-tecl-tqqq-two-tranche.md)
- [0017 Expected-shortfall risk limit and fixed drawdown cap](decisions/0017-expected-shortfall-risk-limit-and-fixed-drawdown.md)
- [0018 Register mean-reversion family and SPY research pipeline](decisions/0018-register-mean-reversion-family-and-spy-pipeline.md)
- [0019 Register VWMA volume-breakdown family and TECL/TQQQ monitor pipeline](decisions/0019-register-vwma-volume-breakdown-family-and-pipeline.md)
- [0020 Update VWMA monitor with Session VWAP and EXPMA early warning](decisions/0020-update-vwma-monitor-with-session-vwap-and-expma.md)
- [0021 Add KDJ(9,3,3) filter to VWMA breakdown monitor](decisions/0021-add-kdj-filter-to-vwma-monitor.md)

### Reference
- [Glossary](glossary.md)
- Architecture PDF: `docs/Alpaca_End_to_End_Trading_Workflow_v2.pdf`
- Adaptive trading review PDF: `docs/latex/adaptive_trading_review.pdf`
- ETF universe listing PDF: `docs/latex/etf_universe.pdf`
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
