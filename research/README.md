# Research Block (Block 3 — Staging, Not Running)

This directory is the staging area for **ideas**, not an operational process.
Nothing here is scheduled, wired into the paper-trading runner, or part of the
backtest evidence path until it is promoted through the gates below.

## What belongs here

- `ideas/` — strategy hypotheses, data-source proposals, execution architecture
  notes and feasibility studies, including the 2026-12-25 streaming/VectorBT
  proposal.
- `strategies/` — experimental strategy prototypes kept for review
  (`adaptive_trading`, `hybrid_sma_rsi`, `mtf_rsi_pullback`). Their CLIs are
  exploratory only and must not be treated as production runners.
- New data and scope proposals that are not yet justified or tested belong in
  `ideas/` until promoted.

Shared investment universes (including `ETF_universe.json`) live in
`core/universes/` and are used by all three blocks. Research proposes changes
there, not in a research-local copy.

## Promotion path

Stage gates and metrics are defined in `governance/validation-gates.md`.

1. **Idea / research** — define the question, data and hypothesis here. No
   scheduled process and no order path. Gate 1 requires the thesis, data/cost
   model, IS diagnostic and frozen candidate parameters.
2. **Backtest block** — implement a promoted strategy in `core/` and evaluate it
   with the historical block (`python -m backtest.cli ...`). Record a frozen
   parameter set and a fresh holdout. Gate 2 requires OOS metrics, benchmark,
   slippage robustness and a report.
3. **Paper block** — only after the evidence gate passes, wire the strategy
   into `paper_trading/` with limit-only orders, dollar caps, idempotency,
   journaling, reconciliation and report output. Gate 3 requires the paper
   duration/sample, metrics, >90% parity vs backtest and reconciliation before
   any live request.

## Non-negotiable boundaries

- Research never bypasses `paper_trading/execution/` to talk to Alpaca.
- Research never uses market orders or live credentials.
- Research results are exploratory, not a track record.
- Do not tune parameters on out-of-sample data.
- Keep client data, account identifiers and secrets out of this repository.
