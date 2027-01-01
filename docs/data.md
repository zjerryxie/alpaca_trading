# Data

Status: canonical  
Last reviewed: 2027-01-01  
Source files: `core/data.py`, `backtest/runner.py`, `paper_trading/runner.py`, `research/strategies/mtf_rsi_pullback/data.py`, `research/strategies/mtf_rsi_pullback/config.py`, `governance/data/policy.json`, `governance/data_policy.py`

## Data policy lifecycle

Repository-wide data governance is defined in
[`governance/data-policy.md`](../governance/data-policy.md) with the
machine-readable catalogue [`governance/data/policy.json`](../governance/data/policy.json).
Every dataset used by research, backtest, paper trading or reporting follows:

```text
collection (data source)
  → cleaning
  → normalization
  → split
      ├── calibration data
      ├── validation data
      └── out-of-sample data
  → data-usage assignment (partition → stage / reuse / gate)
  → backup
  → storage (MySQL, local Parquet cache, ...)
```

Key rules:

- **Collection** uses approved sources (Alpaca IEX default; SIP/delayed SIP only
  with confirmed entitlement; external macro/event vendors require approval) and
  records a source manifest with provider, feed, adjustment, timeframe, UTC
  window, retrieval time and row counts.
- **Cleaning** validates schema/timestamps/OHLCV, drops forming bars explicitly
  and records row-count changes/rejections; it must be re-runnable from the raw
  snapshot.
- **Normalization** standardizes UTC timestamps, ordering, symbols, columns and
  schema version; shared symbol scope stays in `core/universes/`.
- **Split** is chronological and pre-registered: calibration for fitting/IS
  diagnostics, validation for pre-registered model selection/early stopping, and
  out-of-sample for one final frozen evaluation. Partitions are disjoint and
  recorded in a split manifest before fitting. This differs from non-financial
  image/text data where random splits are reasonable: financial markets are one
  non-stationary, serially dependent path, so random splits leak future
  information and reused test sets become validation sets. The current
  `split_oos()` helper is two-way and remains legacy-compatible; new formal
  designs must include the validation partition or a documented nested
  walk-forward equivalent, with purge/embargo gaps where horizons overlap.
- **Data-usage assignment** binds each partition to allowed stages and gates:
  - `calibration_fit` → research/backtest 2A parameter fitting (repeatable
    within pre-registered trials; not Gate 2 evidence);
  - `validation_selection` → one pre-registered model-selection pass per design,
    never parameter fitting; freeze the design after use (not Gate 2 evidence);
  - `out_of_sample_final` → one frozen backtest after full design freeze;
    single-use Gate 2 evidence only;
  - `forward_paper` → new forward data for paper execution/parity/risk (Gate 3);
  - `live_production` → small-capital live incubation and Gate 5 production monitoring.
  Out-of-sample success does not approve product deployment directly; Gate 3,
  Gate 4 and Gate 5 still apply. See
  [Data policy](../governance/data-policy.md)
  and [Decision 0012](decisions/0012-data-usage-assignments.md).
- **Backup** preserves raw snapshots and split manifests outside the working
  cache with checksums and restore verification.
- **Storage** records the target and role: local Parquet cache (`data/...`,
  gitignored) is a derived working cache; MySQL `zxie24$redwood` `alpaca_*`
  tables are the implemented reporting mirror only; future MySQL market-data/
  factor tables require approval and are not implemented yet.

Validate and inspect the policy:

```bash
python -m governance.data_policy validate
python -m governance.data_policy list
python -m governance.data_policy assignments
python -m governance.data_policy show collection
python -m governance.data_policy show out_of_sample
python -m governance.data_policy show out_of_sample_final
```

This policy governs data lineage and evidence integrity. It does not change
broker safety, limit-only orders, dollar caps or stage gates.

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

- [Data policy](../governance/data-policy.md)
- [Data policy catalogue](../governance/data/policy.json)
- [Architecture](architecture.md)
- [Strategies](strategies.md)
- [MTF RSI Pullback profile](profiles/mtf-rsi-pullback.md)
- [Troubleshooting](troubleshooting.md)
