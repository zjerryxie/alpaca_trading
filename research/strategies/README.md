# Experimental Strategy Prototypes

These packages are staged research prototypes, not production runtime blocks.
They may contain exploratory backtest/CLI helpers for inspection, but they are
not wired into `paper_trading/` or the operational `backtest.cli` workflow.

- `adaptive_trading/` — regime dispatcher + mean-reversion/trend testbed; v1
  freeze and v2 roadmap are documented in `docs/profiles/adaptive-trading.md`.
- `hybrid_sma_rsi/` — SMA trend + RSI timing prototype.
- `mtf_rsi_pullback/` — multi-timeframe 4H/1D experimental prototype with a
  bracket-order execution module kept as staged code until promoted.

Promotion requires a frozen design, fresh holdout evidence in the backtest
block, and a separate paper-trading integration with all safety invariants.
