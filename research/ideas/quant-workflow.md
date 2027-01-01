# Idea: End-to-End Quantitative Trading Workflow (with MySQL persistence)

Status: **staging / not implemented** — design blueprint only
Created: 2026-12-28
Target area (if promoted): research → backtest → paper → live pipeline
Origin: user-supplied institutional factor-modeling blueprint, reviewed and adapted to this repository

> This document is the design reference for a full quantitative trading
> workflow. Nothing here is wired into any runner, backtest or paper path.
> Per `AGENTS.md`, promotion follows `research → backtest → paper → live` and
> every strategy is registered in `governance/pipelines/registry.json`.
> **No IBKR Gateway code may enter this repository** — where the source
> blueprint mentions IBKR/IB Gateway, the Alpaca equivalent is noted below.

---

## Review summary (what was kept, changed, and added)

**Kept (sound, aligned with repo practice):**
- Start from an economic hypothesis, never blind data mining.
- Point-in-time data, survivorship/look-ahead bias prevention.
- Cross-sectional winsorization + z-scoring, industry/sector neutralization.
- Rank IC / ICIR screening with IC decay across horizons.
- Collinearity control (PCA / orthogonalization) before risk budgeting.
- In-sample construction with realistic friction (spreads, commissions, impact).
- Strict OOS holdout + walk-forward validation with frozen parameters
  (matches repo decisions `0005-walk-forward-oos.md`, `0006-three-stage-sma-workflow.md`).
- Paper execution parity audit before any live request.
- Return attribution: market beta, style factors, idiosyncratic alpha,
  implementation shortfall.

**Changed for this repository:**
- **IB Gateway → Alpaca.** The blueprint's paper execution step references IB
  Gateway port 4002, `TRAIL LIMIT`, OCA groups. This repo is Alpaca-only
  (`alpaca-py`); the order path is `paper_trading/execution/broker.py` with
  paper gate, limit-only orders, dollar caps, journal and reconciliation.
  See `research/ideas/two-tier-trailing-stop.md` for the Alpaca adaptation of
  trailing-stop mechanics.
- **No implementation of factor pipeline yet.** This document is the workflow
  reference; code arrives only after Gate 1 design record.
- **Added:** MySQL 8 database design (Section 8) and the existing safety/gate
  hooks each stage must respect.

**Gaps / cautions found in the source blueprint:**
- No transaction-cost/turnover budget quantified for factor strategies (ICIC
  decays fast at daily frequency; turnover control matters as much as IC).
- IC thresholds (Mean IC > 0.02–0.03, ICIR > 0.5) are reasonable starting
  screening heuristics, **not** validated constants — treat as pre-registered
  filter criteria subject to the IS-only calibration rule.
- PCA in cross-section at every timestamp needs a rolling covariance window and
  careful sign-stability handling; document the protocol before running.
- Walk-forward example (train 24 months, test 3 months) should be recorded as
  the planned protocol; never tuned after seeing OOS.
- "Survivorship & Look-Ahead Bias Prevention" is listed in the source without a
  PIT data source. Alpaca's free IEX feed is **not** PIT for delisted names —
  this is an open data-scope question (see Section 9).

---

## 1. Idea Generation & Economic Hypothesis

- **Core rule:** start with an economic, structural or behavioral rationale —
  never blind data mining.
- **Examples:** post-earnings drift, supply-chain momentum (e.g., rare-earth vs.
  semiconductor spreads), volatility mean reversion, quality/profitability
  anomalies.
- **Deliverable:** mathematical definition of the signal, expected holding
  horizon, and why the inefficiency should persist.
- **Repo hook:** record as a Gate 1 decision record before any backtest; register
  the pipeline in `governance/pipelines/registry.json` with allocation policy
  and risk budget.

## 2. Investment Universe Collection & Data Cleaning

- **Universe selection:** liquidity, average daily dollar volume (ADV), borrow
  / short constraints. In this repo the shared universe is
  `core/universes/ETF_universe.json` (32 ETFs, current default); proposals for
  new symbols go to `core/universes/`, never block-local copies.
- **Survivorship & look-ahead bias prevention:** point-in-time (PIT) data,
  delisted names included, fundamental reports lagged by true public filing
  dates. (Open question for Alpaca data — see Section 9.)
- **Cleaning & normalization:**
  - Winsorization — clip outliers at 1st/99th percentile or ±3σ.
  - Cross-sectional standardization (z-score at each timestamp `t`):
    `z_i = (x_i - μ_t) / σ_t`, industry-neutralized or sector-demeaned.

## 3. Security Selection: Factor Modeling, IC & Dimensionality Reduction

