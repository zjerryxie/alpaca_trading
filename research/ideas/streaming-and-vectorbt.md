# Idea: Streaming Paper Process + VectorBT Historical Backtest

Status: **staging / reviewed 2026-12-25**, not approved for implementation  
Related: `paper_trading/`, `backtest/`, `core/`

## Original idea (attached proposal)

The proposal suggested two Python processes:

1. **Backward validation** — pull Alpaca historical bars with `alpaca-py` and
   run vectorized simulations in VectorBT (or Backtrader), with a z-score
   mean-reversion example.
2. **Forward paper trading** — stream live bars over WebSocket, seed a rolling
   window on startup, compute signals in a shared `strategy.py`, and route
   orders to `TradingClient(..., paper=True)` with 24/5 extended-hours limit
   orders.

It also suggested shared strategy code, overnight/BOATS feeds, background
service deployment and automatic reconnection.

## Review verdict

**Conceptually useful as a future execution reference; not approved for the
current adaptive strategy.**

What aligns with this repository:

- Separate research/backtest from forward paper execution.
- Keep strategy math in one shared module rather than duplicating indicators.
- Seed warmup history before acting on the first live bar.
- Persist state and reconcile orders.

What conflicts with the current repo and strategy:

- The adaptive strategy is daily-bar, single-symbol, long/cash and weight-based.
  A continuous 24/5 WebSocket loop is unnecessary and would change the data,
  liquidity and cost assumptions.
- VectorBT adds a second backtest engine with different fill semantics than the
  existing next-bar-open engine. It is not installed and does not solve the
  current adaptive issues (inactive trend sleeve, cash drag, turnover and a
  single OOS split).
- The example directly calls `TradingClient` and builds `LimitOrderRequest`
  from strategy/streaming code. That bypasses the required broker boundary,
  dollar caps, idempotency, journal, reconciliation and paper/live gate.
- The sample signal-on-close / fill-on-close pattern is a look-ahead risk;
  existing backtests shift decisions to the next open.
- Overnight/overnight-equity feeds (`DataFeed.OVERNIGHT`/`BOATS` exist in
  `alpaca-py 0.45.0`) require separate account/asset eligibility and fresh
  evidence. They are out of scope for the current adaptive strategy.

## What to consider later

- For **daily** strategies, a scheduled closed-bar fetch process is simpler and
  safer than a long-running bar stream. It should still seed warmup bars,
  persist per-bar idempotency keys, reconcile and write a run report.
- Use `paper_trading/execution/` as the only order path; never construct limit
  orders in a research strategy or stream callback.
- Evaluate VectorBT only as an isolated exploratory tool for multi-asset
  research; the pandas `backtest/` engine remains the evidence source of truth
  unless both engines are reconciled on the same data.
- If a streaming/overnight strategy is pursued, create a separate frozen design
  with explicit data feed, spread, liquidity, extended-hours limit-order and
  failure-recovery tests before any paper automation.

## Research questions to answer before promotion

1. Does the strategy need intraday/overnight data at all, or is a daily closed
   bar sufficient?
2. What is the exact warmup requirement and initial state for live execution?
3. How are duplicate events, reconnects, missed bars and partial fills handled?
4. How does the backtest fill model compare with paper fills under the same
   limit-order rules?
5. Does the added data/feed/cost complexity improve out-of-sample evidence
   versus the simpler daily process?
