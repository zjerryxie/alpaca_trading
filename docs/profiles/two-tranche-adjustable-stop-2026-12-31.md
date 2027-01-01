# Two-Tranche Adjustable Stop (TECL / TQQQ) — Exploratory Prototype (2026-12-31)

Status: research staging + exploratory backtest only (not Gate-2 evidence, not a track record, not a go-live decision)  
Last reviewed: 2027-01-01  
Source files: `research/strategies/two_tranche_adjustable_stop.py`, `tests/test_two_tranche_adjustable_stop.py`  
Related: `research/ideas/tranched-trailing-stop-call-option.md`, `research/ideas/two-tier-trailing-stop.md`

## Summary

Self-contained, broker-agnostic research prototype for a two-tranche long
position. It exposes `generate_signals()` (`BaseStrategy`) and
`target_weights()` (`PortfolioStrategy`) from `core/contracts.py` and is not
wired into `paper_trading/`, `backtest/` runners, or any broker path.

- **Tranche A:** fixed downside stop plus profit-taker at the shared trigger.
- **Tranche B:** fixed downside stop until the trigger, then permanently
  converts to a trailing stop (default 20%) with the trail measured from the
  running high-water mark.
- **Intrabar rules:** gap-through stops fill at the open with slippage;
  gap-through profit targets fill at the open; if a bar touches both an active
  stop and the trigger, the conservative stop-first rule exits the stopped
  tranche first. A triggered runner can exit on the same bar if the
  post-trigger floor is breached.
- **Sweeps:** `run_parameter_sweep()` grids stop, trigger and trail percentages
  using the same state machine and SMA(10/30) crossover entry rule for
  multi-trade runs.
- **Total return / cash distributions:** triggers still use raw split-adjusted
  OHLC bars (no dividend-adjusted retroactive rescaling of stop levels). Cash
  distributions are credited when a tranche is held across the ex-date open,
  including a tranche stopped by the ex-date gap; positions entered on the
  ex-date itself are not entitled. The 2026 TECL table is:
  2026-06-23 `$0.2093`, 2026-09-22 `$0.2093`, 2026-12-10 `$19.56162` per share.
  The 2026 TQQQ table covers four quarterly regular income distributions:
  2026-03-25 `$0.071616`, 2026-06-24 `$0.171229`, 2026-09-23 `$0.156012`,
  2026-12-23 `$0.194707` per share (total `$0.593564`; no year-end capital gains
  distribution).

## Exact live presets

The presets encode the live share splits, dollar stops, triggers and trailing
floors as percentages relative to reference entry prices ($89.00 TECL, $51.44
TQQQ):

| Symbol | Shares (A / B) | Stops (A / B) | Trigger | Trail | Initial trail floor |
|---|---:|---:|---:|---:|---:|
| TECL | 700 / 553 | $75.00 / $74.50 | $113.14 | 20% | ~$90.51 |
| TQQQ | 1,000 / 1,003 | $42.50 / $42.40 | $65.39 | 20% | ~$52.31 |

The reference entry prices are an explicit backtest assumption used to decode
the live percentage presets for single-lot evaluation; they are not a reported
cost basis.

## Exploratory cached-data results

Cached Parquet bars from `data/` refreshed through 2026-12-31
(`TECL_1Day`: 360 bars, 2025-07-29 to 2026-12-31; `TQQQ_1Day`: 295 bars,
2025-10-29 to 2026-12-31). Slippage is 5 bps on stop/trailing fills per the
preset default. These are in-sample exploratory diagnostics only.

### Single fixed-entry lot (reference entry prices above)

| Symbol | Entry | Tranche A exit | Tranche B exit | Blended return |
|---|---|---:|---:|---:|
| TECL | $89.00 | $113.14 profit target | $124.27 trailing stop | +32.64% |
| TQQQ | $51.44 | $42.48 stop | $42.38 initial stop | -17.52% |

A hypothetical combined fixed-entry live-lot portfolio ($214,551.32 entry
notional) returned +8.55% ($232,906.15 exit value) over the cached periods.
This is a single path, not an OOS result.

