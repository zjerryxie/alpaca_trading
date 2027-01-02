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

## Environment and commands

- Python environment: `.venv/` at the repo root (currently Python 3.14;
  `pyproject.toml` requires Python >=3.12). The project uses `pip` with
  `requirements.txt`; `uv` is not required and there are no poetry/uv lockfiles.
  `pyproject.toml` holds package metadata and pytest config
  (`testpaths = ["tests"]`, `pythonpath = ["."]`). `.vscode/settings.json`
  points at `.venv/bin/python`.
- Run environment commands on the host that holds this checkout (the remote
  MacBook when using VS Code Remote-SSH), not on the local SSH client. A local
  `uv` install does not manage the remote repo unless it is installed and run on
  that remote host.
- Setup: `python -m venv .venv`, `source .venv/bin/activate`,
  `pip install -r requirements.txt`. Copy `.env.example` to `.env` and fill local
  credentials; never commit `.env`.
- Run commands from the repo root with the venv active (or `.venv/bin/python`):
  - Tests: `python -m pytest -q` (single file: `python -m pytest tests/test_config.py -q`)
  - Governance checks: `python -m governance.data_policy validate`,
    `python -m governance.strategy_universe validate`,
    `python -m governance.pipeline_registry validate`
  - Blocks: `python -m backtest.cli ...`, `python -m paper_trading.cli ...`,
    `python -m integrations.cli check|publish`

## Coding style conventions

- Python 3.12+; start modules with a docstring and
  `from __future__ import annotations`.
- Use type hints, `pathlib.Path` for paths, `snake_case` functions/modules,
  `PascalCase` classes, `UPPER_SNAKE_CASE` constants and 4-space indentation.
- Imports: standard library, blank line, third-party, blank line, local
  packages. Keep broker, strategy, data, backtest and governance code separate.
- Keep validation and loading logic small and testable: validators return an
  error list; loaders raise a module-specific `ValueError` subclass. CLI modules
  expose `main(...) -> int` and end with `raise SystemExit(main())`.
- Tests live in `tests/test_*.py` as pytest functions and use `tmp_path` and
  fakes; no network, broker or MySQL calls in tests. Doc/policy contract tests
  assert headings, links and required markers.
- No formatter or linter (black/ruff/mypy) is configured; match surrounding
  style. Keep docstrings/comments concise and update the matching `docs/` or
  `governance/` document when behavior or policy changes.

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
- `integrations/` — **reporting mirror, not a trading block**. Reads local
  reports, order journals, registry and universe data, writes only `alpaca_*`
  tables in `zxie24$redwood`, and publishes a read-only web2py view on
  `https://www.redwood-capital.net/alpaca/index`. It must never place, change or
  cancel orders or contact a broker. Access, schema and deployment rules are in
  `docs/integrations.md` and the `mysql-web-integration` skill.
- `governance/` — top-level repo-wide policy and stage-gate workflow for all
  three blocks and live promotion (`research → backtest → paper → live → live_production`).
- `tests/`, `docs/` — verification and knowledge base.

## Governance and stage gates

