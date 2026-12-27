# AGENTS.md — Alpaca personal trading project

## Scope

This project is a **personal-account Alpaca implementation**. It is not the
client-facing `myInvestment` platform. Do not add client identities, account
numbers, IBKR Gateway code, multi-client state, or client reports here.

## Hard rules

- **Paper first.** `ALPACA_PAPER=true` is the default. Live requires both
  `ALPACA_PAPER=false` and `ALPACA_ALLOW_LIVE=I_UNDERSTAND_LIVE_TRADING`.
- **No secrets in the repo.** Credentials live only in `.env`; `.env` is ignored.
- **No market orders.** The paper execution paths use limit orders / marketable
  limits. Do not add a market-order path. Live still requires idempotency, an
  order journal and reconciliation before it can be considered.
- **Per-order and per-position dollar caps** are mandatory and must fail closed.
- **Do not mix broker code with strategy code.** Strategies emit target positions
  or signals; the broker adapter executes.
- **No client claims.** This repository is a personal research/paper project, not
  a fund, not a track record.

## Layout — three operational blocks plus shared core

- `core/` — shared config, data downloader/cache, contracts, shared
  universes (`core/universes/`), promoted strategy implementations, strategy_1
  config and report writer. Not a process block.
- `paper_trading/` — **Block 1: forward-looking paper trading process**. Refreshes
  bars, derives latest signals, submits capped limit orders through the broker
  adapter, reconciles the journal, and writes performance reports under
  `reports/paper_trading/`.
- `backtest/` — **Block 2: backward-looking historical process**. Runs
  historical backtests/evidence/walk-forward on cached or fetched data and
  writes performance reports under `reports/backtest/`.
- `research/` — **Block 3: staging, not running**. Ideas, new strategy
  prototypes and new data/scope notes. Nothing here is scheduled or wired into
  production runners. Includes `research/ideas/streaming-and-vectorbt.md`.
- **Shared universe scope** — `core/universes/` (e.g. `ETF_universe.json`) is
  the single source of truth for symbol scope across paper trading, backtest
  and research. Do not duplicate universe definitions in a block.
- `governance/` — top-level repo-wide policy and stage-gate workflow for all
  three blocks and live promotion (`research → backtest → paper → live`).
- `tests/`, `docs/` — verification and knowledge base.

## Governance and stage gates

`governance/` is the top-level policy and promotion workflow authority for the
whole repository. Stage order is strict: **research → backtest → paper → live**.
Do not advance a strategy while an earlier gate is failed, missing or
unreviewed. Every stage ends with a measured gate and an explicit decision
record. Criteria and required artifacts live in
`governance/validation-gates.md`; these gates never weaken the hard rules above.
Every strategy pipeline is also registered in the central repository at
`governance/pipelines/registry.json` (policy: `governance/pipelines.md`) with
its current stage, lifecycle status (`active`, `on_hold`, `blocked`,
`completed`, `retired`), per-stage performance, open issues and gate decisions.
Each pipeline also registers an allocation tolerance band and a risk budget
(capital, daily VaR, rolling 21-trading-day drawdown, exposure limits);
out-of-band weights or reached limits are recorded alerts for manual review, not
automatic rebalance instructions. No scheduled rebalance-review process is
implemented yet. If omitted, a pipeline inherits the registry defaults: 70%
stock/equity, 10% bond/fixed income, 20% cash, a ±5pp allocation band and the
`ETF_universe` investment universe; explicit values override them. Registration
is bookkeeping, not promotion; validate it with
`python -m governance.pipeline_registry validate`.

## Knowledge base

Start with `docs/index.md` for architecture, config, data, strategy, backtest,
execution, runbook, troubleshooting and decision records. Treat code and tests
as the final source of truth; update the matching doc when behavior changes.

## Evidence standard

A backtest is exploratory until it has:
1. a registered allocation policy/tolerance and approved pipeline risk budget,
2. a reproducible security-selection/model design and IS-only calibration freeze,
3. an untouched out-of-sample window,
4. realistic costs/slippage, an allocation-matched benchmark and recorded risk assessment,
5. a paper record with risk-limit monitoring and breach/alert review.

Do not tune SMA windows on the same data used to report the result.

## SMA workflow (strategy_1)

Run the stages in order; do not skip the freeze boundary:

1. **Research staging / IS only** — `python -m backtest.cli --mode strategy1-research --symbol XLK --use-cache`.
   Exploratory diagnostic only; it never writes config and is not Gate 2 evidence. Register allocation policy/tolerance and get pipeline risk limits approved. Document selection/model, data/cost assumptions, initial parameters, calibration protocol and untouched OOS window before Gate 1.
2. **Calibration (IS only)** — run/log the formal parameter trials on training/IS data only; compare the pre-registered objective/constraints and freeze the full design in a decision record. Copy chosen params into `core/strategy_1_config.py` (or explicit args) deliberately.
3. **Validate (OOS, frozen)** — `python -m backtest.cli --mode strategy1-validate --symbol XLK --folds 5 --use-cache`.
   Also run `--mode strategy1-evidence` for single-split + slippage sweep. Gate 2 checks OOS performance, benchmark/slippage robustness and recorded VaR, rolling drawdown, exposure-limit assessments/breaches. No tuning loop on OOS.
4. **Paper (execution, frozen)** — `python -m paper_trading.cli --strategy strategy_1 --symbol XLK --dollars 1000`.
   Paper only, limit orders only, capped, idempotent, journaled. Reconcile after submission and read the report. Record risk-limit breaches and alert delivery/manual review. Gate 3 requires duration/sample, metrics, >90% parity, reconciled journal and zero unresolved safety/risk breaches before any live request.

If parameters change after seeing OOS, the OOS is contaminated: discard it and use a new holdout. Use the `sma-workflow` skill for the detailed checklist.
