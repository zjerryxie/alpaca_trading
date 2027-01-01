"""Linear-blend intraday peak-buffer stop-limit prototype.

Simple stop rule:

    width_t = w * k * ATR_EWMA_t + (1 - w) * VaR_99
    stop_t  = peak_t * (1 - width_t)
    limit_t = stop_t * (1 - 0.5 * ATR_EWMA_t)

where ``peak_t`` is the running intraday high since sleeve entry,
``ATR_EWMA_t`` is prior 10-session EWMA ATR% (span=5, shifted one session),
and ``VaR_99`` is the prior 6-month 1-month historical 99% VaR fixed at sleeve
entry.

Calibration grid is deliberately small:
    k = 5, 6, 7, 8, 9, 10
    w = 0, 0.2, 0.4, 0.6, 0.8, 1

No rotation, no re-entry. Daily OHLC stop-limit fill rules match
``ewma_stop_loss.simulate_ewma_month``.

The CLI uses the fixed chronological split from ``validation_protocol``
(calibration -> 3-month embargo -> validation -> 3-month embargo -> OOS).
OOS starts in 2027 and is locked until fresh bars arrive. Exploratory research
only.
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
    compute_prior_var_loss_pct,
)
from research.strategies.validation_protocol import (
    DEFAULT_SPLIT,
    validate_split_protocol,
)

DEFAULT_KS: tuple[float, ...] = (5.0, 6.0, 7.0, 8.0, 9.0, 10.0)
DEFAULT_WS: tuple[float, ...] = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)
VAR_CONF: float = 0.99


def simulate_blend_month(
    bars: pd.DataFrame,
    atr: pd.Series,
    days: list[pd.Timestamp],
    *,
    k: float = 8.0,
    w: float = 0.5,
    var_loss_pct: float = 0.0,
    limit_offset_atr: float = 0.5,
    initial_capital: float = 100_000.0,
    slippage_bps: float = 0.0,
) -> dict[str, Any]:
    """Simulate one monthly sleeve with the linear-blend peak-buffer stop."""
    if w < 0.0:
        raise ValueError("w must be non-negative.")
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
    trigger_width_pct: float | None = None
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
            atr_val = float(atr.at[day]) if pd.notna(atr.at[day]) else float("nan")
            if not np.isfinite(atr_val):
                raise ValueError(
                    f"Insufficient EWMA ATR history on {day.date()}."
                )
            width = w * k * atr_val + (1.0 - w) * var_loss
            stop = peak * (1.0 - width)
            limit = stop * (1.0 - limit_offset_atr * atr_val)
            order_count += 1

            if low <= stop:
                if not triggered:
                    triggered = True
                    trigger_date = day.date().isoformat()
                    trigger_width_pct = width * 100.0
                    if w == 0.0:
                        trigger_source = "var"
                    elif w == 1.0:
                        trigger_source = "atr"
                    else:
                        trigger_source = "blend"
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
        "trigger_width_pct": trigger_width_pct,
        "exit_date": exit_date,
        "exit_reason": exit_reason,
        "order_count": order_count,
        "peak_pct": (peak / entry_price - 1.0) * 100.0,
    }


def build_blend_pool(
    symbols: list[str] | tuple[str, ...],
    *,
    frames: dict[str, pd.DataFrame],
    start_date: str,
    end_date: str,
    ks: tuple[float, ...] = DEFAULT_KS,
    ws: tuple[float, ...] = DEFAULT_WS,
    var_conf: float = VAR_CONF,
    holding_months: int = 3,
    atr_window: int = 10,
    atr_span: int = 5,
    limit_offset_atr: float = 0.5,
    slippage_bps: float = 0.0,
    selected: dict[str, tuple[float, float]] | None = None,
) -> tuple[pd.DataFrame, list[str]]:
    """Build candidate rows for one date partition."""
    rows: list[dict[str, Any]] = []
    skipped: list[str] = []
    max_period = pd.Timestamp(end_date).to_period("M")
    for sym in symbols:
        if sym not in frames:
            skipped.append(f"{sym}: no data")
            continue
        bars = frames[sym]
        atr = compute_prior_ewma_atr_pct(
            bars, window=atr_window, span=atr_span
        )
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
            try:
                var_loss_pct = 100.0 * compute_prior_var_loss_pct(
                    bars,
                    start_days[0],
                    lookback_months=6,
                    horizon_months=1,
                    confidence=var_conf,
                    method="historical",
                )
            except ValueError as exc:
                skipped.append(f"{sym} {period}: {exc}")
                continue
            if selected is not None:
                if sym not in selected:
                    continue
                k_for_sym, w_for_sym = selected[sym]
                ks_for_sym = (k_for_sym,)
                ws_for_sym = (w_for_sym,)
            else:
                ks_for_sym = ks
                ws_for_sym = ws
            for k in ks_for_sym:
                for w in ws_for_sym:
                    try:
                        result = simulate_blend_month(
                            bars,
                            atr,
                            month_days,
                            k=float(k),
                            w=float(w),
                            var_loss_pct=var_loss_pct,
                            limit_offset_atr=limit_offset_atr,
                            slippage_bps=slippage_bps,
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
                            "var_conf": float(var_conf),
                            "k": float(k),
                            "w": float(w),
                            "risk_budget_pct": var_loss_pct,
                            **result,
                        }
                    )
    return pd.DataFrame(rows), skipped


def select_candidate(cal_pool: pd.DataFrame) -> pd.DataFrame:
    """Select one (k, w) per symbol by calibration mean total return."""
    if cal_pool.empty:
        return pd.DataFrame()
    g = (
        cal_pool.groupby(["symbol", "k", "w"], as_index=False)
        .agg(
            cal_n=("total_return_pct", "size"),
            cal_mean_ret=("total_return_pct", "mean"),
            cal_bh=("buy_hold_return_pct", "mean"),
            cal_excess=("excess_return_pct", "mean"),
            cal_trig=("triggered", "mean"),
        )
        .sort_values(
            ["symbol", "cal_mean_ret", "k", "w"],
            ascending=[True, False, True, True],
        )
    )
    return g.groupby("symbol", as_index=False).head(1)


def summarize(df: pd.DataFrame, label: str) -> dict[str, Any]:
    if df.empty:
        print(f"{label}: no sleeves")
        return {}
    excess = df["excess_return_pct"]
    pnl_diff = (
        (df["total_return_pct"] - df["buy_hold_return_pct"]) * 100_000.0 / 100.0
    ).sum()
    triggers = int(df["triggered"].sum())
    print(f"\n{label}: sleeves={len(df)}")
    print(
        f"  mean stop={df['total_return_pct'].mean():+.3f}% "
        f"B&H={df['buy_hold_return_pct'].mean():+.3f}% "
        f"excess={excess.mean():+.3f}pp sum P&L diff=${pnl_diff:,.0f}"
    )
    print(
        f"  triggers={triggers}/{len(df)} ({triggers / len(df) * 100:.1f}%) "
        f"sources={df.loc[df['triggered'], 'trigger_source'].value_counts().to_dict()} "
        f"avg orders={df['order_count'].mean():.1f}"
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
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--universe", default="core/universes/Stock_universe.json")
    parser.add_argument("--slippage-bps", type=float, default=0.0)
    parser.add_argument("--output-prefix", default="")
    args = parser.parse_args()

    split = DEFAULT_SPLIT
    errors = validate_split_protocol(split)
    if errors:
        print("Invalid split protocol:")
        for error in errors:
            print(f"  - {error}")
        return 1

    symbols = list(json.loads(Path(args.universe).read_text())["symbols"])
    frames, _ = fetch_alpaca_bars(
        symbols,
        split.train_start,
        "2026-12-29",
        warmup_days=425,
        save_parquet=False,
    )
    cal_pool, skipped = build_blend_pool(
        symbols,
        frames=frames,
        start_date=split.train_start,
        end_date=split.train_end,
        slippage_bps=args.slippage_bps,
    )
    selected = select_candidate(cal_pool)
    selected_map = {
        row.symbol: (float(row.k), float(row.w))
        for row in selected.itertuples()
    }
    cal_selected = cal_pool.merge(
        selected[["symbol", "k", "w"]],
        on=["symbol", "k", "w"],
        how="inner",
    )
    val, _ = build_blend_pool(
        symbols,
        frames=frames,
        start_date=split.validation_start,
        end_date=split.validation_end,
        selected=selected_map,
        slippage_bps=args.slippage_bps,
    )
    oos, _ = build_blend_pool(
        symbols,
        frames=frames,
        start_date=split.oos_start,
        end_date=split.oos_end,
        selected=selected_map,
        slippage_bps=args.slippage_bps,
    )

    print(
        f"Split: {split.name} (train {split.train_start}..{split.train_end}, "
        f"validation {split.validation_start}..{split.validation_end}, "
        f"OOS {split.oos_start}..{split.oos_end}, "
        f"embargo={split.embargo_months}m)"
    )
    print(
        f"Linear-blend intraday stop: var_conf={VAR_CONF:.1%}, "
        f"k={list(DEFAULT_KS)}, w={list(DEFAULT_WS)}, "
        f"slippage={args.slippage_bps} bps, skipped rows={len(skipped)}"
    )
    print("\nSelected candidates:")
    print(selected.to_string(index=False))
    summarize(cal_selected, "CALIBRATION (selected)")
    summarize(val, "VALIDATION")
    if oos.empty:
        print(
            "\nOOS: locked/unavailable — no bars in "
            f"{split.oos_start}..{split.oos_end} yet; freeze the design first."
        )
    else:
        summarize(oos, "OOS")
    print("\nDetailed partition rows:")
    for name, df in (("cal", cal_selected), ("val", val), ("oos", oos)):
        cols = [
            "symbol",
            "period",
            "k",
            "w",
            "risk_budget_pct",
            "total_return_pct",
            "buy_hold_return_pct",
            "excess_return_pct",
            "max_drawdown_pct",
            "buy_hold_mdd_pct",
            "triggered",
            "trigger_date",
            "trigger_source",
            "trigger_width_pct",
            "exit_date",
            "exit_reason",
        ]
        print(f"\n{name}:")
        if df.empty:
            print("(empty)")
        else:
            print(df[[c for c in cols if c in df.columns]].to_string(index=False))

    if args.output_prefix:
        prefix = Path(args.output_prefix)
        selected.to_csv(prefix.with_name(prefix.name + "_selected.csv"), index=False)
        cal_selected.to_csv(
            prefix.with_name(prefix.name + "_calibration.csv"), index=False
        )
        val.to_csv(prefix.with_name(prefix.name + "_validation.csv"), index=False)
        oos.to_csv(prefix.with_name(prefix.name + "_oos.csv"), index=False)
        cal_pool.to_csv(prefix.with_name(prefix.name + "_pool.csv"), index=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
