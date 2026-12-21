# AGENTS.md — Alpaca personal trading project

## Scope

This project is a **personal-account Alpaca implementation**. It is not the
client-facing `myInvestment` platform. Do not add client identities, account
numbers, IBKR Gateway code, multi-client state, or client reports here.

## Hard rules

- **Paper first.** `ALPACA_PAPER=true` is the default. Live requires both
  `ALPACA_PAPER=false` and `ALPACA_ALLOW_LIVE=I_UNDERSTAND_LIVE_TRADING`.
- **No secrets in the repo.** Credentials live only in `.env`; `.env` is ignored.
- **No market orders.** The current root and profile execution paths use limit
  orders / marketable limits. Do not add a market-order path. Live still requires
  idempotency, an order journal and reconciliation before it can be considered.
- **Per-order and per-position dollar caps** are mandatory and must fail closed.
- **Do not mix broker code with strategy code.** Strategies emit target positions
  or signals; the broker adapter executes.
- **No client claims.** This repository is a personal research/paper project, not
  a fund, not a track record.

## Layout

`config.py` (env/caps) · `data/` (Alpaca bars) · `strategies/` (signals) ·
`backtest/` (next-bar open) · `execution/` (Alpaca paper wrapper) · `main.py` (CLI) ·
`profiles/` (isolated strategy profiles) · `docs/` (AI knowledge base).

## Knowledge base

Start with `docs/index.md` for architecture, config, data, strategy, backtest,
execution, runbook, troubleshooting and decision records. Treat code and tests
as the final source of truth; update the matching doc when behavior changes.

## Evidence standard

A backtest is exploratory until it has:
1. a frozen parameter set,
2. an out-of-sample window,
3. realistic costs/slippage,
4. a benchmark,
5. a paper record.

Do not tune SMA windows on the same data used to report the result.

## SMA workflow (strategy_1)

Run the three stages in order; do not skip the freeze boundary:

1. **Research (IS only)** — `python -m profiles.strategy_1.cli --mode research --symbol XLK --use-cache`.
   Diagnostic parameter search on in-sample bars only. Never writes config. Not evidence.
2. **Freeze** — copy chosen params into `profiles/strategy_1/config.py` (or explicit args) and record a decision doc. Do this only on IS evidence.
3. **Validate (OOS, frozen)** — `python -m profiles.strategy_1.cli --mode validate --symbol XLK --folds 5 --use-cache` (alias `walk-forward`).
   Also run `--mode evidence` for single-split + slippage sweep.
4. **Paper (execution, frozen)** — `python -m profiles.strategy_1.cli --mode paper --symbol XLK --dollars 1000`.
   Paper only, limit orders only, capped, idempotent, journaled. Reconcile after submission.

If parameters change after seeing OOS, the OOS is contaminated: discard it and use a new holdout. Use the `sma-workflow` skill for the detailed checklist.
