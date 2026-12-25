# 0006 Three-stage SMA workflow

Status: accepted for experimentation  
Date: 2026-12-20  
Source files: `core/strategy_1_config.py`, `backtest/strategy_1.py`, `paper_trading/strategy_1.py`

## Decision

`strategy_1` now has three explicit stages:

1. `research` — IS-only small-grid parameter search, diagnostic only.
2. `validate` — walk-forward OOS on frozen parameters (`walk-forward` alias).
3. `paper` — Alpaca paper-only limit-order execution of the latest frozen
   signal.

No stage changes parameters automatically. Research never writes config, and
validation never tunes. A candidate must be deliberately copied to frozen
config/code before validation or paper execution.

## Why

The previous workflow separated IS/OOS evaluation but did not expose where
research decisions were allowed. Making the roles explicit prevents OOS from
being used as a search window. Paper execution also needs the same frozen
parameters as validation; otherwise the backtest record and real orders drift.

## Consequences

- New `run_strategy_1_research()` and `format_research_report()`.
- New `Strategy1PaperExecutor` using `AlpacaBroker` with limit orders only,
  paper gate, per-order dollar cap, idempotent `client_order_id`, and isolated
  journal at `logs/strategy_1/orders.jsonl`.
- CLI default mode is `validate`; `research`, `validate`, `evidence`, `paper`,
  `check-data` are first-class. `walk-forward` remains an alias.
- `Strategy1Config` adds `max_order_dollar_value` and `journal_path`.
- Tests cover IS-only research ranking and unchanged evidence/walk-forward
  behavior.

## Caveats

- Research ranking by IS Sharpe can overfit. It is not evidence and must not be
  used to pick parameters after looking at OOS.
- Paper mode fetches fresh bars by default. `--use-cache` is available for
  rehearsal only and may trade on stale signals.
- The paper adapter submits limit orders only; it has no live-order path.
- Backtests still omit commissions and ETF financing costs.

## Related

- [Strategy 1](../profiles/strategy-1.md)
- [Backtest and evidence](../backtest-evidence.md)
- [Execution safety](../execution-safety.md)
