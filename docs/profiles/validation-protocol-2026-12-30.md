# Chronological Validation Protocol (2026-12-30)

Status: exploratory research process (not Gate-2 evidence, not a track record,
not a go-live decision)  
Last reviewed: 2026-12-30  
Source files: `research/strategies/validation_protocol.py`,
`research/strategies/intraday_blend_stop.py`,
`research/strategies/intraday_blend_objective.py`,
`tests/test_validation_protocol.py`,
`tests/test_intraday_blend_objective.py`  
Related: [ETF EWMA-ATR + VaR stop-loss](etf-ewma-atr-var-stop-loss-2026-12-30.md),
[ETF MOC EWMA-Vol + VaR stop-loss](etf-moc-ewma-var-stop-loss-2026-12-30.md)

## Why the earlier split was adjusted

The earlier 2026 experiments used `2025-01 → 2026-06` calibration,
`2026-07 → 2026-09` validation and `2026-10 → 2026-12` OOS. That was not a
clean time-series split for 3-month sleeves:

- there was no purge/embargo gap between partitions, so sleeves near a boundary
  could share price bars across calibration, validation or OOS;
- the validation and OOS windows were touched repeatedly while comparing
  designs, which turns OOS into a second validation set;
- the Q4 2026 window had already been inspected in earlier exploratory work,
  so it is spent as a formal holdout.

The corrected rule is: chronological calibration → embargo → validation →
embargo → OOS. The validation window is fixed once and may be reused inside a
logged loop budget while rules/grids are iterated, but raw parameters are always
fitted on calibration only. OOS is single-use, after the full design is frozen.

## Factory pipeline roles

| Stage | Role | Rule |
|---|---|---|
| **Calibration** | Assembly worker | Fit `(k, w)` and other rule parameters using calibration data only. |
| **Validation** | In-line quality control (inside the loop) | Reuse the fixed validation window to grade each calibration design. Validation never fits raw parameters; failed validation sends the design back to calibration, within the loop budget. |
| **Last-resort continuous search** | Final re-work pass | One continuous `4 < k < 12`, `0 <= w <= 1` calibration after the discrete loop; same validation window. If validation still fails, reject for that security and block OOS. |
| **Out-of-sample (OOS)** | Final pre-shipment audit (outside the loop) | Single use after full design freeze. No feedback into calibration. Pass promotes the frozen design to the next gate; fail rejects it without risking capital. |

In this repository, an OOS pass clears **Gate 2 evidence** and advances to the
paper-trading stage. It does **not** authorize live capital by itself; Gate 3
(forward paper record) and Gate 4 (live promotion) still apply.

## Fixed split for 3-month sleeves

The default split in `validation_protocol.py` is:

| Partition | Start | End | Sleeves (start → end) |
|---|---|---|---|
| Calibration | 2024-05-01 | 2025-11-30 | 17: `2024-05 → 2024-07` … `2025-09 → 2025-11` |
| Embargo | 2025-12 | 2026-02 | 3 calendar months |
| Validation | 2026-03-01 | 2026-09-30 | 5: `2026-03 → 2026-05` … `2026-07 → 2026-09` |
| Embargo | 2026-10 | 2026-12 | 3 calendar months |
| OOS | 2027-01-01 | 2027-12-31 | 10 sleeves, **locked until fresh data arrives** |

The earliest usable calibration sleeve starts `2024-05` because the 1-month
historical VaR uses the prior 6 months of closes from the local data start
(`2023-11-03`). The Q4 2026 window is now the post-validation embargo, not OOS.

## Usage guards

`research/strategies/validation_protocol.py` provides:

- `validate_split_protocol(split)` — checks chronological order and requires at
  least the configured embargo months between the last sleeve end of one
  partition and the first sleeve start of the next;
- `record_validation_trial(...)` — logs each validation-loop iteration; default
  `validation_loop_budget = 3`;
- `record_continuous_fallback(...)` — logs the single last-resort continuous
  search trial after the discrete loop is exhausted, inside
  `4 < k < 12` and `0 <= w <= 1`; candidates outside the bounds are rejected;
- `evaluate_validation_gate(...)` / `record_validation_decision(...)` — apply
  the validation promotion/rejection gate and persist the decision;
- `consume_oos(...)` — records the single permitted OOS evaluation, requires a
  promote decision, and raises on reuse or after rejection.

`DEFAULT_SPLIT` is validated by `python -m research.strategies.validation_protocol`.
The linear-blend MU CLI now uses that split by default.

## Last resort: continuous `k`/`w` and stop rule

After the 3-trial discrete calibration–validation loop is exhausted, one final
continuous-search fallback is allowed:

```text
4 < k < 12
0 <= w <= 1
```

Calibration still selects the candidate using only the 17 calibration sleeves;
the frozen candidate is then tested on the same fixed validation window.

If validation still fails after this last resort, the rule is to **stop**:

- reject the strategy **for that security**;
- record the rejection decision and block OOS / the next stage;
- do not iterate further on the same validation window and do not open OOS.

The default gate treats validation as failed when either:

- it does not beat buy-and-hold (`mean excess <= 0`), or
- it has a negative mean return (`mean return < 0`).

A rejected experiment is marked `next_step_blocked = true` and `consume_oos`
raises. For MU, the 3 discrete trials are logged and the continuous fallback
trial remains available as the last resort.

