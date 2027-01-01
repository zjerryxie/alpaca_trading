"""Randomized 3-month-window validation split for the MOC stop experiment.

This is a research prototype for process learning. It uses the close-based MOC
variant from ``ewma_stop_loss_moc`` and the same per-ETF candidate grid. For
each symbol:

1. Build the pool of monthly-start 3-month sleeves from ``start`` through
   ``validation_end`` (for 2025-01-01 to 2026-09-30 this is 19 overlapping
   windows).
2. Repeat ``rounds`` times (default 19, one per window): randomly draw one
   validation window without replacement, calibrate on the remaining windows,
   select the candidate with the highest mean calibration return, and evaluate
   it on the held-out window.
3. Select a model for the fixed OOS window using the candidate's mean
   validation excess return across the rounds where it was selected.

The validation windows are from the same sample period as calibration, so this
is an in-sample randomized holdout diagnostic, not a formal out-of-time OOS
design. Adjacent 3-month sleeves overlap heavily.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from backtest.buy_with_stop_loss import fetch_alpaca_bars
from research.strategies.ewma_stop_loss_moc import run_universe_moc

DEFAULT_CONFS = (0.95, 0.975, 0.997, 0.999)
DEFAULT_KS = (7, 8, 9, 10, 11)
MOC_BASE: dict[str, Any] = {
    "vol_window": 126,
    "vol_span": 5,
    "holding_months": 3,
    "var_lookback_months": 6,
    "var_horizon_months": 1,
    "var_method": "historical",
}


def build_window_pool(
    symbols: list[str],
    *,
    start_date: str = "2025-01-01",
    validation_end: str = "2026-09-30",
    frames: dict[str, pd.DataFrame] | None = None,
    confs: tuple[float, ...] = DEFAULT_CONFS,
    ks: tuple[int, ...] = DEFAULT_KS,
) -> tuple[pd.DataFrame, list[str]]:
    """Precompute all candidate results for all 3-month windows."""
    if frames is None:
        frames, _ = fetch_alpaca_bars(
            symbols,
            start_date,
            validation_end,
            warmup_days=425,
            save_parquet=False,
        )
    parts: list[pd.DataFrame] = []
    skipped: list[str] = []
    for conf in confs:
        for k in ks:
            df, skip = run_universe_moc(
                symbols,
                start_date=start_date,
                end_date=validation_end,
                frames=frames,
                var_confidence=conf,
                **{**MOC_BASE, "k": float(k)},
            )
            if df.empty:
                skipped.extend(skip)
                continue
            df = df.copy()
            df["var_conf"] = conf
            df["k"] = k
            parts.append(df)
    if not parts:
        return pd.DataFrame(), skipped
    return pd.concat(parts, ignore_index=True), skipped


def randomized_validation(
    pool: pd.DataFrame,
    *,
    n_rounds: int = 19,
    seed: int = 20261230,
    min_windows: int = 19,
    confs: tuple[float, ...] = DEFAULT_CONFS,
    replace: bool = False,
) -> pd.DataFrame:
    """Run repeated random validation-window selection per symbol."""
    if pool.empty:
        return pd.DataFrame()
    counts = (
        pool[pool["var_conf"] == confs[0]]
        .groupby("symbol")["period"]
        .nunique()
        .sort_index()
    )
    eligible = counts[counts >= min_windows].index.tolist()
    rng = np.random.default_rng(seed)
    rows: list[dict[str, Any]] = []
    for sym in eligible:
        sp = pool[pool["symbol"] == sym]
        periods = sorted(sp["period"].unique())
        if len(periods) < 2:
            continue
        if not replace and n_rounds > len(periods):
            raise ValueError(
                f"n_rounds={n_rounds} exceeds {len(periods)} available windows "
                f"for {sym} when replace=False."
            )
        draws = rng.choice(periods, size=n_rounds, replace=replace)
        for round_no, val_period in enumerate(draws, start=1):
            cal = sp[sp["period"] != val_period]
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
            rows.append(
                {
                    "symbol": sym,
                    "round": round_no,
                    "val_period": val_period,
                    "sel_var_conf": float(sel["var_conf"]),
                    "sel_k": int(sel["k"]),
                    "cal_mean_ret": float(sel["total_return_pct"]),
                    "cal_n_windows": int(cal["period"].nunique()),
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


def select_validation_models(rounds: pd.DataFrame) -> pd.DataFrame:
    """Pick each symbol's candidate with best mean validation excess return."""
    if rounds.empty:
        return pd.DataFrame()
    cand = (
        rounds.groupby(["symbol", "sel_var_conf", "sel_k"], as_index=False)
        .agg(
            n_selected=("val_excess_return_pct", "size"),
            val_excess=("val_excess_return_pct", "mean"),
            val_ret=("val_total_return_pct", "mean"),
            val_bh=("val_buy_hold_return_pct", "mean"),
        )
    )
    rows: list[dict[str, Any]] = []
    for sym, group in cand.groupby("symbol"):
        ranked = group.sort_values(
            ["val_excess", "n_selected", "sel_k", "sel_var_conf"],
            ascending=[False, False, True, True],
        )
        top = ranked.iloc[0]
        rows.append(
            {
                "symbol": sym,
                "var_conf": float(top["sel_var_conf"]),
                "k": int(top["sel_k"]),
                "n_selected": int(top["n_selected"]),
                "val_excess": float(top["val_excess"]),
                "val_ret": float(top["val_ret"]),
            }
        )
    return pd.DataFrame(rows).sort_values("symbol").reset_index(drop=True)


