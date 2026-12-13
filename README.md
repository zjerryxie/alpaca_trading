# Alpaca Trading (personal account)

A **personal-account** Alpaca implementation, separate from the client-facing
`myInvestment` / IBKR platform. It is intentionally smaller: one Alpaca account,
US stocks/ETFs, paper first.

> **Status: prototype.** It is not the client platform and must not be used for
> client money. Live trading is locked by default. Read `AGENTS.md` before adding
> execution code.

## What is here

| Area | File |
|---|---|
| Config and dollar caps | `config.py` |
| Historical IEX bars + Parquet cache | `data/downloader.py` |
| Strategy contract | `strategies/base_strategy.py` |
| SMA crossover example | `strategies/ma_crossover.py` |
| Next-bar-open backtest | `backtest/engine.py` |
| Alpaca paper wrapper | `execution/alpaca_broker.py` |
| CLI | `main.py` |
| Architecture PDF | `docs/Alpaca_End_to_End_Trading_Workflow_v2.pdf` |

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env       # add your PAPER keys
python main.py --mode backtest --symbols AAPL MSFT SPY
python main.py --mode paper --symbols AAPL MSFT SPY --dollars 1000
```

Paper is the default. Set `ALPACA_PAPER=false` **and** `ALPACA_ALLOW_LIVE=I_UNDERSTAND_LIVE_TRADING`
only if you deliberately move to live. Never commit `.env`.

## Boundaries

- Personal account only; no client data, no multi-client roles, no IBKR code.
- US ETFs/stocks first; no futures/forex/international.
- The current execution wrapper is a prototype: it uses market orders and has no
  idempotency/journal/reconciliation. Do not enable live until those are added.
- The strategy/backtest layer is broker-agnostic; keep it that way so a validated
  idea can be ported to `myInvestment` with a different adapter.

## Relationship to myInvestment

- `myInvestment` + IBKR: client accounts, multi-client controls, audit, UAT/prod,
  futures/options/global.
- `alpaca_trading`: personal Alpaca sandbox and simple US ETF execution.

Share the **strategy logic**, not the broker code. A result here is exploratory;
a decision-grade result belongs in `myInvestment` with the IBKR data/cost model.
