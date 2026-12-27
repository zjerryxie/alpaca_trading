# MTF RSI Pullback Profile

Status: experimental; untracked in git at scaffold time  
Last reviewed: 2026-12-26  
Source files: `research/strategies/mtf_rsi_pullback/`

## Summary

This profile isolates a specific strategy from the root SMA/momentum stack:

> Daily uptrend filter + 4-hour RSI pullback entry + ATR brackets + RSI exit.

It has its own config, data client, strategy, backtest, executor, CLI, cache and
journal. It reuses the root `AlpacaBroker` for the paper gate, caps, limit order
submission and reconciliation.

Because it is an experimental untracked area, treat it as research code. Do not
promote it to a paper record or client claim without a frozen parameter set and
clean evidence.

## Frozen defaults

From `research/strategies/mtf_rsi_pullback/config.py`:

| Setting | Default |
|---|---:|
| Universe | `ETF_universe` (shared 32-ETF default) |
| Legacy research universe | 50 liquid US ETFs/large caps via `--universe legacy` |
| Starter universe | 9 symbols via `--universe starter` |
| Feed | `sip` |
| Adjustment | `all` |
| Daily lookback | 365 days |
| 4H lookback | 60 days |
| Daily SMA | 200 |
| Daily EMA | 50 |
| RSI period | 14 |
| RSI entry | 35.0 |
| RSI exit | 68.0 |
| ATR period | 14 |
| ATR stop | 2.0x |
| ATR take profit | 4.0x |
| Max concurrent positions | 5 |
| Cash buffer | 0.10 |
| Drop incomplete 4H bar | true |
| Regular-hours brackets only | true |
| Benchmark | SPY |
| OOS ratio | 0.30 |
| Slippage | 5 bps |

## Strategy rule

`MTFRSIPullbackStrategy`:

1. Daily trend is OK when `close > SMA200` and `EMA50 > SMA200`.
2. Daily bars are aligned to 4H bars without lookahead: a daily bar is known at
   16:00 ET on its date.
3. Entry fires when trend is OK and 4H RSI crosses up through 35.
4. Exit fires when 4H RSI crosses up through 68.
5. ATR levels are attached to each signal for stop-loss and take-profit.

`TradeSignal` carries symbol, timestamp, signal, close, RSI, previous RSI, ATR,
daily close/SMA/EMA, trend flag, stop/take-profit prices and a human-readable
reason.

## Data layer

`SIPDataClient`:

- supports `sip`, `iex`, `delayed_sip`,
- supports `all`, `split`, `dividend`, `raw` adjustments,
- chunks requests in batches of 50 symbols,
- writes profile-local Parquet files,
- drops forming 4H bars by default,
- exposes `check-alignment` inspection.

SIP and `Adjustment.ALL` may require an Alpaca data subscription. Use `iex` if
needed, and remember the 16-minute holdback for IEX.

## Backtest and evidence

`MTFBacktestEngine`:

- next-bar-open fills,
- stop-loss checked before take-profit inside a bar,
- gap-down stops fill at open,
- optional trailing ATR stop,
- max concurrent positions,
- cash buffer for slot sizing,
- trade records with exit reasons,
- win rate and profit factor.

`run_mtf_evidence()` keeps pre-split daily bars for indicator warmup but starts
OOS equity accounting at the split timestamp. It also runs the slippage sweep
with fixed parameters.

## Execution

`MTFBracketExecutor`:

1. Processes RSI exits first, then entries.
2. For exits, cancels open legs and submits a marketable limit SELL.
3. For entries, skips symbols already held or with open BUY orders.
4. Enforces `max_concurrent_positions`.
5. Defers brackets when the market is closed.
6. Sizes from `order_dollars` and latest price.
7. Rechecks root dollar caps and fails closed.
8. Builds bracket stop/take-profit levels anchored to the entry limit.
9. Uses deterministic client IDs:
   `{prefix}-mtf-{symbol}-{b|s}-{YYMMDDHHMM}`, max 48 chars.
10. Uses an isolated journal at
    `research/strategies/mtf_rsi_pullback/logs/orders.jsonl`.
11. Calls `broker.reconcile()` after processing signals.

There are no market orders. Bracket entries and exits use `LimitOrderRequest`.

## CLI modes

```bash
python -m research.strategies.mtf_rsi_pullback.cli --mode check-alignment --symbols SPY QQQ
python -m research.strategies.mtf_rsi_pullback.cli --mode scan --universe starter
python -m research.strategies.mtf_rsi_pullback.cli --mode backtest --use-cache
python -m research.strategies.mtf_rsi_pullback.cli --mode evidence --use-cache
python -m research.strategies.mtf_rsi_pullback.cli --mode paper --dollars 1000
```

Useful flags: `--feed`, `--adjustment`, `--rsi-entry`, `--rsi-exit`,
`--atr-stop`, `--max-positions`, `--dollars`, `--capital`, `--benchmark`,
`--oos-ratio`, `--use-cache`.

## Storage isolation

```text
research/strategies/mtf_rsi_pullback/data/*.parquet
research/strategies/mtf_rsi_pullback/logs/orders.jsonl
```

Both patterns are ignored by the current `.gitignore` changes. Do not commit
them.

## Open cautions

- Package is untracked; commit intentionally once reviewed.
- Parameters must be frozen before OOS reporting.
- SIP/Adjustment.ALL entitlement must be confirmed.
- A scan is not evidence; a backtest is not evidence; a paper record is still
  required.
- The profile must not introduce client data or multi-client state.

## Related

- [Data](../data.md)
- [Strategies](../strategies.md)
- [Backtest and evidence](../backtest-evidence.md)
- [Execution safety](../execution-safety.md)
- [Decision: isolated MTF profile](../decisions/0004-isolated-mtf-profile.md)