- **Signal testing (IC & ICIR):**
  - Cross-sectional Rank IC between factor scores at `t` and forward returns at
    `t+1`.
  - Screen for consistent power: Mean IC > 0.02–0.03, `ICIR = Mean IC / Std IC`
    > 0.5 across regimes; check IC decay at 1-day / 5-day / 20-day horizons to
    match rebalance frequency.
- **Collinearity removal & PCA:** correlated signals (P/E, EV/EBITDA, P/B)
  double-count exposure. Use PCA / orthogonalization to extract uncorrelated
  eigenportfolios, isolate idiosyncratic alpha from market/sector beta, and
  build a clean covariance matrix for risk budgeting.

## 4. In-Sample Backtesting & Portfolio Construction

- Convert combined factor alpha into target weights via mean-variance
  optimization, risk parity, or volatility-scaled sizing — subject to
  position caps (~5%), sector neutrality, turnover limits.
- **Realistic friction:** bid-ask spreads (critical for leveraged ETFs and
  extended hours), commissions, market-impact slippage — before trusting any
  Sharpe ratio.
- **Repo hook:** `backtest/` block; decisions `0002-limit-orders-only.md`,
  `0005-walk-forward-oos.md`.

## 5. Out-of-Sample (OOS) & Walk-Forward Validation

- **Strict isolation:** hold out the most recent 20%–30% of history; touch it
  only once after all parameters, lookbacks and factor weights are frozen.
- **Walk-forward:** roll training window (e.g., train 24 months → test next 3
  months, step forward); verify IC and risk-adjusted returns hold without
  overfitting. Pre-register the fold protocol before running.
- **Repo hook:** `backtest.cli --mode strategy1-validate` pattern; Gate 2
  evidence rules in `governance/validation-gates.md`.

## 6. Paper Trading (Live Simulation)

- **Execution parity:** deploy the strategy against Alpaca paper
  (`ALPACA_PAPER=true`, default) with live market data, real order types
  (limit-only / marketable limit; see two-tier trailing stop doc for stop-loss
  mechanics), RTH-only default, and automated scheduling (macOS `launchd`; no
  scheduled process exists yet in the repo).
- **Audit:** compare simulated backtest fills vs. live paper fills — latency,
  partial fills, corporate-action adjustments, spread widening.
- **Repo hook:** `paper_trading/` block through `AlpacaBroker` only — caps,
  `client_order_id` idempotency, journal + reconciliation, reports under
  `reports/paper_trading/`; Gate 3 requires >90% parity and reconciled journal.

## 7. Performance Attribution (Post-Trade Diagnostics)

| Return Component | What It Measures | Diagnostic Question |
|---|---|---|
| Market Beta Return | Exposure to broad market direction (e.g., SPY / QQQ). | Did we outperform simply because the market rallied, or add genuine edge? |
| Common Risk Factor Return | Exposure to known style/sector factors (Size, Value, Momentum, Volatility, Semis). | Was gain driven by an unintended sector bet rather than the signal? |
| Idiosyncratic Alpha | Residual return unexplained by market/style factors. | Is the core factor signal generating true statistical alpha? |
| Implementation Shortfall | Slippage, spread costs, missed fills vs. theoretical signal price. | Are costs eroding theoretical IC? |

---

## 8. MySQL Database Layer (to be added)

Purpose: a single persistent store so research, backtest, paper and reporting
read consistent data and every result is reproducible. **MySQL 8** (InnoDB,
UTF-8 `utf8mb4`, UTC timestamps). Access credentials will be provided by the
owner and live outside the repo (`.env` / local secrets only — never commit
credentials; `AGENTS.md` hard rule). Connection settings in `.env` would follow
the existing `core/config.py` env pattern (e.g. `MYSQL_HOST`, `MYSQL_PORT`,
`MYSQL_DATABASE`, `MYSQL_USER`, `MYSQL_PASSWORD` — names illustrative, to be
agreed on implementation).

### 8.1 Proposed schema (logical)

