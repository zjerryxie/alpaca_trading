# Strategy 1 run record (XLK, 2026-12-20)

Status: exploratory run record (not a track record, not a client claim)  
Modules: `core/strategy_1_config.py`, `backtest/strategy_1.py`, `paper_trading/strategy_1.py`  
Symbol: `XLK` (benchmark `SPY`)

## Frozen configuration used for validation/paper

| Parameter | Value |
|---|---:|
| fast_window | 10 daily bars |
| slow_window | 63 daily bars |
| window | 2018-01-01 → 2026-12-18 (inclusive end-of-day UTC) |
| oos_ratio | 0.30 |
| walk_forward_folds | 5 |
| slippage_bps | 5 |
| initial_capital | $10,000 |
| max_order_dollar_value (paper cap) | $1,000 |

Parameters were **not changed** after seeing OOS results. The 10/63 rule was the
pre-existing frozen default.

## Data actually used

Fetched/cached via Alpaca IEX daily bars (`--use-cache` for research/validate/evidence):

| Symbol | Bars | Range |
|---|---:|---|
| XLK | 1609 | 2020-07-27 → 2026-12-18 |
| SPY | 1610 | 2018-11-01 → 2026-12-18 |

Note: requested start was 2018-01-01, but free IEX history for XLK/TECL starts
2020-07-27. The OOS tail still covers 2025-01-17 → 2026-12-18.

## Stage 1 — Research (IS only, diagnostic)

Command:

```bash
python -m backtest.cli --mode strategy1-research --symbol XLK --use-cache
```

Grid: fast `5,10,15,20` x slow `40,50,63,100,126` (20 candidates).  
Objective: IS Sharpe (higher is better). Costs: 5 bps.  
IS bars: 1126. OOS bars reserved untouched: 483. Split: 2025-01-17.

Top candidates (IS only):

| Fast | Slow | Sharpe | Return | MaxDD | Trades | vs SPY |
|---:|---:|---:|---:|---:|---:|---:|
| 5 | 50 | 0.64 | +49.39% | -17.85% | 34 | -33.66% |
| 20 | 126 | 0.62 | +49.66% | -26.18% | 11 | -33.38% |
| 5 | 63 | 0.61 | +46.64% | -19.65% | 30 | -36.40% |
| 20 | 100 | 0.60 | +47.24% | -26.27% | 15 | -35.80% |
| 15 | 40 | 0.52 | +39.40% | -22.05% | 28 | -43.64% |
| 5 | 100 | 0.51 | +36.99% | -25.62% | 23 | -46.05% |
| 20 | 40 | 0.45 | +31.76% | -27.46% | 30 | -51.28% |
| 15 | 126 | 0.44 | +30.89% | -27.71% | 13 | -52.15% |
| 10 | 126 | 0.44 | +30.58% | -24.72% | 17 | -52.46% |
| 15 | 100 | 0.44 | +30.57% | -25.82% | 17 | -52.47% |

Selection:

- Best IS candidate: **fast=5, slow=50, Sharpe=0.64**.
- Frozen config: **fast=10, slow=63, Sharpe=0.34**.
- Frozen == best IS candidate: **no**.

Decision: **no parameter change**. The IS winner was not adopted because it was
selected on IS only and would require a separate untouched validation before
use. Adopting it after seeing OOS would contaminate the OOS window.

## Stage 2 — Validation (walk-forward OOS, frozen params)

Command:

```bash
python -m backtest.cli --mode strategy1-validate --symbol XLK --folds 5 --use-cache
```

Frozen params: fast=10, slow=63, 5 bps, $10,000 fresh capital per fold.
OOS tail 30% split into 5 expanding folds (483 bars total). Each fold inherits
LONG/CASH at its split open.

