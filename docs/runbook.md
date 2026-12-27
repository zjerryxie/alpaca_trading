# Runbook

Status: canonical  
Last reviewed: 2026-12-26  
Source files: `governance/validation-gates.md`, `paper_trading/cli.py`, `backtest/cli.py`, `research/README.md`, `requirements.txt`

## Prerequisites

```bash
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Create a local `.env` with your paper keys. No tracked `.env.example` exists in
the current tree, and no credentials belong in the repo.

Paper commands validate config at startup and therefore require paper keys.
Backtest commands require keys only when fetching missing data; cached or
injected data can run without credentials.

## Verify the repo

```bash
python -m pytest
```

`pytest` also works because `pyproject.toml` sets `pythonpath = ["."]`.
See [Testing](testing.md).

Verify the central pipeline registry (every pipeline's stage, lifecycle status,
performance, issues and gate decisions):

```bash
python -m governance.pipeline_registry validate
python -m governance.pipeline_registry list
python -m governance.pipeline_registry show strategy_1
```

Registry policy and status definitions: `governance/pipelines.md`.
Registration does not bypass any gate in
[Validation gates](../governance/validation-gates.md).

## Registration and scope defaults

Unless a pipeline explicitly overrides them, registration defaults are:

| Setting | Default |
|---|---|
| Allocation | 70% stock/equity, 10% bond/fixed income, 20% cash (`balanced_70_10_20`) |
| Allocation tolerance band | ±5 percentage points |
| Investment universe | `ETF_universe` |

Omitted allocation, band, status and universe fields are resolved from the
registry defaults when the registry is validated, listed or shown. The default
allocation-tolerance status is `pending_approval`, so defaults never grant gate
approval or permission to run.

For CLI processes, omitting both `--universe` and `--symbols` uses
`ETF_universe`; explicit `--symbols` overrides it. Single-symbol paper/backtest
and research modes validate their symbol against `--universe` or the default
`ETF_universe`.
A no-scope paper or backtest run therefore expands to all 32 ETF universe
instruments instead of three hard-coded symbols; check caps and intended
exposure first.

## Allocation bands and risk-limit alerts (manual review)

Each pipeline registration carries an allocation policy, per-asset tolerance
band, allocation-approval state and owner-approved risk budget. Inspect them
with:

```bash
python -m governance.pipeline_registry show <pipeline-id>
```

Before a new Gate 1/OOS/paper run, confirm `allocation_tolerance_status` and
`risk_limits.status` are `approved` and no required threshold is null. The
current ±5pp bands and null risk thresholds are `pending_approval` and are
**not** authority to run; the default band does not change that.

During a formal OOS or paper period:

1. Calculate daily historical VaR (default 95%, 1-day horizon, 252-trading-day
   lookback), rolling 21-trading-day drawdown, maximum evaluation-window
   drawdown and exposure. Compare each to the registered limit.
2. Compare each asset-class weight with the policy target ± registered band and
   with any declared policy tactical range. A weight inside either is permitted.
3. If a limit is reached (observed value at or beyond the threshold) or a weight
   is outside both the tactical range and target band, record an event in the
   registry:
   - `allocation_events` at pipeline level for allocation drift;
   - `risk_events` at the relevant stage or backtest sub-stage for risk limits.
4. Record the alert message and delivery attempt (`sent`, `failed` or
   `pending_manual`), then notify the owner through the approved channel. A
   failed delivery must remain visible and be escalated manually.
5. Keep `review_status` pending until the owner documents a decision. Alerts do
   not automatically rebalance, liquidate or retry trading.
6. For a formal OOS evaluation, an empty `risk_events` list counts as "no
   breach" only with `risk_assessment_status: "assessed"`; legacy runs use
   `not_assessed_legacy` with an explicit exemption record.

A scheduled recurring portfolio rebalance review is future scope and is not
implemented. No calendar job should be assumed to exist.

## Block 1 — Paper trading (forward-looking)

Commands refresh bars, derive the latest frozen signal, submit capped limit
orders, reconcile the journal and write reports under `reports/paper_trading/`.

### strategy_1 (frozen SMA workflow)

```bash
python -m paper_trading.cli --strategy strategy_1 --symbol XLK --dollars 1000
```

Optional flags: `--use-cache` (rehearsal only), `--fast`, `--slow`, `--start`,
`--end`, `--report-dir`, `--no-report`.

### Root SMA example

```bash
python -m paper_trading.cli --strategy sma --symbols AAPL MSFT SPY --dollars 1000
```

`--universe ETF_universe` or omitting both scope flags uses the shared universe
from `core/universes/` (the default); explicit `--symbols` is the override. Do
not combine `--universe` and `--symbols`. A full-universe paper run expands order
scope, so review caps first.

This refreshes bars, derives the latest SMA signal, submits capped limit
orders, then reconciles the journal.

Before paper:

- confirm `ALPACA_PAPER=true`,
- confirm dollar caps,
- confirm `logs/orders.jsonl` is writable and gitignored,
- confirm you understand the SMA checker is a simple executor, not a full
  portfolio rebalancer.

### Alpaca vs IBKR fill comparison

```bash
python -m paper_trading.cli --strategy sma --symbols AAPL --compare-ibkr ibkr_fills.csv
```

CSV columns: `symbol`, `side`, `qty`, `price`; optional `time`. This is import
and diff only. Do not add IBKR Gateway code.

## Block 2 — Backtest (historical)

All commands write Markdown + JSON performance reports under
`reports/backtest/` unless `--no-report` is passed.

### SMA backtest and evidence

```bash
python -m backtest.cli --mode sma --symbols AAPL MSFT SPY
python -m backtest.cli --mode sma --symbols AAPL --fast 20 --slow 50 --benchmark SPY
python -m backtest.cli --mode evidence --symbols AAPL MSFT --oos-ratio 0.3 --benchmark SPY
python -m backtest.cli --mode portfolio --universe ETF_universe --lookback 126 --top-n 3
```

Outputs return, final equity, Sharpe, max drawdown, trades, benchmark return,
excess, beta and annualized alpha. Evidence adds an OOS slippage sweep at
`0/5/10/25 bps`.

### Portfolio backtest

```bash
python -m backtest.cli --mode portfolio --symbols AAPL MSFT NVDA --lookback 126 --top-n 2 --rebalance-every 5
```

Optional `--use-bil` is reported as execution-layer behavior; the backtest itself
holds residual weight as cash.

### strategy_1 historical workflow

The default window is 2018-01-01 to 2026-12-18 so walk-forward OOS covers
multiple market regimes.

```bash
python -m backtest.cli --mode strategy1-research --symbol XLK --use-cache
python -m backtest.cli --mode strategy1-validate --symbol XLK --folds 5 --use-cache
python -m backtest.cli --mode strategy1-evidence --symbol XLK --use-cache
python -m backtest.cli --mode strategy1 --symbol XLK --use-cache
```

The workflow order is IS research → freeze params → validate/evidence → paper.
Research never writes config and validation never changes parameters.

See [Strategy 1](profiles/strategy-1.md).

## Block 3 — Research (staging, not running)

Research is intentionally not a production runner. It holds ideas and
experimental prototypes. Explore it by reading files, not scheduling it:

- `research/README.md` — staging rules and promotion path
- `research/ideas/` — feasibility studies (streaming/VectorBT, adaptive v2)
- `research/strategies/` — experimental prototypes (`adaptive_trading`,
  `hybrid_sma_rsi`, `mtf_rsi_pullback`); legacy exploratory CLIs are for
  inspection only and are not production processes

Shared universe scope lives in `core/universes/` and is used by all three blocks:
`ETF_universe.json` (32 US ETFs) plus the `core.universes` loader. Research
prototypes can read it with `--universe ETF_universe`; see
[Shared universes](universes.md).

The adaptive 2026-12-22 review, corrected results, extended-history results and
v2 roadmap are in the
[run record](profiles/adaptive-trading-run-2026-12-22.md),
[decision 0007](decisions/0007-adaptive-v1-freeze-and-v2-enhancements.md) and
`research/ideas/adaptive-v2.md`.

The MTF prototype remains staged under `research/strategies/mtf_rsi_pullback/`.
Read [MTF RSI Pullback profile](profiles/mtf-rsi-pullback.md) before exploring
it. Use `check-alignment` before trusting a 4H scan in any future promotion.

## Safe operating sequence

Stage order is strict: **research → backtest → paper → live**. Do not begin a
later stage until the earlier gate in
[Validation gates](../governance/validation-gates.md) passes.

1. Run `python -m pytest`.
2. Register the pipeline's allocation policy/tolerance and get its risk budget
   approved. Define security selection, model, data/cost assumptions and IS-only
   diagnostics in `research/`; reserve OOS before viewing it. Gate 1 admits a
   documented design and calibration protocol, not final optimized parameters.
3. In backtest Stage 2A, calibrate parameters on IS only; log trials, freeze the
   full design and record a decision/freeze checkpoint.
4. Run Stage 2B OOS validation with frozen rules and fresh untouched data. Record
   allocation-matched benchmark, performance, slippage, VaR/rolling drawdown and
   exposure assessments, plus every breach and alert/manual-review outcome. Gate
   2 thresholds remain Sharpe > 1.5 (min 1.0), MDD < 15–20%, profit factor > 1.5,
   benchmark and robustness criteria; no OOS tuning.
5. If the design changes after OOS inspection, mark that window contaminated and
   reserve a fresh holdout before evaluation.
6. Run `paper_trading.cli` only after Gate 2, using the frozen design; monitor and
   record risk-limit and allocation-band alerts for manual review.
7. Reconcile the journal and compare paper/backtest over exact dates. Gate 3
   requires 4–8 weeks and 100+ trades where appropriate (or pre-registered
   decision-cycle sample), Sharpe within 20–30% of backtest, MDD within envelope,
   profit factor > 1.3, >90% parity, 99.9%+ uptime, zero cap/market-order
   breaches, and documented risk-event dispositions.
8. Live requires explicit approval plus `ALPACA_PAPER=false` and
   `ALPACA_ALLOW_LIVE=I_UNDERSTAND_LIVE_TRADING`; start with small-capital
   incubation (4+ weeks) and Gate 4 before scaling or reverting.

## Shared universe scope

- Canonical files: `core/universes/*.json` (default `ETF_universe.json`).
- Loader/validation: `core/universes/__init__.py`.
- Paper/backtest multi-symbol CLIs: `--universe ETF_universe` or explicit
  `--symbols`; never both.
- Single-symbol workflows use `--universe` to validate `--symbol` when supplied.
- Do not copy universes into `research/`, `paper_trading/` or `backtest/`.

## Safety checklist

- [ ] `ALPACA_PAPER=true`
- [ ] No live phrase set accidentally
- [ ] `MAX_ORDER_DOLLAR_VALUE` and `MAX_POSITION_DOLLAR_VALUE` reviewed
- [ ] No secrets staged or committed
- [ ] Tests pass
- [ ] Parameters frozen before OOS reporting
- [ ] Journal path gitignored
- [ ] Research code is not wired into paper execution
- [ ] Universe scope comes from shared `core/universes/` or explicit symbols
- [ ] No client data or client claims

## Cache, journals and reports

- Root bars: `data/**/*.parquet` (gitignored)
- strategy_1 cache/journal: `data/strategy_1/`, `logs/strategy_1/orders.jsonl`
- Paper journal: `logs/orders.jsonl` (gitignored)
- Research caches/journals: `research/**/data/`, `research/**/logs/` (gitignored)
- Backtest reports: `reports/backtest/*.md` + `*.json` (gitignored)
- Paper reports: `reports/paper_trading/*.md` + `*.json` (gitignored)

Delete stale cache only when you intend to refetch. Paper mode refreshes market
data regardless of cache (except explicit strategy_1 `--use-cache` rehearsal).

## Related

- [Governance policy](../governance/README.md)
- [Validation gates](../governance/validation-gates.md)
- [Config](config.md)
- [Execution safety](execution-safety.md)
- [Troubleshooting](troubleshooting.md)