## Corrected MU linear-blend check

Rule tested (same as before):

```text
stop_t = peak_t × (1 − (w × k × ATR_EWMA_t + (1 − w) × 99% VaR))
```

Grid: `k = [5, 6, 7, 8, 9, 10]`, `w = [0, 0.2, 0.4, 0.6, 0.8, 1]`, prior
10-session EWMA ATR (`span=5`), prior 6-month 1-month historical 99% VaR fixed
at sleeve entry, 3-month sleeves, stop-limit with `0.5 × ATR` offset, no
re-entry, zero slippage.

| Partition | Sleeves | Mean stop | B&H | Excess | MDD stop / B&H | Triggers |
|---|---:|---:|---:|---:|---:|---:|
| Calibration (selected) | 17 | +18.595% | +16.164% | **+2.432 pp** | −20.12% / −25.04% | 5/17 |
| Validation | 5 | +47.548% | +79.244% | **−31.696 pp** | −27.27% / −31.41% | 3/5 |
| OOS | — | — | — | — | — | **locked** |

Calibration selected **`k = 6`, `w = 0.6`**. Unlike the old split (which
selected `k = 9`, `w = 0.8` and never triggered), the fixed chronological
calibration selects an active stop that helps in calibration but cuts validation
return sharply during the 2026 bull run. Because OOS is locked, no final test
claim is possible yet. This is still exploratory, daily-OHLC simulated and zero
slippage.

## Calibration–validation loop on MU (3-trial budget)

Validation is excluded from fitting but reused to grade each calibration
design. Raw parameters are still selected only on the 17 calibration sleeves.

| Trial | Design / search space | Calibration selection | Calibration excess | Validation excess | Validation triggers |
|---:|---|---|---:|---:|---:|
| 1 | `k = 5..10`, `w = 0..1` | `k = 6, w = 0.6` | +2.432 pp | **−31.696 pp** | 3/5 |
| 2 | expanded `k = 5..20`, `w = 0..1` | `k = 6, w = 0.6` (same; still highest calibration mean) | +2.432 pp | **−31.696 pp** | 3/5 |
| 3 | wide-band `k = 10..20`, `w = 0..1` | `k = 14, w = 0.4` | **+0.842 pp** | **+0.002 pp** (tie; no triggers) | 0/5 |

Trial 3 avoids the validation whipsaw because the wide stop never triggers in
validation; it matches buy-and-hold there (`+79.246%` vs `+79.244%`, same MDD)
while adding a small edge in calibration. It is not a meaningful active hedge in
the validation regime.

## Automated calibration-only solver (last-resort fallback)

`research/strategies/intraday_blend_objective.py` adds a pure-Python bounded
Nelder-Mead solver over `4 < k < 12` and `0 <= w <= 1`, initialized at
`k = 8, w = 0.5`. It minimizes only on the 17 calibration sleeves:

```text
opportunity_s     = max(0, R_BH_s − R_stop_s)
drawdown_excess_s = max(0, |DD_stop_s| − |DD_BH_s|)
J(k,w) = 0.6 · mean(opportunity_s)
       + 0.4 · mean(drawdown_excess_s)
       + 0.01 · (((k−9)/4)^2 + ((w−0.5)/0.5)^2)
```

Validation is not part of the optimization. The solver converged in **55
iterations / 98 evaluations** and selected **`k = 8.3595`, `w = 0.3745`**:

| Partition | Mean stop | B&H | Excess | Triggers | Result |
|---|---:|---:|---:|---:|---|
| Calibration (17 sleeves) | +17.218% | +16.164% | **+1.054 pp** | 5/17 | J = 0.4654 |
| Validation (5 sleeves) | +47.327% | +79.244% | **−31.917 pp** | 3/5 | **rejected** |

Under the rejection gate, the strategy is now marked
`reject_for_security` for MU, `next_step_blocked = true`, and the 2027 OOS is
locked. The discrete loop plus the last-resort continuous search were exhausted;
the procedure says do not proceed to OOS for this strategy/security. The trial
log is in `reports/research/validation_state.json`.

## Same enhanced procedure applied to NVDA

NVDA used the same split, 3-month sleeves, stop-limit simulator, grid loop and
automated fallback:

| Trial | Design / search space | Calibration selection | Calibration excess | Validation excess | Validation triggers |
|---:|---|---|---:|---:|---:|
| 1 | `k=5..10`, `w=0..1` | `k=6, w=0.8` | +1.009 pp | **−4.096 pp** | 3/5 |
| 2 | wider `k=8..20`, `w=0..1` | `k=8, w=0.6` | +0.540 pp | **−2.838 pp** | 2/5 |
| 3 | wide band `k=10..20`, `w=0..1` | `k=14, w=0.2` | +0.427 pp | **−3.560 pp** | 3/5 |
| 4 | auto objective Nelder-Mead | `k=8.9994, w=0.5000` (J=0.00086) | +0.430 pp | **−2.282 pp** | 1/5 |

Validation consistently lost to buy-and-hold; the main drag was the 2026-06
sleeve (`−13.01%` vs `−1.59%` B&H) after a 2026-07-07 exit. The automated
objective converged in 23 iterations / 46 evaluations but still failed
validation. NVDA is therefore also `reject_for_security`, `next_step_blocked =
true`, with 2027 OOS locked. The trial log is in
`reports/research/validation_state.json`.