### SMA(10/30) crossover multi-trade backtest

| Symbol | Trades | Win rate | Average blended return |
|---|---:|---:|---:|
| TECL | 6 | 33.33% | +1.93% |
| TQQQ | 4 | 25.00% | -2.80% |

The TECL multi-trade return includes the June and September 2026 cash
distributions for trades held across those ex-dates. The TQQQ August entry
includes the September 2026 distribution. The refreshed cache includes the
real 2026-12-10 TECL ex-date gap; the full-cache SMA history has no position
open across that date, so the real December distribution is exercised by the
H2 rolling diagnostic below and by unit tests.

### H2 2026 rolling close-entry diagnostic

For each session close from 2026-06-01 to 2026-12-30 (148 entries), a new lot
enters at that close and the state machine begins on the next session to avoid
entry-day lookahead. Window: 2026-06-01 to 2026-12-31 (149 sessions).

| Symbol | Entries | Avg return | Median | Win rate | Open at end | Entries with distributions |
|---|---:|---:|---:|---:|---:|---:|
| TECL | 148 | -7.54% | -16.02% | 23.65% | 14 | 57 |
| TQQQ | 148 | -12.62% | -17.32% | 13.51% | 22 | 71 |

TECL's average return is -7.54% with cash credits (vs -8.59% excluding them);
TQQQ's is -12.62% (vs -12.75%). Eight TECL entries (2026-11-24 through
2026-12-08) were held across the real 2026-12-10 `$19.56162` distribution;
the raw ex-date gap stopped all of them, and crediting the cash payout moves
their average return to -2.08% from -19.90% excluding distributions. These
rolling entries are an exploratory path diagnostic, not Gate-2 evidence.

### Parameter sweep (36 combinations per symbol)

Best average blended return in the exploratory grid
`stop ∈ {15, 17, 20, 25}%`, `trigger ∈ {15, 20, 27.12}%`,
`trail ∈ {15, 20, 25}%`:

- **TECL:** stop 17% / trigger 20% / trail 15% → +11.32% avg, 5 trades, 60% win rate.
- **TQQQ:** stop 15% / trigger 27.12% / trail 15% → -0.53% avg, 4 trades, 25% win rate.

The grid was evaluated on the same short cached history, so selected cells are
contaminated for selection purposes and must not be promoted or used to claim
performance. Any formal calibration requires a registered design, data-policy
manifests/splits and an untouched OOS window under `governance/validation-gates.md`.

## Governance and stage status

Registered as the sole pipeline in `governance/pipelines/registry.json` after the
2027-01-01 cleanup:

- Pipeline ID `two_tranche_adjustable_stop`, strategy family #1
  `two_tranche_adjustable_stop` (the strategy universe was reset to this single
  family; see decision 0016).
- `current_stage: research`, `lifecycle_status: active`, scope `TECL`/`TQQQ`
  from `ETF_universe`, benchmark `SPY`, allocation policy
  `single_equity_etf_tactical_cash` with a provisional ±5pp band.
- The owner-specified risk framework is two completely separated $50,000
  sleeves (TECL and TQQQ): 99% one-day historical expected shortfall (CVaR)
  from the 504 trading days immediately preceding each test partition's first
  day, fixed at Gate 1; fixed 20% peak-to-trough drawdown cap per sleeve
  ($10,000); 100% gross and 50% single-security exposure caps. The numeric
  expected-shortfall limit remains null pending data-policy lookback backfill
  and split freeze.
- Risk limits and allocation tolerance are **`pending_approval`**; research gate
  is **`not_evaluated`**; backtest/paper/live/live_production are `not_started`.
- The 3x leveraged instrument profile is **`pending_assessment`** and must
  pre-register 2020 COVID crash / 2022 bear stress, gap/stop slippage,
  ex-distribution handling and volatility-decay/financing modeling before Gate
  1/2.
- No orders, paper wiring or broker changes are implied. The explicit
  exploratory metrics above are recorded under research only.

## Verification

```bash
.venv/bin/python -m pytest tests/test_two_tranche_adjustable_stop.py -q
```
