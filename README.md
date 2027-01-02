# Alpaca Trading (personal account)

A **personal-account** Alpaca implementation, separate from the client-facing
`myInvestment` / IBKR platform. It is intentionally smaller: one Alpaca account,
US stocks/ETFs, paper first.

> **Status: prototype.** It is not the client platform and must not be used for
> client money. Live trading is locked by default. Read `AGENTS.md` before adding
> execution code.

## Three blocks

| Block | Directory | Nature | Output |
|---|---|---|---|
| 1. Paper trading | `paper_trading/` | Forward-looking executable process | Orders + reports in `reports/paper_trading/` |
| 2. Backtest | `backtest/` | Historical data-driven executable process | Backtest/evidence reports in `reports/backtest/` |
| 3. Research | `research/` | Staging only — **not running** | Ideas, prototypes, scope notes |
| Shared core | `core/` | Config, data, contracts, **shared universes**, promoted strategies, report writer | Used by all three blocks |

`core/universes/ETF_universe.json` is the shared investment universe that
defines symbol scope for paper trading, backtests and research. Research ideas
include `research/ideas/streaming-and-vectorbt.md` and
`research/ideas/adaptive-v2.md`. Research prototypes live under
`research/strategies/` and are not production runners.

## Governance and stage gates

Top-level **`governance/`** defines the repository-wide policy and promotion
workflow for all blocks and stages:

```text
1. Research (staging, IS only)
2. Backtest (OOS / walk-forward, frozen parameters)
3. Paper trading (forward execution, limit orders, caps, journal, parity)
4. Live small-capital incubation (explicit approval only)
```

Every stage ends with a measurement and an explicit go/no-go gate before the
next stage starts. Each strategy pipeline is registered in the central
repository at [`governance/pipelines/registry.json`](governance/pipelines/registry.json)
with its stage, lifecycle status (`active`, `on_hold`, `blocked`, `completed`,
`retired`), selected strategy families (`#1` `two_tranche_adjustable_stop`,
`#2` `mean_reversion` and `#3` `vwma_volume_breakdown`) from the focused
[`governance/strategies/strategy_universe.json`](governance/strategies/strategy_universe.json)
catalogue, allocation policy/tolerance, risk budget, security/model design,
calibration/OOS substages, performance and breach/alert decision trail. Omitted
registration fields inherit the defaults: 70% stock / 10% bond / 20% cash, a
±5pp allocation band and the `ETF_universe` investment universe. Weights
outside the registered band or risk limits that are reached create recorded
alerts for manual review; they do not trigger an automatic rebalance, and a
scheduled rebalance review is not implemented yet. See
[`governance/README.md`](governance/README.md),
[`governance/validation-gates.md`](governance/validation-gates.md) and
[`governance/pipelines.md`](governance/pipelines.md),
[`governance/strategy-universe.md`](governance/strategy-universe.md) and
[`governance/data-policy.md`](governance/data-policy.md) /
[`governance/data/policy.json`](governance/data/policy.json) and the
[Quantitative Researcher Checklist](governance/quant-researcher-checklist.md)
for the metrics (Sharpe, max drawdown, profit factor, execution parity, uptime),
quantitative-researcher focus, report artifacts, strategy family taxonomy, data
lifecycle (collection → cleaning →
normalization → split into calibration/validation/out-of-sample → data-usage
assignment → backup → storage), pipeline status and decision rules. The data
assignment chain is calibration fitting → one validation selection pass →
single-use out-of-sample (Gate 2 only) → forward paper data (Gate 3) → live
production data (Gate 4 incubation and Gate 5 production monitoring).

## What is here

