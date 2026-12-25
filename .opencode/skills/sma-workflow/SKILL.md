---
name: sma-workflow
description: Run the strategy_1 SMA crossover workflow in three stages (research, validation, paper). Use when asked to research/tune, validate, or paper-execute the TECL/XLK SMA strategy, or when asked about the SMA workflow stages.
---

# SMA Workflow (strategy_1)

Use this skill for `strategy_1` (`core/strategy_1_config.py`, `backtest/strategy_1.py`, `paper_trading/strategy_1.py`) (single-ETF daily SMA crossover, long/cash, Alpaca paper only).

## Hard rules

- **Paper only.** Never place live orders. `ALPACA_PAPER=true` must remain default; live gate stays locked.
- **No market orders.** Execution uses limit/marketable-limit orders through `AlpacaBroker`.
- **No parameter tuning on OOS.** Research may search IS only. Validation/paper use frozen params.
- **Freeze before validate/paper.** Research never writes config. To adopt a candidate, edit `core/strategy_1_config.py` (or pass explicit CLI args) deliberately, record the decision, then rerun validation.
- **No secrets.** Keys live in `.env` only.
- **Evidence is exploratory** until: frozen params, OOS window, realistic costs/slippage, benchmark, and a paper record.
- **Governance gates apply.** Stage order is research → backtest → paper → live; each stage ends with a measured go/no-go gate in `governance/validation-gates.md`.

## Stages

### 1) Research (IS only, diagnostic)
Purpose: explore candidate SMA windows. **Not evidence.**

```bash
python -m backtest.cli --mode strategy1-research --symbol XLK --use-cache
```

- Searches small fast/slow grid on in-sample bars only; ranks by IS Sharpe.
- Reports best IS candidate and current frozen config.
- Reserves OOS tail untouched.
- Do **not** adopt the winner automatically. Prefer a parameter plateau; beware multiple-testing/overfit.

### 2) Validation (OOS, frozen)
Purpose: measure generalization of frozen rule.

```bash
python -m backtest.cli --mode strategy1-validate --symbol XLK --folds 5 --use-cache
python -m backtest.cli --mode strategy1-evidence --symbol XLK --use-cache
```

- `validate` = expanding walk-forward OOS folds; reports per-fold and mean/median/worst/best, vs SPY and buy-and-hold.
- `evidence` = single IS/OOS split + OOS slippage sweep (0/5/10/25 bps).
- Each fold inherits split-time position state but is funded with fresh capital (comparable % returns).
- If params changed after seeing OOS, OOS is contaminated; discard and get a new holdout.

### 3) Paper (execution, frozen)
Purpose: confirm real paper order path.

```bash
python -m paper_trading.cli --strategy strategy_1 --symbol XLK --dollars 1000
```

- Refreshes fresh bars by default (`--use-cache` only for rehearsal).
- Uses frozen `fast_window`/`slow_window` from config.
- Submits capped limit orders via `AlpacaBroker`; idempotent client IDs; isolated journal `logs/strategy_1/orders.jsonl`.
- May produce `hold` when target matches current position — that is a valid safe outcome.
- After any submission, reconcile and record fills.

## Recommended sequence

1. `pytest -q`
2. `python -m backtest.cli --mode strategy1-research --symbol XLK --use-cache` (only if selecting params)
3. Freeze params in config + decision record
4. `python -m backtest.cli --mode strategy1-validate --symbol XLK --folds 5 --use-cache`
5. `python -m backtest.cli --mode strategy1-evidence --symbol XLK --use-cache`
6. Inspect OOS/slippage sensitivity; stop if weak/fragile
7. `python -m paper_trading.cli --strategy strategy_1 --symbol XLK --dollars 1000` (small size)
8. Reconcile journal / compare fills
9. Record result in `docs/profiles/`

## Key files

- `core/strategy_1_config.py` — frozen params/default window/caps
- `backtest/strategy_1.py` — research, evidence, walk-forward
- `paper_trading/strategy_1.py` — paper limit-order adapter
- `backtest/cli.py / paper_trading/cli.py` — CLI
- `docs/profiles/strategy-1.md` — workflow doc
- `governance/README.md`, `governance/validation-gates.md` — repo-wide stage gates
- `docs/decisions/0005-walk-forward-oos.md`, `0006-three-stage-sma-workflow.md`
- `docs/profiles/strategy-1-run-2026-12-20.md` — example run record

## Reporting guardrails

- Say "exploratory backtest/paper result", never profit guarantee or track record.
- Report both SPY and buy-and-hold benchmark; include max drawdown and slippage sensitivity.
- State data limitations (e.g. IEX history start) and that single-split OOS can be lucky; prefer walk-forward distribution.
