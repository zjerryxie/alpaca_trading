# Buy-with-Stop-Loss Profile (Volatility-Scaled Trailing Stop-Limit)

Status: research staging + exploratory backtest only (not Gate-2 evidence)  
Last reviewed: 2026-12-30  
Pipeline id: `buy_with_stop_loss`  
Source files: `backtest/buy_with_stop_loss.py`, `backtest/cli.py`, `core/universes/Stock_universe.json`, `research/ideas/volatility-trailing-stop-limit.md`  
Design doc: [Volatility-scaled trailing stop-limit](../../research/ideas/volatility-trailing-stop-limit.md)  
Learning run record: [MU 3-month rolling calibration experiment (2026-12-30)](buy-with-stop-loss-mu-calibration-2026-12-30.md)

## Summary

`buy_with_stop_loss` is a long-only risk-management overlay: buy one stock
(`MU` in the current shared scope) and protect it with a sell **stop-limit**
whose stop trails a volatility-scaled high-water mark.

- **Default mode:** `daily_reset=False`, `k=5.0`, 42-day close-to-close
  log-return stdev, accumulated-peak GTC trail with no rotation.
- **Limit offset:** `0.5 * sigma` below the stop.
- **Optional 14-session rotation:** re-anchors the trail to the prior close;
  adds path-dependent re-anchoring luck and is not the default.
- **Optional daily-reset mode:** `daily_reset=True`, `k=3.0`,
  `ATR(14)/prior close`, fresh daily stop (DAY order equivalent).
- **No market orders** and no native Alpaca `trailing_stop`; this first pass is
  backtest-only and never submits orders.
- **Give-back cap** (`max_giveback_from_peak_pct`) is documented as an optional
  default-off enhancement in §11 of the design doc and is **not adopted**.

Formulas (signals use completed bars only; indicators are shifted one bar):

```text
daily_reset=False:
  stop_t  = max(stop_{t-1}, peak_t * (1 - k * sigma_t))
  peak_t  = running max daily high since entry/rotation window start
  limit_t = stop_t * (1 - 0.5 * sigma_t)

daily_reset=True:
  stop_t  = ref_t * (1 - reset_k * ATR_pct_t)
  ref_t   = entry price on day 0, prior close afterwards
  limit_t = stop_t * (1 - 0.5 * ATR_pct_t)
```

## Shared scope and CLI

Symbol scope is the shared universe `Stock_universe`
(`core/universes/Stock_universe.json`, currently `MU`); benchmark is `SPY`.
The CLI validates the single symbol against the shared universe and fails closed
for symbols outside it.

```bash
# Exploratory MU backtest, default design (fetches Alpaca IEX daily bars + 1y warmup)
python -m backtest.cli --mode buy-with-stop-loss \
  --symbol MU --universe Stock_universe \
  --start 2026-07-29 --end 2026-11-09 --capital 100000

# Reuse cached local Parquet bars
python -m backtest.cli --mode buy-with-stop-loss --symbol MU --use-cache

# Overrides
python -m backtest.cli --mode buy-with-stop-loss --symbol MU \
  --entry-at close --k 5 --reset-k 3 --sigma-window 42 --atr-window 14 \
  --limit-offset-sigma 0.5 --rotation-days 14 --slippage-bps 0 \
  --start 2026-07-29 --end 2026-11-09 --capital 100000
```

Reports are written under `reports/backtest/` as Markdown + JSON sidecars unless
`--no-report` is passed.

## Data provenance (exploratory run)

- Provider: **Alpaca**, feed: **IEX**, timeframe: **1Day**, adjustment:
  **SPLIT**, via `core.data.AlpacaDataDownloader.fetch_bars`.
- Request window: 2025-07-29 UTC → 2026-11-10 UTC (365-day warmup plus the
  backtest window), 324 daily bars each for `MU` and `SPY`.
- Storage: derived local Parquet cache `data/MU_1Day.parquet` and
  `data/SPY_1Day.parquet`. The cache is gitignored and is not the only durable
  copy; no formal source/split/assignment manifests are recorded yet.
- Note on prior ad-hoc MU numbers: those used the earlier local
  `data/MU_1Day.parquet` (Alpaca IEX daily bars pulled through the same
  `core/data.py` route), not a live broker call at backtest time. The CLI run
  above re-fetches the same API route and reproduces the numbers.