| Table | Grain / PK | Key columns | Feeds |
|---|---|---|---|
| `universe_symbols` | symbol + effective dates | symbol, name, sector/theme, active_from, active_to, source | Universe snapshots (mirrors `core/universes/`) |
| `price_bars` | symbol + bar_date + timeframe | open, high, low, close, volume, adjusted flag, feed (`iex`/`sip`), ingested_at | Indicators, volatility, backtests |
| `fundamentals_pit` | symbol + metric + filed_at | value, period_end, filed_at (point-in-time), source | Factor construction (PIT lag) |
| `factor_scores` | factor + symbol + as_of_date | raw_value, zscore, winsorized, sector_neutral | IC calculation, selection |
| `factor_ic` | factor + date + horizon (1/5/20d) | rank_ic, sample_size | IC / ICIR screening, decay |
| `factor_correlation` | date + factor_a + factor_b | corr, window_days | Collinearity / PCA checks |
| `pca_components` | calc_date + component_id | loadings JSON, explained_variance | Eigenportfolio construction |
| `backtest_runs` | run_id (uuid) | mode (research/validate/evidence), config JSON, git_commit, started/finished | Reproducibility, evidence trail |
| `backtest_metrics` | run_id + segment/fold | return, sharpe, max_dd, trades, vs_benchmark, slippage_bps | Evidence reports, Gate 2 |
| `signal_snapshots` | strategy + symbol + as_of | target_weight, signal, inputs_hash | Daily production decisions, parity audit |
| `orders_journal` | client_order_id | symbol, side, qty, limit_price, status, filled_qty, filled_avg_price, event_ts | Existing append-only journal (`logs/orders.jsonl`) mirrored/archived |
| `position_snapshots` | as_of + symbol | qty, market_value, avg_entry, stop_metadata JSON | Reconciliation, attribution |
| `attribution_results` | run/date + component | market_beta, style_factor, idiosyncratic, implementation_shortfall | Section 7 diagnostics |
| `risk_events` | event_id | kind (limit/alerts/breach), severity, payload JSON, reviewed_at | Governance risk-event records, manual review log |
| `audit_log` | id | actor/process, action, target, ts, payload JSON | Traceability for changes/runs |

### 8.2 Design principles

- **Idempotent ingestion:** unique keys + upsert so re-running data download /
  backtest writes cannot duplicate rows.
- **Reproducibility:** every `backtest_runs` row stores full config and the git
  commit; metrics link by `run_id`. No metric without a credited run.
- **Secrets & account identifiers stay out of the DB content and repo** — no
  Alpaca keys, no account numbers in stored payloads.
- **Parquet cache stays as-is** (`core/data.py` caching) for high-speed local
  reads; MySQL is the durable system-of-record and cross-block query layer.
- **Migrate order journal carefully:** keep JSONL journal authoritative for
  live/paper idempotency/reconciliation until a DB-backed journal is tested;
  mirror rows to `orders_journal` for reporting/attribution first.
- **Timestamps UTC**; timezone conversion only at display/reporting.
- **Migrations** tracked as SQL files in the repo (schema version table).
- **No Python DB driver pinned yet** — pick on implementation (e.g.
  SQLAlchemy Core + PyMySQL or mysql-connector); add to `requirements.txt`
  only when the implementation starts.

### 8.3 Stage-to-table mapping

```text
Hypothesis/Gate1 ──► decision records (repo docs) + pipeline registry (JSON)
Data ingestion   ──► universe_symbols, price_bars, fundamentals_pit
Factor research  ──► factor_scores, factor_ic, factor_correlation, pca_components
Backtest/evidence──► backtest_runs, backtest_metrics
Paper trading    ──► signal_snapshots, orders_journal, position_snapshots
Risk/attribution ──► risk_events, attribution_results, audit_log
```

## 9. Open questions / what to settle before implementation

1. **Data source for PIT / delisted names:** Alpaca free IEX history is not
   point-in-time survivorship-free; decide whether the factor workflow starts
   with ETF_universe (no delistings in scope, liquid) and document that
   limitation, or sources a PIT data vendor.
2. **Factor set & definitions:** names, formulas, rebalance frequency,
   sector-neutralization taxonomy (theme/sector mapping for the ETF universe).
3. **Universe scope:** factors on stock universe vs. current ETF_universe —
   ETF_universe is 32 sector/thematic ETFs; cross-sectional IC on 32 names is
   thin (statistically weak) — confirm intended cross-section or add stock
   universe (S&P 500 etc.) via `core/universes/`.
4. **Retention / sizing:** how much history and bar granularity to store in
   MySQL, archive policy for old runs.
5. **MySQL pooling/connection config and network access** (host/port, VPN?).
6. **Governance:** register this as a pipeline only when a specific hypothesis
   is chosen; keep risk limits `pending_approval` until owner approval.

## 10. Source files / references (current repo)

- `AGENTS.md` — hard rules (paper first, no market orders, no IBKR code)
- `governance/validation-gates.md`, `governance/pipelines.md`,
  `governance/pipelines/registry.json` — stage gates, registration defaults
- `docs/decisions/0002-limit-orders-only.md`,
  `docs/decisions/0005-walk-forward-oos.md`,
  `docs/decisions/0006-three-stage-sma-workflow.md`
- `core/universes/ETF_universe.json` — current shared universe
- `core/data.py`, `core/config.py`, `core/contracts.py`
- `backtest/`, `paper_trading/execution/broker.py`, `paper_trading/execution/journal.py`
- `research/ideas/two-tier-trailing-stop.md` — stop-loss execution blueprint
- `docs/execution-safety.md`, `docs/order-journal.md`