def run_selected_oos(
    selected: pd.DataFrame,
    *,
    frames: dict[str, pd.DataFrame],
    oos_start: str = "2026-10-01",
    oos_end: str = "2026-12-29",
    slippage_bps: float = 0.0,
) -> pd.DataFrame:
    """Evaluate validation-selected models on the fixed OOS window."""
    rows: list[dict[str, Any]] = []
    for (conf, k), group in selected.groupby(["var_conf", "k"]):
        df, _ = run_universe_moc(
            group["symbol"].tolist(),
            start_date=oos_start,
            end_date=oos_end,
            frames=frames,
            var_confidence=float(conf),
            **{**MOC_BASE, "k": float(k), "slippage_bps": slippage_bps},
        )
        for r in df.itertuples():
            rows.append(
                {
                    "symbol": r.symbol,
                    "var_conf": float(conf),
                    "k": int(k),
                    "var_budget_pct": r.risk_budget_pct,
                    "total_return_pct": r.total_return_pct,
                    "buy_hold_return_pct": r.buy_hold_return_pct,
                    "excess_return_pct": r.excess_return_pct,
                    "max_drawdown_pct": r.max_drawdown_pct,
                    "buy_hold_mdd_pct": r.buy_hold_mdd_pct,
                    "triggered": r.triggered,
                    "trigger_source": r.trigger_source,
                    "exit_date": r.exit_date,
                }
            )
    return pd.DataFrame(rows).sort_values("symbol").reset_index(drop=True)


def _summarize_rounds(rounds: pd.DataFrame) -> None:
    if rounds.empty:
        print("No validation rounds.")
        return
    ex = rounds["val_excess_return_pct"]
    print(f"\nValidation rounds: {len(rounds)} across {rounds.symbol.nunique()} symbols")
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
    parser.add_argument("--rounds", type=int, default=19)
    parser.add_argument("--seed", type=int, default=20261230)
    parser.add_argument("--min-windows", type=int, default=19)
    parser.add_argument("--replace", action="store_true")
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
    rounds = randomized_validation(
        pool,
        n_rounds=args.rounds,
        seed=args.seed,
        min_windows=args.min_windows,
        replace=args.replace,
    )
    print(f"Symbols requested: {len(symbols)}; rounds symbols: {rounds.symbol.nunique()}")
    _summarize_rounds(rounds)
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