| Area | File |
|---|---|
| Config, dollar caps, gate phrase | `core/config.py` |
| Historical IEX bars + Parquet cache | `core/data.py` |
| Signal + portfolio strategy contracts | `core/contracts.py` |
| SMA crossover strategy | `core/strategies/ma_crossover.py` |
| Equal-weight / momentum portfolios + rebalancer | `core/strategies/portfolio.py` |
| strategy_1 frozen config | `core/strategy_1_config.py` |
| Shared universe loader + `ETF_universe.json` | `core/universes/` |
| Repo-wide governance policy, validation gates, strategy universe, data policy and pipeline registry | `governance/` |
| Report writer (Markdown + JSON) | `core/reporting.py` |
| Paper execution process CLI | `paper_trading/cli.py` |
| Paper runner + reports | `paper_trading/runner.py` |
| Alpaca paper wrapper (limit-only, idempotent) | `paper_trading/execution/broker.py` |
| Append-only order journal | `paper_trading/execution/journal.py` |
| Alpaca-vs-IBKR fill comparison (CSV import) | `paper_trading/execution/fills.py` |
| Backtest process CLI | `backtest/cli.py` |
| Backtest/evidence/strategy_1 runners | `backtest/runner.py`, `backtest/strategy_1.py` |
| Next-bar-open backtest (+ benchmark, alpha/beta) | `backtest/engine.py` |
| Multi-symbol portfolio backtest | `backtest/portfolio_engine.py` |
| OOS split, slippage sweep, evidence | `backtest/evidence.py` |
| Research staging (ideas/prototypes) | `research/` |
| MySQL + read-only web reporting mirror | `integrations/` |
| AI knowledge base | `docs/index.md` |
| Architecture PDF | `docs/Alpaca_End_to_End_Trading_Workflow_v2.pdf` |
| Adaptive trading review PDF | `docs/latex/adaptive_trading_review.pdf` |

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# copy .env.example -> .env and fill PAPER keys; never commit .env

# Block 2 — historical backtests (reports under reports/backtest/)
python -m backtest.cli --mode sma --symbols AAPL MSFT SPY
python -m backtest.cli --mode evidence --symbols AAPL MSFT --oos-ratio 0.3 --benchmark SPY
python -m backtest.cli --mode portfolio --symbols AAPL MSFT NVDA --lookback 126 --top-n 2 --rebalance-every 5
python -m backtest.cli --mode portfolio --universe ETF_universe --lookback 126 --top-n 3
python -m backtest.cli --mode strategy1-validate --symbol XLK --folds 5
python -m backtest.cli --mode buy-with-stop-loss --symbol MU --universe Stock_universe --start 2026-07-29 --end 2026-11-09 --capital 100000

# Block 1 — forward paper execution (reports under reports/paper_trading/)
python -m paper_trading.cli --strategy strategy_1 --symbol XLK --dollars 1000
python -m paper_trading.cli --strategy sma --symbols AAPL MSFT SPY --dollars 1000
python -m paper_trading.cli --strategy sma --symbols AAPL --compare-ibkr ibkr_fills.csv

# Block 3 — staging only (no production runner). Read research/README.md.

