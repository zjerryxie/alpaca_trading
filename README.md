# Alpaca Trading (personal account)

A **personal-account** Alpaca implementation, separate from the client-facing
`myInvestment` / IBKR platform. It is intentionally smaller: one Alpaca account,
US stocks/ETFs, paper first.

> **Status: prototype.** It is not the client platform and must not be used for
> client money. Live trading is locked by default. Read `AGENTS.md` before adding
> execution code.

## Knowledge base

For AI agents and deeper project context, start at
[`docs/index.md`](docs/index.md). `AGENTS.md` stays the behavioral rulebook;
`docs/` is the searchable knowledge base.

## What is here

| Area | File |
|---|---|
| Config, dollar caps, gate phrase | `config.py` |
| Historical IEX bars + Parquet cache | `data/downloader.py` |
| Signal + portfolio strategy contracts | `strategies/base_strategy.py` |
| SMA crossover example | `strategies/ma_crossover.py` |
| Equal-weight / momentum portfolios + rebalancer | `strategies/portfolio.py` |
| Next-bar-open backtest (+ benchmark, alpha/beta) | `backtest/engine.py` |
| Multi-symbol portfolio backtest | `backtest/portfolio_engine.py` |
| OOS split, slippage sweep, evidence | `backtest/evidence.py` |
| Alpaca paper wrapper (limit-only, idempotent) | `execution/alpaca_broker.py` |
| Append-only order journal | `execution/order_journal.py` |
| Alpaca-vs-IBKR fill comparison (CSV import) | `execution/fill_comparison.py` |
| CLI | `main.py` |
| Isolated MTF RSI profile (experimental) | `profiles/mtf_rsi_pullback/` |
| TECL crossover workflow (`strategy_1`) | `profiles/strategy_1/` |
| AI knowledge base | `docs/index.md` |
| Architecture PDF | `docs/Alpaca_End_to_End_Trading_Workflow_v2.pdf` |
| Adaptive trading review PDF | `docs/latex/adaptive_trading_review.pdf` |

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# create .env with your PAPER keys (no tracked .env.example exists)
python main.py --mode backtest --symbols AAPL MSFT SPY
python main.py --mode paper --symbols AAPL MSFT SPY --dollars 1000
python main.py --mode evidence --symbols AAPL MSFT --oos-ratio 0.3 --benchmark SPY
python main.py --mode portfolio --symbols AAPL MSFT NVDA --lookback 126 --top-n 2 --rebalance-every 5
python main.py --mode paper --compare-ibkr ibkr_fills.csv   # diff vs an exported IBKR fills CSV
```

Paper is the default. Set `ALPACA_PAPER=false` **and** `ALPACA_ALLOW_LIVE=I_UNDERSTAND_LIVE_TRADING`
only if you deliberately move to live. Never commit `.env`.

## Boundaries

- Personal account only; no client data, no multi-client roles, no IBKR code.
- US ETFs/stocks first; no futures/forex/international.
- Live stays locked by default. The adapter enforces the paper gate itself, and
  the order path is limit-only: no market orders exist. Every order is journalled
  under a `client_order_id` and can be reconciled (status, fills, partial fills).
- The strategy/backtest layer is broker-agnostic; keep it that way so a validated
  idea can be ported to `myInvestment` with a different adapter.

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
  fills and pass `--compare-ibkr`; `execution/fill_comparison.py` diffs VWAPs and
  slippage.

## Configuration (environment)

Existing caps plus:

- `LIMIT_OFFSET_BPS` (default `5.0`) — marketable-limit offset.
- `CLIENT_ORDER_ID_PREFIX` (default `alpaca`).
- `ORDER_JOURNAL_PATH` (default `logs/orders.jsonl`).
- `BENCHMARK_SYMBOL` (default `SPY`).
- `CASH_BUFFER_WEIGHT` (default `0.05`).
- `OOS_SPLIT_RATIO` (default `0.3`).

## Relationship to myInvestment

- `myInvestment` + IBKR: client accounts, multi-client controls, audit, UAT/prod,
  futures/options/global.
- `alpaca_trading`: personal Alpaca sandbox and simple US ETF execution.

Share the **strategy logic**, not the broker code. A result here is exploratory;
a decision-grade result belongs in `myInvestment` with the IBKR data/cost model.
