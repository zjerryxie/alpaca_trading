# AGENTS.md — Alpaca personal trading project

## Scope

This project is a **personal-account Alpaca implementation**. It is not the
client-facing `myInvestment` platform. Do not add client identities, account
numbers, IBKR Gateway code, multi-client state, or client reports here.

## Hard rules

- **Paper first.** `ALPACA_PAPER=true` is the default. Live requires both
  `ALPACA_PAPER=false` and `ALPACA_ALLOW_LIVE=I_UNDERSTAND_LIVE_TRADING`.
- **No secrets in the repo.** Credentials live only in `.env`; `.env` is ignored.
- **No market orders for live.** The current prototype uses market orders; convert
  to limit orders, add idempotency, an order journal and reconciliation before
  enabling live.
- **Per-order and per-position dollar caps** are mandatory and must fail closed.
- **Do not mix broker code with strategy code.** Strategies emit target positions
  or signals; the broker adapter executes.
- **No client claims.** This repository is a personal research/paper project, not
  a fund, not a track record.

## Layout

`config.py` (env/caps) · `data/` (Alpaca bars) · `strategies/` (signals) ·
`backtest/` (next-bar open) · `execution/` (Alpaca paper wrapper) · `main.py` (CLI).

## Evidence standard

A backtest is exploratory until it has:
1. a frozen parameter set,
2. an out-of-sample window,
3. realistic costs/slippage,
4. a benchmark,
5. a paper record.

Do not tune SMA windows on the same data used to report the result.
