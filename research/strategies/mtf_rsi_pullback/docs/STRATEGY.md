# Multi-Timeframe Daily Trend + 4-Hour RSI Pullback Profile

An isolated personal-account strategy profile inside `alpaca_trading` with its own
configuration, SIP data fetcher/cache, strategy signal engine, 4H/Daily backtester,
limit-only bracket execution adapter, and documentation.

> **Safety & Boundaries:** Follows [AGENTS.md](../../../../AGENTS.md) — personal
> Alpaca account only, `ALPACA_PAPER=true` by default, limit-only entries and exits,
> fail-closed `MAX_ORDER_DOLLAR_VALUE` / `MAX_POSITION_DOLLAR_VALUE` caps,
> idempotent `client_order_id`, and append-only order journaling.

## Strategy Rules

| Component | Timeframe | Condition | Purpose |
|---|---|---|---|
| **1. Trend Filter** | Daily (`1Day`) | `Close > SMA(200)` and `EMA(50) > SMA(200)` | Trade pullbacks only in structurally healthy uptrends |
| **2. Entry Trigger** | 4-Hour (`4Hour`) | Wilder `RSI(14)` drops `< 35` then crosses `>= 35` | Enter on confirmed bounce rather than catching a falling knife |
| **3. Profit Target / Exit** | 4-Hour (`4Hour`) | `RSI(14) >= 68` (configurable 65–70) or optional trailing ATR stop | Lock in swing gains on short-term overextension |
| **4. Risk Stop-Loss** | Order Level | Bracket `StopLossRequest` at `2.0 × ATR(14)` below entry | Server-side capital protection even if local runner goes offline |

## Market Data & Lookahead Prevention

- **SIP Feed & Adjustments:** Uses `DataFeed.SIP` (Algo Trader Plus consolidated US
  volume) and `Adjustment.ALL` (split + dividend adjusted) by default, cached under
  `research/strategies/mtf_rsi_pullback/data/`.
- **4-Hour Bar Alignment:** Alpaca timestamps mark the *start* of each bar.
  `trim_incomplete_bars()` automatically excludes the latest bar if
  `now < bar_start + 4h`, preventing indicator evaluation on a half-formed bar.
  Run `--mode check-alignment` to inspect exact UTC and US/Eastern boundaries
  before scheduling a cron job.
- **Zero-Lookahead Daily Alignment:** Each Daily bar on ET date `D` is treated as
  available only at `16:00 ET` on `D`. Each 4H bar closing at `t + 4h` receives
  the latest Daily bar available at or before `t + 4h`.

## Execution Safety & Practical Caveats

- **Limit-Only Bracket Entries:** `MTFBracketExecutor` uses `LimitOrderRequest`
  with `OrderClass.BRACKET` (marketable-limit entry priced via
  `LIMIT_OFFSET_BPS`), `StopLossRequest` at `2.0 × ATR(14)` below entry, and
  `TakeProfitRequest` at `4.0 × ATR(14)` (or `take_profit_pct`) above entry.
- **Regular Hours Guard:** Alpaca bracket orders are only supported during regular
  market hours (`9:30 AM – 4:00 PM ET`). When the market is closed, entries are
  logged as `deferred` instead of submitting an order that would be rejected.
- **Portfolio Exposure Cap:** `max_concurrent_positions` (default `5`) counts both
  open positions and resting open BUY orders so correlated pullbacks cannot
  over-allocate the account.
- **Order Journal & Idempotency:** Every submission uses a deterministic
  `client_order_id` keyed by `(prefix, symbol, side, 4H bar timestamp)` and is
  recorded in `research/strategies/mtf_rsi_pullback/logs/orders.jsonl`.

## CLI Usage

```bash
# 1. Inspect 4-Hour bar close timestamps (UTC & ET) before scheduling cron
python -m research.strategies.mtf_rsi_pullback.cli --mode check-alignment --symbols SPY QQQ

# 2. Scan the 50-ticker SIP universe for Daily Trend + 4H RSI bounces
python -m research.strategies.mtf_rsi_pullback.cli --mode scan

# 3. Run lookahead-free 4H/Daily portfolio backtest (next-bar open + slippage)
python -m research.strategies.mtf_rsi_pullback.cli --mode backtest --use-cache

# 4. Run OOS split + slippage sweep + SPY benchmark evidence report
python -m research.strategies.mtf_rsi_pullback.cli --mode evidence --use-cache

# 5. Execute paper limit-bracket entries & RSI exits (enforces all safety caps)
python -m research.strategies.mtf_rsi_pullback.cli --mode paper --dollars 1000
```
