"""Simple intraday peak-buffer stop-limit prototype.

New rule for exploratory intraday testing:

    stop_t = peak_t * (1 - max(k * sigma_t, VaR_loss))

where ``peak_t`` is the running intraday high since sleeve entry, ``sigma_t``
is prior 10-session EWMA close-to-close volatility (span=5, shifted one
session), and ``VaR_loss`` is a prior 6-month 1-month historical VaR fixed at
sleeve entry. VaR is a **minimum trailing width** from the peak, not an
entry-anchored gate.

A daily-resubmitted sell stop-limit is used:
    stop_t  = peak_t * (1 - max(k * sigma_t, VaR_loss))
    limit_t = stop_t * (1 - offset * sigma_t)

Entry is at the first session close; no rotation and no re-entry. Daily OHLC
bars cannot resolve intraday path ordering, so fills use the same conservative
gap/intraday rules as ``ewma_stop_loss.simulate_ewma_month``. Exploratory
research only; not Gate-2 evidence.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from backtest.buy_with_stop_loss import (
    _buy_and_hold,
    fetch_alpaca_bars,
    normalize_daily_bars,
)
from research.strategies.ewma_stop_loss import (
    _max_drawdown,
    compute_prior_ewma_atr_pct,
    compute_prior_ewma_sigma,
    compute_prior_var_loss_pct,
)

DEFAULT_CONFS: tuple[float, ...] = (0.95, 0.975, 0.997, 0.999)
DEFAULT_KS: tuple[float, ...] = (7.0, 8.0, 9.0, 10.0, 11.0)


def simulate_peak_buffer_month(
    bars: pd.DataFrame,
    sigma: pd.Series,
    days: list[pd.Timestamp],
    *,
    k: float = 8.0,
    limit_offset_sigma: float = 0.5,
    initial_capital: float = 100_000.0,
    slippage_bps: float = 0.0,
    var_loss_pct: float = 0.0,
) -> dict[str, Any]:
    """Simulate one monthly sleeve with a peak-buffer stop-limit."""
    data = normalize_daily_bars(bars)
    entry_day = days[0]
    entry_price = float(data.at[entry_day, "close"])
    slippage_rate = slippage_bps / 10_000.0
    entry_fill = entry_price * (1.0 + slippage_rate)
    shares = initial_capital / entry_fill
    var_loss = max(0.0, float(var_loss_pct) / 100.0)

    peak = entry_price
    resting_limit: float | None = None
    holding = True
    triggered = False
    trigger_date: str | None = None
    trigger_source: str | None = None
    exit_date: str | None = None
    exit_raw: float | None = None
    exit_fill: float | None = None
    exit_reason: str | None = None
    order_count = 0
    equity: dict[pd.Timestamp, float] = {}

    for i, day in enumerate(days):
        row = data.loc[day]
        open_ = float(row["open"])
        high = float(row["high"])
        low = float(row["low"])
        close = float(row["close"])

        if i == 0:
            equity[day] = shares * close
            continue

        if holding and resting_limit is not None and exit_raw is None:
            if open_ >= resting_limit:
                exit_raw = open_
                exit_date = day.date().isoformat()
                exit_reason = "resting limit filled at open"
            elif high >= resting_limit:
                exit_raw = resting_limit
                exit_date = day.date().isoformat()
                exit_reason = "resting limit filled intraday"

        if holding and resting_limit is None and exit_raw is None:
            sig = float(sigma.at[day]) if pd.notna(sigma.at[day]) else float("nan")
            if not np.isfinite(sig):
                raise ValueError(
                    f"Insufficient EWMA volatility history on {day.date()}."
                )
            ewma_width = k * sig
            width = max(ewma_width, var_loss)
            trail_width = var_loss > ewma_width
            stop = peak * (1.0 - width)
            limit = stop * (1.0 - limit_offset_sigma * sig)
            order_count += 1

            if low <= stop:
                if not triggered:
                    triggered = True
                    trigger_date = day.date().isoformat()
                    if var_loss > ewma_width:
                        trigger_source = "var_floor"
                    elif ewma_width > var_loss:
                        trigger_source = "ewma_trail"
                    else:
                        trigger_source = "both"
                if open_ <= stop:
                    if open_ <= limit:
                        if high >= limit:
                            exit_raw = limit
                            exit_date = day.date().isoformat()
                            exit_reason = "gap open below limit, rebounded to limit"
                        else:
                            resting_limit = limit
                    else:
                        exit_raw = open_
                        exit_date = day.date().isoformat()
                        exit_reason = "gap through stop, filled at open"
                else:
                    if low <= limit:
                        exit_raw = limit
                        exit_date = day.date().isoformat()
                        exit_reason = "intraday trigger, filled at limit"
                    else:
                        resting_limit = limit

        if holding:
            if exit_raw is not None:
                exit_fill = exit_raw * (1.0 - slippage_rate)
                equity[day] = shares * exit_fill
                holding = False
            else:
                peak = max(peak, high)
                equity[day] = shares * close
        else:
            if exit_fill is None:
                exit_fill = float(exit_raw) * (1.0 - slippage_rate)
            equity[day] = shares * exit_fill

    if exit_raw is None:
        exit_raw = float(data.at[days[-1], "close"])
        exit_date = days[-1].date().isoformat()
        exit_reason = "month-end close"
        exit_fill = exit_raw * (1.0 - slippage_rate)

    final_equity = shares * float(exit_fill)
    total_return_pct = (final_equity / initial_capital - 1.0) * 100.0
    bh_report, _ = _buy_and_hold(
        data,
        days,
        entry_price,
        initial_capital,
        "close",
        slippage_rate,
    )
    return {
        "final_equity": final_equity,
        "total_return_pct": total_return_pct,
        "buy_hold_return_pct": float(bh_report.total_return_pct),
        "excess_return_pct": total_return_pct - float(bh_report.total_return_pct),
        "max_drawdown_pct": _max_drawdown(equity, initial_capital),
        "buy_hold_mdd_pct": float(bh_report.max_drawdown_pct),
        "triggered": triggered,
        "trigger_date": trigger_date,
        "trigger_source": trigger_source,
        "exit_date": exit_date,
        "exit_reason": exit_reason,
        "order_count": order_count,
        "peak_pct": (peak / entry_price - 1.0) * 100.0,
    }


def build_peak_buffer_pool(
    symbols: list[str] | tuple[str, ...],
    *,
    frames: dict[str, pd.DataFrame],
    start_date: str,
    end_date: str,
    confs: tuple[float, ...] = DEFAULT_CONFS,
    ks: tuple[float, ...] = DEFAULT_KS,
    holding_months: int = 3,
    ewma_window: int = 10,
    ewma_span: int = 5,
    indicator: str = "sigma",
    limit_offset_sigma: float = 0.5,
    slippage_bps: float = 0.0,
    selected: dict[str, tuple[float, float]] | None = None,
) -> tuple[pd.DataFrame, list[str]]:
    """Build candidate-pool rows for one date partition."""
    rows: list[dict[str, Any]] = []
    skipped: list[str] = []
    max_period = pd.Timestamp(end_date).to_period("M")
    for sym in symbols:
        if sym not in frames:
            skipped.append(f"{sym}: no data")
            continue
        bars = frames[sym]
        if indicator == "sigma":
            sigma = compute_prior_ewma_sigma(
                bars, window=ewma_window, span=ewma_span
            )
        elif indicator == "atr":
            sigma = compute_prior_ewma_atr_pct(
                bars, window=ewma_window, span=ewma_span
            )
        else:
            raise ValueError(f"Unknown indicator: {indicator}")
        norm = normalize_daily_bars(bars)
        idx = norm.index
        for period in pd.period_range(
            pd.Timestamp(start_date), pd.Timestamp(end_date), freq="M"
        ):
            end_period = period + (holding_months - 1)
            if end_period > max_period:
                continue
            start_days = list(
                idx[(idx.year == period.year) & (idx.month == period.month)]
            )
            end_days = list(
                idx[
                    (idx.year == end_period.year)
                    & (idx.month == end_period.month)
                ]
            )
            if not start_days or not end_days:
                continue
            month_days = list(
                idx[(idx >= start_days[0]) & (idx <= end_days[-1])]
            )
            if len(month_days) < 2:
                continue
            if selected is not None:
                if sym not in selected:
                    continue
                confs_for_sym = (selected[sym][0],)
                ks_for_sym = (selected[sym][1],)
            else:
                confs_for_sym = confs
                ks_for_sym = ks
            for conf in confs_for_sym:
                try:
                    var_loss_pct = 100.0 * compute_prior_var_loss_pct(
                        bars,
                        start_days[0],
                        lookback_months=6,
                        horizon_months=1,
                        confidence=conf,
                        method="historical",
                    )
                except ValueError as exc:
                    skipped.append(f"{sym} {period}: {exc}")
                    continue
                for k in ks_for_sym:
                    try:
                        result = simulate_peak_buffer_month(
                            bars,
                            sigma,
                            month_days,
                            k=float(k),
                            limit_offset_sigma=limit_offset_sigma,
                            slippage_bps=slippage_bps,
                            var_loss_pct=var_loss_pct,
                        )
                    except ValueError as exc:
                        skipped.append(f"{sym} {period}: {exc}")
                        continue
                    rows.append(
                        {
                            "symbol": sym,
                            "period": str(period),
                            "end_period": str(end_period),
                            "sessions": len(month_days),
                            "indicator": indicator,
                            "var_conf": float(conf),
                            "k": float(k),
                            "risk_budget_pct": var_loss_pct,
                            **result,
                        }
                    )
    return pd.DataFrame(rows), skipped


def select_per_symbol(cal_pool: pd.DataFrame) -> pd.DataFrame:
    """Select one (VaR confidence, k) per ETF by calibration mean return."""
    if cal_pool.empty:
        return pd.DataFrame()
    cal_mean = (
        cal_pool.groupby(["symbol", "var_conf", "k"], as_index=False)
        .agg(
            cal_n=("total_return_pct", "size"),
            cal_mean_ret=("total_return_pct", "mean"),
            cal_bh=("buy_hold_return_pct", "mean"),
            cal_excess=("excess_return_pct", "mean"),
            cal_trig=("triggered", "mean"),
        )
        .sort_values(
            ["symbol", "cal_mean_ret", "k", "var_conf"],
            ascending=[True, False, True, True],
        )
    )
    return cal_mean.groupby("symbol", as_index=False).head(1)


def select_global(cal_pool: pd.DataFrame) -> tuple[float, float, dict[str, Any]]:
    """Select one global candidate across all ETF sleeves."""
    if cal_pool.empty:
        raise ValueError("No calibration rows.")
    g = (
        cal_pool.groupby(["var_conf", "k"], as_index=False)
        .agg(
            cal_n=("total_return_pct", "size"),
            cal_mean_ret=("total_return_pct", "mean"),
            cal_bh=("buy_hold_return_pct", "mean"),
            cal_excess=("excess_return_pct", "mean"),
        )
        .sort_values(
            ["cal_mean_ret", "k", "var_conf"],
            ascending=[False, True, True],
        )
    )
    top = g.iloc[0]
    return float(top["var_conf"]), float(top["k"]), top.to_dict()


def summarize_partition(df: pd.DataFrame, label: str) -> dict[str, Any]:
    if df.empty:
        print(f"{label}: no sleeves")
        return {}
    excess = df["excess_return_pct"]
    pnl_diff = (
        (df["total_return_pct"] - df["buy_hold_return_pct"]) * 100_000.0 / 100.0
    ).sum()
    triggers = int(df["triggered"].sum())
    source_counts = df.loc[df["triggered"], "trigger_source"].value_counts().to_dict()
    per = df.groupby("symbol")["excess_return_pct"].mean()
    print(f"\n{label}: sleeves={len(df)} ETFs={df['symbol'].nunique()}")
    print(
        f"  mean stop={df['total_return_pct'].mean():+.3f}% "
        f"B&H={df['buy_hold_return_pct'].mean():+.3f}% "
        f"excess={excess.mean():+.3f}pp sum P&L diff=${pnl_diff:,.0f}"
    )
    print(
        f"  triggers={triggers}/{len(df)} ({triggers / len(df) * 100:.1f}%) "
        f"sources={source_counts} avg orders={df['order_count'].mean():.1f}"
    )
    print(
        f"  ETFs beat/tie/lose={int((per > 0.01).sum())}/"
        f"{int((per.abs() <= 0.01).sum())}/{int((per < -0.01).sum())} "
        f"sleeve beat/tie/lose={int((excess > 0.01).sum())}/"
        f"{int((excess.abs() <= 0.01).sum())}/{int((excess < -0.01).sum())}"
    )
    print(
        f"  mean MDD stop={df['max_drawdown_pct'].mean():.2f}% "
        f"B&H={df['buy_hold_mdd_pct'].mean():.2f}% "
        f"diff={df['max_drawdown_pct'].mean() - df['buy_hold_mdd_pct'].mean():+.2f}pp"
    )
    return {
        "sleeves": len(df),
        "mean_stop": float(df["total_return_pct"].mean()),
        "mean_bh": float(df["buy_hold_return_pct"].mean()),
        "mean_excess": float(excess.mean()),
        "pnl_diff": float(pnl_diff),
        "triggers": triggers,
        "trigger_rate": triggers / len(df),
        "sources": source_counts,
        "etf_beat": int((per > 0.01).sum()),
        "etf_tie": int((per.abs() <= 0.01).sum()),
        "etf_lose": int((per < -0.01).sum()),
        "mean_mdd": float(df["max_drawdown_pct"].mean()),
        "mean_bh_mdd": float(df["buy_hold_mdd_pct"].mean()),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--universe", default="core/universes/ETF_universe.json")
    parser.add_argument("--indicator", choices=("sigma", "atr"), default="sigma")
    parser.add_argument("--slippage-bps", type=float, default=0.0)
    parser.add_argument("--output-prefix", default="")
    args = parser.parse_args()

    symbols = list(json.loads(Path(args.universe).read_text())["symbols"])
    frames, _ = fetch_alpaca_bars(
        symbols,
        "2025-01-01",
        "2026-12-29",
        warmup_days=425,
        save_parquet=False,
    )
    cal_pool, skipped = build_peak_buffer_pool(
        symbols,
        frames=frames,
        start_date="2025-01-01",
        end_date="2026-06-30",
        indicator=args.indicator,
        slippage_bps=args.slippage_bps,
    )
    selected = select_per_symbol(cal_pool)
    selected_map = {
        row.symbol: (float(row.var_conf), float(row.k))
        for row in selected.itertuples()
    }
    cal_selected = cal_pool.merge(
        selected[["symbol", "var_conf", "k"]],
        on=["symbol", "var_conf", "k"],
        how="inner",
    )
    val, _ = build_peak_buffer_pool(
        symbols,
        frames=frames,
        start_date="2026-07-01",
        end_date="2026-09-30",
        indicator=args.indicator,
        selected=selected_map,
        slippage_bps=args.slippage_bps,
    )
    oos, _ = build_peak_buffer_pool(
        symbols,
        frames=frames,
        start_date="2026-10-01",
        end_date="2026-12-29",
        indicator=args.indicator,
        selected=selected_map,
        slippage_bps=args.slippage_bps,
    )
    gconf, gk, _ = select_global(cal_pool)
    global_map = {s: (gconf, gk) for s in symbols}
    cal_g, _ = build_peak_buffer_pool(
        symbols,
        frames=frames,
        start_date="2025-01-01",
        end_date="2026-06-30",
        indicator=args.indicator,
        selected=global_map,
        slippage_bps=args.slippage_bps,
    )
    val_g, _ = build_peak_buffer_pool(
        symbols,
        frames=frames,
        start_date="2026-07-01",
        end_date="2026-09-30",
        indicator=args.indicator,
        selected=global_map,
        slippage_bps=args.slippage_bps,
    )
    oos_g, _ = build_peak_buffer_pool(
        symbols,
        frames=frames,
        start_date="2026-10-01",
        end_date="2026-12-29",
        indicator=args.indicator,
        selected=global_map,
        slippage_bps=args.slippage_bps,
    )

    print(
        f"Peak-buffer intraday stop: indicator={args.indicator}, prior 10d "
        f"EWMA span=5, VaR 1m historical prior 6m, "
        f"slippage={args.slippage_bps} bps, skipped rows={len(skipped)}"
    )
    print(
        f"Selected per-ETF models={len(selected)}; "
        f"global best calibration: VaR {gconf:.1%}, k={gk}"
    )
    summarize_partition(cal_selected, "PER-ETF CALIBRATION (selected)")
    summarize_partition(val, "PER-ETF VALIDATION 2026-07..09")
    summarize_partition(oos, "PER-ETF OOS 2026-10..12")
    summarize_partition(cal_g, "GLOBAL CALIBRATION (selected)")
    summarize_partition(val_g, "GLOBAL VALIDATION 2026-07..09")
    summarize_partition(oos_g, "GLOBAL OOS 2026-10..12")

    if args.output_prefix:
        prefix = Path(args.output_prefix)
        selected.to_csv(prefix.with_name(prefix.name + "_selected.csv"), index=False)
        val.to_csv(prefix.with_name(prefix.name + "_validation.csv"), index=False)
        oos.to_csv(prefix.with_name(prefix.name + "_oos.csv"), index=False)
        oos_g.to_csv(prefix.with_name(prefix.name + "_global_oos.csv"), index=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