# Reporting mirror — MySQL + read-only web page (see docs/integrations.md)
python -m integrations.cli check
python -m integrations.cli publish
```

Paper is the default. Set `ALPACA_PAPER=false` **and** `ALPACA_ALLOW_LIVE=I_UNDERSTAND_LIVE_TRADING`
only if you deliberately move to live. Never commit `.env`.

Omitting both `--universe` and `--symbols` uses the default `ETF_universe`
(32 ETFs) for paper/backtest scope; explicit symbols override it. Omitted pipeline
registration fields inherit the defaults 70% stock / 10% bond / 20% cash, ±5pp
allocation band and `ETF_universe`.

Backtest processes do not require Alpaca keys when using `--use-cache` or when
data is injected; keys are validated only when the data downloader or paper
broker is constructed. Paper processes validate config at startup.

## Boundaries

- Personal account only; no client data, no multi-client roles, no IBKR code.
- US ETFs/stocks first; no futures/forex/international.
- Live stays locked by default. The adapter enforces the paper gate itself, and
  the order path is limit-only: no market orders exist. Every order is journalled
  under a `client_order_id` and can be reconciled (status, fills, partial fills).
- The strategy/backtest layer is broker-agnostic; keep it that way so a validated
  idea can be ported to `myInvestment` with a different adapter.
- `research/` is staging only. Do not wire research ideas directly into
  `paper_trading/` or bypass the backtest evidence gate.
- Universe scope lives once in `core/universes/` and is shared by paper trading,
  backtest and research; do not create per-block copies. Strategy families live
  once in `governance/strategies/strategy_universe.json`; only registered families
  may be referenced by pipelines.
- Stage order is enforced by `governance/`: research → backtest → paper → live → live_production,
  each ending in a measured go/no-go gate. Gate 5 is continuing live-production
  monitoring with a kill switch and scale-down/demotion path. The gates are
  intentionally stricter than generic industry backtests because financial
  data is a non-stationary, serially dependent, adaptive path (not i.i.d.
  image/text data): chronological splits with purge/embargo replace random
  splits, validation is bounded, OOS is single-use, and trial
  accounting/multiple-testing, realistic costs/risk, forward paper and live
  monitoring are required. See `governance/validation-gates.md`.
- `integrations/` is a reporting mirror only: it writes `alpaca_*` rows to MySQL
  and serves a read-only web view; it never places orders or calls a broker and
  never touches `console_*` or legacy `zxie24$Trading` tables.
- Data follows `governance/data-policy.md`: collection (approved source) →
  cleaning → normalization → split (calibration/validation/out-of-sample) →
  data-usage assignment → backup → storage (local cache or MySQL reporting
  mirror). Formal research and backtests must record source, split and
  assignment manifests before fitting and must not touch out-of-sample data for
  selection. Validation is one pre-registered selection pass; out-of-sample is
  single-use Gate 2 evidence only. Forward paper data (Gate 3) and live
  production data (Gate 4 incubation and Gate 5 monitoring) follow the stage
  gates; OOS does not directly approve
  product deployment.

## Execution safety

- **Limit orders only.** `AlpacaBroker.submit_limit_order` is the only order path;
  there is no market-order method. `marketable_limit_price()` prices at the last
  trade ± `LIMIT_OFFSET_BPS` (BUY up, SELL down), rounded to 2 decimals.
- **Dollar caps, failing closed.** Per-order (`MAX_ORDER_DOLLAR_VALUE`) and
  per-position (`MAX_POSITION_DOLLAR_VALUE`) caps are checked against
  `limit_price * qty` before submission and raise rather than truncate.
- **Idempotency.** Each order carries a deterministic `client_order_id`. Reusing
  an explicit id replays the existing Alpaca order (`get_order_by_client_id`)
  instead of double-submitting.
- **Journal + reconciliation.** Every order is appended to `logs/orders.jsonl`
  (gitignored). `reconcile()` refreshes status/fills against Alpaca and flags
  partial fills (`0 < filled_qty < qty`). `cancel_order`, `replace_order` and
  `get_order_status` round out the order lifecycle.
- **Adapter gate.** The adapter refuses to construct or submit unless the account
  is paper or live has been explicitly unlocked — defence in depth beyond
  `config.validate()`.
- **Reports.** Paper and backtest CLIs write Markdown + JSON performance reports
  by default. Use `--no-report` to suppress or `--report-dir` to relocate them.
  `reports/` is gitignored.

## Portfolio and evidence

- `PortfolioStrategy.target_weights()` returns `{symbol: weight}` (long-only,
  summing to ≤ 1.0) — the portable contract shared with `myInvestment`.
  `EqualWeightStrategy` and `MomentumPortfolioStrategy` implement it.
- `PortfolioRebalancer` turns weights into whole-share deltas, splits orders to
  respect the per-order cap, and can park residual weight in BIL.
- `PortfolioBacktestEngine` rebalances on a schedule with next-bar-open fills and
  slippage; `backtest/engine.py` reports benchmark return, excess, beta and
  annualised alpha.
- `backtest/evidence.py` provides a positional OOS split, a benchmark comparison
  and a slippage sweep. A backtest stays exploratory until it has frozen
  parameters, an OOS window, realistic costs, a benchmark and a paper record.
- IBKR comparison is **CSV import only** (no Gateway code): export IBKR paper
  fills and pass `--compare-ibkr`; `paper_trading/execution/fills.py` diffs VWAPs and
  slippage.

## Configuration (environment)

Existing caps plus:

- `LIMIT_OFFSET_BPS` (default `5.0`) — marketable-limit offset.
- `CLIENT_ORDER_ID_PREFIX` (default `alpaca`).
- `ORDER_JOURNAL_PATH` (default `logs/orders.jsonl`).
- `BENCHMARK_SYMBOL` (default `SPY`).
- `CASH_BUFFER_WEIGHT` (default `0.05`).
- `OOS_SPLIT_RATIO` (default `0.3`).
- Integration credentials/SSH settings (`PA_*`, `WEB_*`, `MYSQL_*`) are
  documented in [docs/config.md](docs/config.md) and
  [docs/integrations.md](docs/integrations.md). Never commit or print secrets.

## Relationship to myInvestment

- `myInvestment` + IBKR: client accounts, multi-client controls, audit, UAT/prod,
  futures/options/global.
- `alpaca_trading`: personal Alpaca sandbox and simple US ETF execution.

Share the **strategy logic**, not the broker code. A result here is exploratory;
a decision-grade result belongs in `myInvestment` with the IBKR data/cost model.
