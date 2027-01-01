"""Purged walk-forward validation for the MOC EWMA stop experiment.

The earlier leave-one-window-out design calibrated on overlapping 3-month
sleeves that still contained most of the held-out valuation path. This module
replaces that split with an expanding purged walk-forward design:

- windows are monthly-start 3-month sleeves;
- for each validation window, calibration uses only earlier sleeves whose
  three-month holding period ended at least ``purge_months`` full calendar
  months before the validation window starts;
- calibration applies the same per-ETF candidate selection rule, and the fixed
  OOS window is evaluated after the model is selected from validation folds.

The purge gap prevents any daily bar overlap between calibration and validation
sleeves. It does not turn 2026 into pristine Gate-2 evidence; the fixed OOS
window remains exploratory because it has already been inspected.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pandas as pd

from backtest.buy_with_stop_loss import fetch_alpaca_bars
from research.strategies.ewma_stop_loss_moc_random_split import (
    DEFAULT_CONFS,
    build_window_pool,
    run_selected_oos,
    select_validation_models,
)


def purged_walk_forward(
    pool: pd.DataFrame,
    *,
    min_cal_windows: int = 6,
    purge_months: int = 3,
    min_windows: int = 19,
    confs: tuple[float, ...] = DEFAULT_CONFS,
) -> pd.DataFrame:
    """Run expanding walk-forward folds with a full purge gap."""
    if pool.empty:
        return pd.DataFrame()
    counts = (
        pool[pool["var_conf"] == confs[0]]
        .groupby("symbol")["period"]
        .nunique()
        .sort_index()
    )
    eligible = counts[counts >= min_windows].index.tolist()
    rows: list[dict[str, Any]] = []
    for sym in eligible:
        sp = pool[pool["symbol"] == sym]
        periods = sorted(sp["period"].unique())
        end_by_period = (
            sp.drop_duplicates("period")
            .set_index("period")["end_period"]
            .to_dict()
        )
        for val_period in periods:
            val_p = pd.Period(val_period, freq="M")
            cal_periods: list[str] = []
            for period in periods:
                if period == val_period:
                    continue
                end_p = pd.Period(end_by_period[period], freq="M")
                # Full calendar months between the end of the cal sleeve and
                # the start of the val sleeve must be at least purge_months.
                if (val_p - end_p).n - 1 >= purge_months:
                    cal_periods.append(period)
            if len(cal_periods) < min_cal_windows:
                continue
            cal = sp[sp["period"].isin(cal_periods)]
            cal_mean = (
                cal.groupby(["var_conf", "k"], as_index=False)["total_return_pct"]
                .mean()
                .sort_values(
                    ["total_return_pct", "k", "var_conf"],
                    ascending=[False, True, True],
                )
            )
            sel = cal_mean.iloc[0]
            val = sp[
                (sp["period"] == val_period)
                & (sp["var_conf"] == sel["var_conf"])
                & (sp["k"] == sel["k"])
            ].iloc[0]
            last_cal_end = max(
                (pd.Period(end_by_period[p], freq="M") for p in cal_periods),
                key=lambda p: p.ordinal,
            )
            gap_months = (val_p - last_cal_end).n - 1
            rows.append(
                {
                    "symbol": sym,
                    "fold": f"{val_period}",
                    "val_period": val_period,
                    "sel_var_conf": float(sel["var_conf"]),
                    "sel_k": int(sel["k"]),
                    "cal_mean_ret": float(sel["total_return_pct"]),
                    "cal_n_windows": len(cal_periods),
                    "last_cal_period": max(cal_periods),
                    "last_cal_end_period": str(last_cal_end),
                    "purge_gap_months": int(gap_months),
                    "val_total_return_pct": float(val["total_return_pct"]),
                    "val_buy_hold_return_pct": float(val["buy_hold_return_pct"]),
                    "val_excess_return_pct": float(val["excess_return_pct"]),
                    "val_mdd": float(val["max_drawdown_pct"]),
                    "val_bh_mdd": float(val["buy_hold_mdd_pct"]),
                    "triggered": bool(val["triggered"]),
                    "trigger_source": (
                        val["trigger_source"]
                        if pd.notna(val["trigger_source"])
                        else None
                    ),
                    "val_gate": float(val["risk_budget_pct"]),
                }
            )
    return pd.DataFrame(rows)


def _summarize(rounds: pd.DataFrame) -> None:
    if rounds.empty:
        print("No purged walk-forward folds.")
        return
    ex = rounds["val_excess_return_pct"]
    print(
        f"Folds: {len(rounds)} observations across "
        f"{rounds.symbol.nunique()} symbols; validation periods="
        f"{sorted(rounds.val_period.unique())}"
    )
    print(
        f"Calibration windows min/max: {rounds.cal_n_windows.min()}/"
        f"{rounds.cal_n_windows.max()}; purge gap months min="
        f"{rounds.purge_gap_months.min()}"
    )
    print(
        f"  stop={rounds.val_total_return_pct.mean():+.3f}% "
        f"B&H={rounds.val_buy_hold_return_pct.mean():+.3f}% "
        f"excess={ex.mean():+.3f}pp"
    )
    print(
        f"  beat/tie/lose={int((ex > 0.01).sum())}/"
        f"{int((ex.abs() <= 0.01).sum())}/{int((ex < -0.01).sum())} "
        f"triggers={rounds.triggered.mean() * 100:.1f}% "
        f"sources={rounds[rounds.triggered].trigger_source.value_counts().to_dict()}"
    )
    print(
        f"  mean MDD stop={rounds.val_mdd.mean():.2f}% "
        f"B&H={rounds.val_bh_mdd.mean():.2f}%"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--universe", default="core/universes/ETF_universe.json")
    parser.add_argument("--symbols", default="")
    parser.add_argument("--start", default="2025-01-01")
    parser.add_argument("--validation-end", default="2026-09-30")
    parser.add_argument("--oos-start", default="2026-10-01")
    parser.add_argument("--oos-end", default="2026-12-29")
    parser.add_argument("--min-cal-windows", type=int, default=6)
    parser.add_argument("--purge-months", type=int, default=3)
    parser.add_argument("--min-windows", type=int, default=19)
    parser.add_argument("--slippage-bps", type=float, default=0.0)
    parser.add_argument("--output-prefix", default="")
    args = parser.parse_args()

    if args.symbols:
        symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    else:
        symbols = list(json.loads(Path(args.universe).read_text())["symbols"])
    frames, _ = fetch_alpaca_bars(
        symbols,
        args.start,
        args.oos_end,
        warmup_days=425,
        save_parquet=False,
    )
    pool, _ = build_window_pool(
        symbols,
        start_date=args.start,
        validation_end=args.validation_end,
        frames=frames,
    )
    rounds = purged_walk_forward(
        pool,
        min_cal_windows=args.min_cal_windows,
        purge_months=args.purge_months,
        min_windows=args.min_windows,
    )
    _summarize(rounds)
    selected = select_validation_models(rounds)
    print("\nSelected models for OOS:")
    if not selected.empty:
        print(
            selected.groupby(["var_conf", "k"])
            .size()
            .rename("symbols")
            .to_string()
        )
    oos = run_selected_oos(
        selected,
        frames=frames,
        oos_start=args.oos_start,
        oos_end=args.oos_end,
        slippage_bps=args.slippage_bps,
    )
    if not oos.empty:
        ex = oos["excess_return_pct"]
        print(f"\nOOS {args.oos_start}..{args.oos_end}: symbols={len(oos)}")
        print(
            f"  stop={oos.total_return_pct.mean():+.3f}% "
            f"B&H={oos.buy_hold_return_pct.mean():+.3f}% "
            f"excess={ex.mean():+.3f}pp"
        )
        print(
            f"  beat/tie/lose={int((ex > 0.01).sum())}/"
            f"{int((ex.abs() <= 0.01).sum())}/{int((ex < -0.01).sum())} "
            f"triggers={oos.triggered.mean() * 100:.1f}% "
            f"sources={oos[oos.triggered].trigger_source.value_counts().to_dict()}"
        )
        print(
            f"  mean MDD stop={oos.max_drawdown_pct.mean():.2f}% "
            f"B&H={oos.buy_hold_mdd_pct.mean():.2f}%"
        )
    if args.output_prefix:
        prefix = Path(args.output_prefix)
        rounds.to_csv(prefix.with_name(prefix.name + "_rounds.csv"), index=False)
        selected.to_csv(prefix.with_name(prefix.name + "_selected.csv"), index=False)
        oos.to_csv(prefix.with_name(prefix.name + "_oos.csv"), index=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