## Exploratory MU backtest (2026-07-29 close → 2026-11-09)

Buy $100,000 at the **2026-07-29 close of $738.76** (135.362 shares), stop
active from the next session, mark/exit at the 2026-11-09 close. Fill model:
trigger when `low <= stop`; a gap-down open with `limit < open <= stop` fills at
the open; otherwise the limit fills if price trades through it; triggered but
unfilled is reported explicitly. `slippage_bps=0` (exploratory).

| Scenario | Triggered? | Exit | Final equity | Return | Max DD |
|---|---|---|---|---|---:|---:|
| Buy & hold to Nov 9 close ($733.34) | — | — | $99,266.34 | −0.73% | −40.01% (Oct 1 → Nov 5) |
| **No rotation — `daily_reset=False`, 5σ** | **Yes, Oct 13** | **Oct 13 open $934.07** | **$126,437.54** | **+26.44%** | **−14.94%** (Oct 1 → Oct 13) |
| 14-day rotation — `daily_reset=False`, 5σ | Yes, Oct 13 | Oct 13 open $934.07 | $126,437.54 | +26.44% | −14.94% (Oct 1 → Oct 13) |
| `daily_reset=True` — 3×ATR(14) | No | marked at Nov 9 close | $99,266.34 | −0.73% | −40.01% (Oct 1 → Nov 5) |
| SPY buy & hold (benchmark) | — | Nov 9 close | $103,173.10 | +3.17% | −5.86% |

Default no-rotation details:

- Entry σ(42-day) = 6.88% → initial stop = $484.63.
- Peak = **$1,108.57** intraday high on 2026-09-25 (equity peak $148,648).
- Stop ratcheted to **$938.54** (σ = 3.07%, so 5σ = 15.35% = $170.03 below
  peak); limit = $923.47.
- Oct 13 gapped from the Oct 12 close of $989.11 to open **$934.07**, below the
  stop and above the limit → filled at the open (0.48% below stop).
- Give-back from peak: **−15.34% to stop**, **−15.74% to exit**.
- Return **+26.44%** vs buy & hold **−0.73%** (+27.17 pp) and vs SPY **+3.17%**
  (+23.27 pp). Max DD **−14.94%** vs MU buy & hold **−40.01%**.

The peak-to-trough drawdown of the stop-loss strategy is bounded by the stop
distance by construction (equity goes flat after exit); it gives up 5σ from the
peak rather than avoiding the initial 5σ drawdown. The 14-day rotation made no
difference in this window (stop hit Oct 13 before the next rotation on Oct 16).
`daily_reset=True` never triggered and rode the full −40% drawdown.

## Governance and stage status

Previously registered as pipeline `buy_with_stop_loss`, it was removed from
`governance/pipelines/registry.json` and the strategy universe in the
2027-01-01 cleanup (decision 0016). The exploratory code, tests and this profile
remain in staging only; no pipeline registration or gate approval is implied.

Earlier registration recorded `current_stage: research`,
`lifecycle_status: active`, shared scope `Stock_universe` (`MU`), benchmark
`SPY`, with `pending_approval` risk limits and allocation tolerance, and
`not_evaluated` Gate 1. Those registration records are superseded by the
cleanup.

This run is exploratory diagnostics only: not a track record and not Gate-2
evidence. A formal Gate-1/2 path requires approved risk/allocation limits,
recorded data-policy source/cleaning/normalization/split/assignment manifests,
a frozen parameter set and an untouched OOS window.

## Limitations and next steps

- Daily bars cannot resolve intraday stop/limit sequencing; the module uses a
  conservative daily-bar fill model and reports triggered-not-filled cases.
- Cost model is incomplete: commissions/spreads are not modeled and exploratory
  runs use 0 bps slippage. Add realistic costs and a slippage sweep before Gate 2.
- The exploratory window was chosen after seeing the idea; treat it as
  hypothesis illustration, not an unbiased sample. Do not tune parameters on the
  same data used to report a result.
- To advance: record data-policy manifests and assignment IDs, get owner
  approval for risk limits and allocation tolerance, freeze parameters, then run
  formal calibration on IS and a pre-registered untouched OOS test.