`governance/` is the top-level policy and promotion workflow authority for the
whole repository. Stage order is strict: **research → backtest → paper → live → live_production**.
Do not advance a strategy while an earlier gate is failed, missing or
unreviewed. Every stage ends with a measured gate and an explicit decision
record; Gate 5 is continuing live-production monitoring with a kill switch and
the demotion path scale down → Gate 4 incubation → Gate 3 paper. Gate 2
requires multiple-testing/trial-count disclosure, and leveraged/inverse/high-
volatility designs require pre-registered 2020 COVID crash and 2022 bear stress
windows, gap/stop slippage, ex-distribution handling and volatility-decay/
financing assumptions/results. Financial market data is non-stationary, serially
dependent and adaptive, unlike i.i.d. image or social-media text data; random
splits leak the future and reused test sets become validation sets. Our gates
are therefore stricter and differently shaped than generic industry backtest
gates: chronological splits with purge/embargo, trial accounting and
multiple-testing adjustment, single-use OOS, forward paper/live execution tests
and continuing production monitoring. Criteria and required artifacts live in
`governance/validation-gates.md`; these gates never weaken the hard rules above.
Every strategy pipeline is also registered in the central repository at
`governance/pipelines/registry.json` (policy: `governance/pipelines.md`) with
its current stage, lifecycle status (`active`, `on_hold`, `blocked`,
`completed`, `retired`), per-stage performance, open issues and gate decisions.
Pipelines must select and map to one or more registered strategy families from
the focused numbered strategy universe at
`governance/strategies/strategy_universe.json` (currently `#1`
`two_tranche_adjustable_stop`, `#2` `mean_reversion` and `#3`
`vwma_volume_breakdown`; policy: `governance/strategy-universe.md`);
unlisted strategy families are rejected.
All data work follows the repository data policy
(`governance/data-policy.md`, `governance/data/policy.json`, validated with
`python -m governance.data_policy validate`): collection from an approved source
→ cleaning → normalization → chronological split into calibration / validation /
out-of-sample partitions → data-usage assignment → backup → approved storage
(local Parquet cache or MySQL `alpaca_*` reporting mirror, ...). Formal work must
record manifests and never leak OOS information into fitting or selection.
Calibration is for fitting/IS diagnostics; validation is one pre-registered
selection pass per design and never Gate 2 evidence; out-of-sample is single-use
after full design freeze and supports Gate 2 only; forward paper data supports
Gate 3 and live production data supports Gate 4 incubation and Gate 5 ongoing
production monitoring. See `python -m governance.data_policy assignments`.
**Quantitative researcher / strategist** work additionally follows
`governance/quant-researcher-checklist.md` (factor identification/data hygiene,
single-factor IC/ICIR/decay, factor selection and matrix construction, net
portfolio simulation/costs/OOS, and attribution/MCTR/implementation shortfall).
That checklist applies only to quantitative researcher work — not
macro/discretionary or other researchers — and its starting references do not
replace the validation gates. Macro/event-driven research still follows the
strategy universe, data policy, assignments and stage gates.
Each pipeline also registers an allocation tolerance band and a risk budget
(capital, daily tail risk (VaR or expected shortfall), drawdown, exposure limits);
out-of-band weights or reached limits are recorded alerts for manual review, not
automatic rebalance instructions. No scheduled rebalance-review process is
implemented yet. If omitted, a pipeline inherits the registry defaults: 70%
stock/equity, 10% bond/fixed income, 20% cash, a ±5pp allocation band and the
`ETF_universe` investment universe; explicit values override them. Registration
is bookkeeping, not promotion; validate it with
`python -m governance.pipeline_registry validate`.

## Knowledge base

Start with `docs/index.md` for architecture, config, data, strategy, backtest,
execution, runbook, troubleshooting, MySQL/web integration and decision records.
Treat code and tests as the final source of truth; update the matching doc when
behavior changes.

## MySQL and web integration

`integrations/` mirrors local reports, order journals, pipeline registry and
universe details into MySQL (`zxie24$redwood`, `alpaca_*` tables) and serves a
read-only page on the Redwood web2py app. SSH/SFTP access and server-side
`private/` credential files are resolved at runtime; never commit or print
credentials. Existing `console_*` tables and the legacy `zxie24$Trading`
database are out of scope. The web app is read-only reporting, not an order
entry or broker surface. Use `docs/integrations.md` and the
`mysql-web-integration` skill for access, queries, deployment and schema
changes.

## Evidence standard

A backtest is exploratory until it has:
1. a registered allocation policy/tolerance and approved pipeline risk budget,
2. a reproducible security-selection/model design and IS-only calibration freeze,
3. a data-policy source manifest, chronological calibration/validation/OOS
   split manifest and data-usage assignment record with backup and storage,
4. an untouched single-use out-of-sample window used only for Gate 2 evidence,
5. realistic costs/slippage, an allocation-matched benchmark and recorded risk assessment,
6. a paper record using new forward data with risk-limit monitoring and breach/alert review.

Do not tune SMA windows on the same data used to report the result.

## SMA workflow (strategy_1)

Run the stages in order; do not skip the freeze boundary:

1. **Research staging / IS only** — `python -m backtest.cli --mode strategy1-research --symbol XLK --use-cache`.
   Exploratory diagnostic only; it never writes config and is not Gate 2 evidence. Register allocation policy/tolerance and get pipeline risk limits approved. Document selection/model, data/cost assumptions, initial parameters, calibration protocol and untouched OOS window before Gate 1.
2. **Calibration (IS only)** — run/log the formal parameter trials on training/IS data only; compare the pre-registered objective/constraints and freeze the full design in a decision record. Copy chosen params into `core/strategy_1_config.py` (or explicit args) deliberately.
3. **Validate (OOS, frozen)** — `python -m backtest.cli --mode strategy1-validate --symbol XLK --folds 5 --use-cache`.
   Also run `--mode strategy1-evidence` for single-split + slippage sweep. Gate 2 checks OOS performance, benchmark/slippage robustness and recorded tail-risk/drawdown/exposure-limit assessments/breaches. No tuning loop on OOS.
4. **Paper (execution, frozen)** — `python -m paper_trading.cli --strategy strategy_1 --symbol XLK --dollars 1000`.
   Paper only, limit orders only, capped, idempotent, journaled. Reconcile after submission and read the report. Record risk-limit breaches and alert delivery/manual review. Gate 3 requires duration/sample, metrics, >90% parity, reconciled journal and zero unresolved safety/risk breaches before any live request.

If parameters change after seeing OOS, the OOS is contaminated: discard it and use a new holdout. Use the `sma-workflow` skill for the detailed checklist.
