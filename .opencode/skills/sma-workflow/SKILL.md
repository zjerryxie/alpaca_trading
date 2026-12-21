---
name: sma-workflow
description: Run the strategy_1 SMA crossover workflow in three stages (research, validation, paper). Use when asked to research/tune, validate, or paper-execute the TECL/XLK SMA strategy, or when asked about the SMA workflow stages.
---

# SMA Workflow (strategy_1)

Use this skill for `profiles/strategy_1/` (single-ETF daily SMA crossover, long/cash, Alpaca paper only).

## Hard rules

- **Paper only.** Never place live orders. `ALPACA_PAPER=true` must remain default; live gate stays locked.
- **No market orders.** Execution uses limit/marketable-limit orders through `AlpacaBroker`.
- **No parameter tuning on OOS.** Research may search IS only. Validation/paper use frozen params.
- **Freeze before validate/paper.** Research never writes config. To adopt a candidate, edit `profiles/strategy_1/config.py` (or pass explicit CLI args) deliberately, record the decision, then rerun validation.
- **No secrets.** Keys live in `.env` only.
- **Evidence is exploratory** until: frozen params, OOS window, realistic costs/slippage, benchmark, and a paper record.

## Stages

### 1) Research (IS only, diagnostic)
Purpose: explore candidate SMA windows. **Not evidence.**

```bash
python -m profiles.strategy_1.cli --mode research --symbol XLK --use-cache
```

- Searches small fast/slow grid on in-sample bars only; ranks by IS Sharpe.
- Reports best IS candidate and current frozen config.
- Reserves OOS tail untouched.
- Do **not** adopt the winner automatically. Prefer a parameter plateau; beware multiple-testing/overfit.

### 2) Validation (OOS, frozen)
Purpose: measure generalization of frozen rule.

```bash
python -m profiles.strategy_1.cli --mode validate --symbol XLK --folds 5 --use-cache
# alias: --mode walk-forward
python -m profiles.strategy_1.cli --mode evidence --symbol XLK --use-cache
```

- `validate` = expanding walk-forward OOS folds; reports per-fold and mean/median/worst/best, vs SPY and buy-and-hold.
- `evidence` = single IS/OOS split + OOS slippage sweep (0/5/10/25 bps).
- Each fold inherits split-time position state but is funded with fresh capital (comparable % returns).
- If params changed after seeing OOS, OOS is contaminated; discard and get a new holdout.

### 3) Paper (execution, frozen)
Purpose: confirm real paper order path.

```bash
python -m profiles.strategy_1.cli --mode paper --symbol XLK --dollars 1000
```

- Refreshes fresh bars by default (`--use-cache` only for rehearsal).
- Uses frozen `fast_window`/`slow_window` from config.
- Submits capped limit orders via `AlpacaBroker`; idempotent client IDs; isolated journal `profiles/strategy_1/logs/orders.jsonl`.
- May produce `hold` when target matches current position — that is a valid safe outcome.
- After any submission, reconcile and record fills.

## Recommended sequence

1. `pytest -q`
2. `--mode research --symbol XLK --use-cache` (only if selecting params)
3. Freeze params in config + decision record
4. `--mode validate --symbol XLK --folds 5 --use-cache`
5. `--mode evidence --symbol XLK --use-cache`
6. Inspect OOS/slippage sensitivity; stop if weak/fragile
7. `--mode paper --symbol XLK --dollars 1000` (small size)
8. Reconcile journal / compare fills
9. Record result in `docs/profiles/`

## Key files

- `profiles/strategy_1/config.py` — frozen params/default window/caps
- `profiles/strategy_1/backtest.py` — research, evidence, walk-forward
- `profiles/strategy_1/execution.py` — paper limit-order adapter
- `profiles/strategy_1/cli.py` — CLI
- `docs/profiles/strategy-1.md` — workflow doc
- `docs/decisions/0005-walk-forward-oos.md`, `0006-three-stage-sma-workflow.md`
- `docs/profiles/strategy-1-run-2026-12-20.md` — example run record

## Reporting guardrails

- Say "exploratory backtest/paper result", never profit guarantee or track record.
- Report both SPY and buy-and-hold benchmark; include max drawdown and slippage sensitivity.
- State data limitations (e.g. IEX history start) and that single-split OOS can be lucky; prefer walk-forward distribution.
