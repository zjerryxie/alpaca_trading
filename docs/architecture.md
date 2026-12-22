# Architecture

Status: canonical  
Last reviewed: 2026-12-20  
Source files: `main.py`, `config.py`, `data/`, `strategies/`, `backtest/`, `execution/`, `profiles/`

## Summary

The project is deliberately layered. Strategies emit intents; broker adapters
execute them. Data and backtest layers do not submit orders. The same strategy
contract can later be ported to `myInvestment` with a different adapter.

## Layers

| Layer | Location | Responsibility | Must not do |
|---|---|---|---|
| Config / safety | `config.py` | Env vars, caps, paper/live gate | Hold credentials in source |
| Market data | `data/downloader.py` | Alpaca bars + Parquet cache | Submit orders |
| Strategy | `strategies/` | Signals or target weights | Talk to a broker |
| Backtest | `backtest/` | Next-bar-open simulation, evidence | Submit orders |
| Execution | `execution/` | Alpaca paper wrapper, journal, reconciliation | Contain strategy logic |
| CLI | `main.py` | Root workflows | Bypass `settings.validate()` |
| Profiles | `profiles/` | Isolated strategy-specific stack | Leak client/multi-account concerns |

## Root data flow

```text
.env -> config.py -> main.py
                       |
                       +-> data/downloader.py -> data/*.parquet
                       +-> strategies/ -> signals or target weights
                       +-> backtest/ -> reports / evidence
                       +-> execution/alpaca_broker.py -> Alpaca paper
                                      -> execution/order_journal.py
```

Root modes in `main.py`:

- `backtest` — single-symbol SMA strategy report.
- `paper` — refresh bars, derive the latest signal, submit capped limit order,
  then reconcile.
- `evidence` — in-sample/OOS split, benchmark, slippage sweep.
- `portfolio` — multi-symbol weight-target backtest.

`main.py` calls `settings.validate()` at startup, so every root CLI mode
requires credentials in `.env`, even offline/backtest workflows with cached data.

## Profile data flow

The experimental profile has its own CLI and storage:

```text
profiles/mtf_rsi_pullback/cli.py
  -> data.py (SIP/4H/Daily bars, isolated cache)
  -> strategy.py (Daily trend + 4H RSI pullback)
  -> backtest.py (MTF backtest + OOS evidence)
  -> execution.py (bracket entries + RSI exits)
  -> AlpacaBroker + profile-local journal
```

See [MTF RSI Pullback profile](profiles/mtf-rsi-pullback.md).

## Broker boundary

`execution/alpaca_broker.py` is the only root Alpaca trading adapter. It owns:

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
- Keep data, strategy, backtest and execution modules separate.

## Verification

- [Testing](testing.md) lists the invariant tests.
- [Runbook](runbook.md) gives the safe operating sequence.
- [Execution safety](execution-safety.md) details the mandatory guards.