| Fold | OOS window | Bars | Strategy | SPY | vs SPY | Buy&Hold XLK | vs B&H | MaxDD |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | 2025-01-17 → 2025-06-06 | 97 | -3.54% | +0.22% | -3.77% | +1.53% | -5.07% | -9.90% |
| 2 | 2025-06-09 → 2025-10-23 | 96 | +20.83% | +12.03% | +8.81% | +20.83% | +0.00% | -4.22% |
| 3 | 2025-10-24 → 2026-03-16 | 97 | -8.97% | -1.20% | -7.77% | -5.12% | -3.85% | -13.90% |
| 4 | 2026-03-17 → 2026-08-03 | 96 | +17.71% | +12.97% | +4.75% | +27.70% | -9.99% | -11.43% |
| 5 | 2026-08-04 → 2026-12-18 | 97 | -0.86% | -5.68% | +4.82% | -7.77% | +6.91% | -9.72% |

Summary (equal-weight across folds):

- Mean OOS return: **+5.03%** (median -0.86%, worst -8.97%, best +20.83%)
- Mean excess vs SPY: **+1.37%** (folds ahead 3/5)
- Mean excess vs buy-and-hold XLK: **-2.40%** (folds ahead 1/5)

OOS slippage sweep (mean return across folds):

| bps | Mean OOS return |
|---:|---:|
| 0 | +5.19% |
| 5 | +5.03% |
| 10 | +4.88% |
| 25 | +4.41% |

## Stage 2b — Single-split evidence (frozen params)

Command:

```bash
python -m backtest.cli --mode strategy1-evidence --symbol XLK --use-cache
```

Split: 2025-01-17 (IS 1126 bars, OOS 483 bars). OOS inherits CASH at split open.

| Segment | Return | Final equity | Sharpe | MaxDD | Trades | vs SPY | Excess | Alpha (ann.) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| In-sample | +20.97% | $12,097.42 | 0.34 | -23.43% | 28 | +83.04% | -62.07% | -2.83% |
| Out-of-sample | +25.79% | $12,579.00 | 0.74 | -14.58% | 14 | +21.70% | +4.09% | +8.20% |

OOS slippage sweep:

| bps | Return | MaxDD | Trades |
|---:|---:|---:|---:|
| 0 | +26.67% | -14.49% | 14 |
| 5 | +25.79% | -14.58% | 14 |
| 10 | +24.91% | -14.66% | 14 |
| 25 | +22.32% | -14.92% | 14 |

## Stage 3 — Paper execution (Alpaca paper)

Command:

```bash
python -m paper_trading.cli --strategy strategy_1 --symbol XLK --dollars 1000
```

Result:

```text
=== strategy_1 paper execution (XLK, frozen 10/63) ===
  target=0 close=168.30
  action=hold | Target is CASH and no position to sell.
```

Execution details:

- Paper gate: passed (`ALPACA_PAPER=true`, paper credentials present).
- Fresh bars were fetched from Alpaca (not `--use-cache`).
- Latest frozen SMA(10/63) target was **CASH** (`target=0`, latest close 168.30).
- No open XLK position was held, so no sell was needed.
- **No order submitted.** No journal entry created (`logs/strategy_1/orders.jsonl` not created).

## Interpretation (exploratory)

- The frozen 10/63 rule is a defensive trend overlay, not a buy-and-hold
  replacement for XLK in this window.
- Walk-forward is more informative than the single split: the single OOS split
  looked strong (+25.79%, +4.09% vs SPY), but fold-level results were mixed and
  underperformed buy-and-hold XLK on average (-2.40%, ahead in only 1/5 folds).
- Cost sensitivity is mild (5 bps to 25 bps reduces mean fold return from
  +5.03% to +4.41%), but commissions/ETF financing costs are not modeled.
- Research found IS-better candidates (e.g. 5/50), but adopting them would be
  parameter selection on IS without a fresh untouched OOS. That is not done.
- This is **not** evidence of a tradable edge and not a track record. Next
  credible steps: longer/cleaner history, regime-labeled folds, commissions,
  and a paper record over time with reconciliation.
