# Data

Status: canonical  
Last reviewed: 2026-12-25  
Source files: `core/data.py`, `backtest/runner.py`, `paper_trading/runner.py`, `research/strategies/mtf_rsi_pullback/data.py`, `research/strategies/mtf_rsi_pullback/config.py`

## Root market data

`AlpacaDataDownloader.fetch_bars()` uses Alpaca's historical bars API with:

- feed: `DataFeed.IEX`,
- adjustment: `Adjustment.SPLIT`,
- default timeframe: `1Day`,
- end time held back 16 minutes when not supplied, to avoid requesting a bar
  that may not be published yet.

Supported root timeframes:

```text
1Min, 5Min, 15Min, 1Hour, 1Day
```

Symbols are uppercased and deduplicated. Missing symbols are skipped. Alpaca
API errors are wrapped in `RuntimeError`.

## Root Parquet cache

`backtest.runner.load_or_fetch_bars()` first looks for:

```text
data/{SYMBOL}_{timeframe}.parquet
```

If present it reads that file. If absent it fetches from Alpaca and returns the
frame. `downloader.fetch_bars()` also writes this cache by default when
`save_parquet=True`.

In `paper_trading/`, runners refresh bars with `save_parquet=False` so the
decision uses fresh closed data. `strategy_1` paper mode accepts `--use-cache`
for rehearsal only; its cache defaults to `data/strategy_1/{SYMBOL}_1Day.parquet`.

Cache/data files are gitignored. Do not commit them.

## Profile market data

The experimental profile uses `SIPDataClient` with its own configuration:

| Setting | Default | Meaning |
|---|---|---|
| `feed` | `sip` | `sip`, `iex`, or `delayed_sip` |
| `adjustment` | `all` | `all`, `split`, `dividend`, or `raw` |
| `daily_lookback_days` | `365` | Daily history window |
| `four_hr_lookback_days` | `60` | 4-hour history window |
| `drop_incomplete_bar` | `true` | Drop forming 4H bar |

SIP consolidated data and split/dividend adjustment may require the appropriate
Alpaca subscription. `iex` is the fallback for free-tier data and is held back
16 minutes when no explicit end time is supplied.

Supported profile timeframes add `4Hour` to the root set:

```text
1Min, 5Min, 15Min, 1Hour, 4Hour, 1Day
```

## Profile cache isolation

Profile bars live under:

```text
research/strategies/mtf_rsi_pullback/data/{SYMBOL}_{timeframe}_{feed}_{adjustment}.parquet
```

Example:

```text
research/strategies/mtf_rsi_pullback/data/SPY_4Hour_sip_all.parquet
```

The profile journal is isolated at:

```text
research/strategies/mtf_rsi_pullback/logs/orders.jsonl
```

These paths are ignored by the current `.gitignore` changes.

## Incomplete 4-hour bars

Alpaca bar timestamps represent the **bar start**. A 4H bar stamped `13:00Z`
covers `[13:00Z, 17:00Z)` and is not complete until `17:00Z`.

`trim_incomplete_bars()` drops the last bar when `now < last_start + 4 hours`.
`inspect_4h_alignment()` reports UTC/Eastern hours and whether the latest bar is
closed. Use the profile CLI mode `check-alignment` before trusting a scan.

## Daily-to-4H alignment

`align_daily_trend_to_4h()` avoids lookahead:

- A daily bar for ET date `D` becomes known at 16:00 ET on `D`.
- A 4H bar starting at `t` closes at `t + 4h`.
- The 4H bar receives the most recent daily bar whose 16:00 ET availability time
  is less than or equal to the 4H close.

This prevents a still-forming daily bar from influencing an earlier 4H signal.

## Related

- [Architecture](architecture.md)
- [Strategies](strategies.md)
- [MTF RSI Pullback profile](profiles/mtf-rsi-pullback.md)
- [Troubleshooting](troubleshooting.md)
