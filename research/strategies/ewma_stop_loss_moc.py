"""Exploratory EWMA close-based (MOC) stop simulation for ETF sleeves.

This is a separate research prototype from ``ewma_stop_loss`` and does not
change the existing intraday stop-limit simulator. The MOC variant uses:

- a close-to-close EWMA volatility trailing stop over the prior ~6 months,
- a 1-month historical VaR entry gate from the prior 6 months,
- OR logic between the trailing stop and VaR gate,
- an accumulated closing-price peak, and
- a close-based exit proxy (assumes the stop decision and MOC fill occur at
  the official close; no intraday stop-limit or stop-market path).

Because daily OHLC bars do not contain the exchange closing-auction indicative
price or final imbalance feed, the same-day close fill is an optimistic MOC
proxy. It is not a model of the 3:50 p.m. ET MOC order-entry cutoff.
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
    compute_prior_ewma_sigma,
    compute_prior_var_loss_pct,
)


def simulate_ewma_month_moc(
    bars: pd.DataFrame,
    sigma: pd.Series,
    days: list[pd.Timestamp],
    *,
    k: float = 8.0,
    initial_capital: float = 100_000.0,
    slippage_bps: float = 0.0,
    entry_loss_gate_pct: float = 0.0,
) -> dict[str, Any]:
    """Simulate one sleeve with a close-based MOC stop decision.

    The stop is evaluated against the official session close. If
    ``close <= max(peak * (1 - k * sigma), VaR gate)``, the sleeve exits at
    that close (optimistic MOC proxy). ``peak`` is the accumulated maximum of
    closing prices since entry.
    """
    data = normalize_daily_bars(bars)
    entry_day = days[0]
    entry_price = float(data.at[entry_day, "close"])
    slippage_rate = slippage_bps / 10_000.0
    entry_fill = entry_price * (1.0 + slippage_rate)
    shares = initial_capital / entry_fill
    peak = entry_price
    holding = True
    triggered = False
    trigger_date: str | None = None
    trigger_source: str | None = None
    exit_date: str | None = None
    exit_raw: float | None = None
    exit_reason: str | None = None
    equity: dict[pd.Timestamp, float] = {}
    gate_price = entry_price * (1.0 - entry_loss_gate_pct / 100.0)

    for i, day in enumerate(days):
        row = data.loc[day]
        close = float(row["close"])

        if i == 0:
            equity[day] = shares * close
            continue

        if holding:
            sig = float(sigma.at[day]) if pd.notna(sigma.at[day]) else float("nan")
            if not np.isfinite(sig):
                raise ValueError(f"Insufficient EWMA volatility history on {day.date()}.")
            peak = max(peak, close)
            trail_stop = peak * (1.0 - k * sig)
            stop = max(trail_stop, gate_price)
            if close <= stop:
                triggered = True
                trigger_date = day.date().isoformat()
                if gate_price > trail_stop:
                    trigger_source = "var_gate"
                elif trail_stop > gate_price:
                    trigger_source = "ewma_trail"
                else:
                    trigger_source = "both"
                exit_raw = close
                exit_date = day.date().isoformat()
                exit_reason = "MOC close-fill proxy: close at/below stop"
                exit_fill = exit_raw * (1.0 - slippage_rate)
                equity[day] = shares * exit_fill
                holding = False
                continue

        if holding:
            equity[day] = shares * close
        else:
            equity[day] = shares * float(exit_raw) * (1.0 - slippage_rate)

    if exit_raw is None:
        exit_raw = float(data.at[days[-1], "close"])
        exit_date = days[-1].date().isoformat()
        exit_reason = "month-end close"
    final_equity = shares * float(exit_raw) * (1.0 - slippage_rate)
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
        "entry_gate_pct": entry_loss_gate_pct,
        "stop_variant": "ewma_moc",
    }


def run_universe_moc(
    symbols: list[str],
    *,
    start_date: str = "2025-01-01",
    end_date: str = "2026-12-29",
    warmup_days: int = 425,
    k: float = 8.0,
    vol_window: int = 126,
    vol_span: int = 5,
    initial_capital: float = 100_000.0,
    slippage_bps: float = 0.0,
    holding_months: int = 3,
    var_confidence: float = 0.95,
    var_lookback_months: int = 6,
    var_horizon_months: int = 1,
    var_method: str = "historical",
    frames: dict[str, pd.DataFrame] | None = None,
) -> tuple[pd.DataFrame, list[str]]:
    """Run the close-based MOC EWMA stop variant across symbols."""
    if frames is None:
        frames, _ = fetch_alpaca_bars(
            symbols,
            start_date,
            end_date,
            warmup_days=warmup_days,
            save_parquet=False,
        )
    rows: list[dict[str, Any]] = []
    skipped: list[str] = []
    max_period = pd.Timestamp(end_date).to_period("M")
    for sym in symbols:
        if sym not in frames:
            skipped.append(f"{sym}: no data")
            continue
        bars = frames[sym]
        sigma = compute_prior_ewma_sigma(
            bars, window=vol_window, span=vol_span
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
                idx[(idx.year == end_period.year) & (idx.month == end_period.month)]
            )
            if not start_days or not end_days:
                continue
            month_days = list(
                idx[(idx >= start_days[0]) & (idx <= end_days[-1])]
            )
            if len(month_days) < 2:
                continue
            try:
                gate_pct = 100.0 * compute_prior_var_loss_pct(
                    bars,
                    start_days[0],
                    lookback_months=var_lookback_months,
                    horizon_months=var_horizon_months,
                    confidence=var_confidence,
                    method=var_method,
                )
                result = simulate_ewma_month_moc(
                    bars,
                    sigma,
                    month_days,
                    k=k,
                    initial_capital=initial_capital,
                    slippage_bps=slippage_bps,
                    entry_loss_gate_pct=gate_pct,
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
                    "stop_variant": "ewma_moc",
                    "vol_window": vol_window,
                    "vol_span": vol_span,
                    "risk_budget_mode": "var",
                    "risk_budget_pct": gate_pct,
                    "var_confidence": var_confidence,
                    "var_horizon_months": var_horizon_months,
                    "var_lookback_months": var_lookback_months,
                    **result,
                }
            )
    return pd.DataFrame(rows), skipped


def _summarize(df: pd.DataFrame, label: str) -> None:
    if df.empty:
        print(f"{label}: no sleeves")
        return
    ex = df["excess_return_pct"]
    print(f"\n{label}: sleeves={len(df)} ETFs={df.symbol.nunique()}")
    print(
        f"  stop={df.total_return_pct.mean():+.3f}% "
        f"B&H={df.buy_hold_return_pct.mean():+.3f}% "
        f"excess={ex.mean():+.3f}pp"
    )
    print(
        f"  triggers={int(df.triggered.sum())}/{len(df)} "
        f"({df.triggered.mean() * 100:.1f}%) "
        f"sources={df.loc[df.triggered, 'trigger_source'].value_counts().to_dict()}"
    )
    print(
        f"  wins={int((ex > 0.01).sum())} "
        f"ties={int((ex.abs() <= 0.01).sum())} "
        f"losses={int((ex < -0.01).sum())}"
    )
    print(
        f"  mean MDD stop={df.max_drawdown_pct.mean():.2f}% "
        f"B&H={df.buy_hold_mdd_pct.mean():.2f}%"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--universe", default="core/universes/Stock_universe.json")
    parser.add_argument("--start", default="2025-01-01")
    parser.add_argument("--end", default="2026-12-29")
    parser.add_argument("--k", type=float, default=8.0)
    parser.add_argument("--vol-window", type=int, default=126)
    parser.add_argument("--vol-span", type=int, default=5)
    parser.add_argument("--holding-months", type=int, default=3)
    parser.add_argument("--slippage-bps", type=float, default=0.0)
    parser.add_argument("--var-confidence", type=float, default=0.95)
    parser.add_argument("--var-lookback-months", type=int, default=6)
    parser.add_argument("--var-horizon-months", type=int, default=1)
    parser.add_argument("--output", default="")
    args = parser.parse_args()

    symbols = list(json.loads(Path(args.universe).read_text())["symbols"])
    df, skipped = run_universe_moc(
        symbols,
        start_date=args.start,
        end_date=args.end,
        k=args.k,
        vol_window=args.vol_window,
        vol_span=args.vol_span,
        holding_months=args.holding_months,
        slippage_bps=args.slippage_bps,
        var_confidence=args.var_confidence,
        var_lookback_months=args.var_lookback_months,
        var_horizon_months=args.var_horizon_months,
    )
    print(
        f"EWMA MOC stop: k={args.k}, vol_window={args.vol_window}, "
        f"vol_span={args.vol_span}, var={args.var_confidence:.1%} "
        f"{args.var_horizon_months}m (prior {args.var_lookback_months}m)"
    )
    if skipped:
        print(f"skipped={len(skipped)} sample={skipped[:3]}")
    _summarize(df, "ALL")
    _summarize(df[df.period <= "2026-06"], "CALIBRATION 2025-01..2026-06")
    _summarize(
        df[(df.period >= "2026-07") & (df.period <= "2026-09")],
        "VALIDATION 2026-07..2026-09",
    )
    _summarize(df[df.period >= "2026-10"], "OOS 2026-10..2026-12")
    if args.output:
        df.to_csv(args.output, index=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
