"""Exploratory EWMA stop-limit simulation for ETF sleeves.

This is a research prototype, not a production runner. It models a daily
resubmitted stop-limit order: at each session the stop is recalculated from the
accumulated post-entry high and an exponentially weighted volatility estimate
(EWMA sigma or EWMA ATR) from the prior 10 trading sessions (about two weeks).
An optional entry-loss or prior-window VaR gate can be combined with the trail
using AND (both must breach) or OR (either may breach). The sleeve buys
$100,000 at the first session close and exits at the horizon month-end or on
the stop-limit fill; no rotation or re-entry is modeled.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from statistics import NormalDist
from typing import Any

import numpy as np
import pandas as pd

from backtest.buy_with_stop_loss import (
    _buy_and_hold,
    fetch_alpaca_bars,
    normalize_daily_bars,
)


def _weighted_std(values: np.ndarray, alpha: float) -> float:
    """Exponentially weighted standard deviation with recent values weighted most."""
    ages = np.arange(len(values) - 1, -1, -1, dtype=float)
    weights = (1.0 - alpha) ** ages
    weights /= weights.sum()
    mean = float(np.sum(weights * values))
    variance = float(np.sum(weights * (values - mean) ** 2))
    return math.sqrt(max(variance, 0.0))


def _weighted_mean(values: np.ndarray, alpha: float) -> float:
    """Exponentially weighted mean with recent values weighted most."""
    ages = np.arange(len(values) - 1, -1, -1, dtype=float)
    weights = (1.0 - alpha) ** ages
    weights /= weights.sum()
    return float(np.sum(weights * values))


def compute_prior_ewma_sigma(
    bars: pd.DataFrame,
    *,
    window: int = 10,
    span: int = 10,
) -> pd.Series:
    """Return session-aligned prior two-week EWMA volatility.

    A sigma value on session ``t`` is computed from the log returns of the
    previous ``window`` sessions (ending at ``t - 1``). ``span`` controls the
    exponential decay within that fixed window.
    """
    norm = normalize_daily_bars(bars)
    log_return = np.log(norm["close"].astype(float) / norm["close"].shift(1))
    alpha = 2.0 / (span + 1.0)
    sigma = log_return.rolling(window, min_periods=window).apply(
        lambda values: _weighted_std(values, alpha), raw=True
    )
    return sigma.shift(1)


def compute_prior_ewma_atr_pct(
    bars: pd.DataFrame,
    *,
    window: int = 10,
    span: int = 5,
) -> pd.Series:
    """Return session-aligned prior two-week EWMA ATR as a fraction of close.

    True range is computed from completed daily OHLC bars as
    ``max(high - low, |high - prev_close|, |low - prev_close|)`` and normalized
    by that session's close. The EWMA uses the same fixed prior window and
    decay convention as the EWMA sigma helper.
    """
    norm = normalize_daily_bars(bars)
    high = norm["high"].astype(float)
    low = norm["low"].astype(float)
    close = norm["close"].astype(float)
    prev_close = close.shift(1)
    true_range = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    tr_pct = true_range / close
    alpha = 2.0 / (span + 1.0)
    atr_pct = tr_pct.rolling(window, min_periods=window).apply(
        lambda values: _weighted_mean(values, alpha), raw=True
    )
    return atr_pct.shift(1)


def compute_prior_var_loss_pct(
    bars: pd.DataFrame,
    entry_day: pd.Timestamp,
    *,
    lookback_months: int = 6,
    horizon_months: int = 3,
    horizon_days: int | None = None,
    confidence: float = 0.95,
    method: str = "historical",
) -> float:
    """Return a positive loss fraction for a prior-window VaR.

    Only completed bars strictly before ``entry_day`` are used. The lookback is
    the latest ``lookback_months`` of daily closes. The horizon is either
    ``horizon_days`` sessions or ``horizon_months`` calendar months (63
    sessions per 3 months). For ``historical``, the VaR is the lower-tail
    quantile of overlapping horizon returns inside that window. For
    ``historical_scaled``, the lower-tail daily-return quantile is scaled by
    the square root of horizon sessions. For ``parametric``, a zero-mean
    normal VaR is computed from daily log-return volatility scaled by the
    square root of the horizon in sessions.
    """
    if not 0.0 < confidence < 1.0:
        raise ValueError(f"VaR confidence must be between 0 and 1, got {confidence}.")
    if horizon_months <= 0:
        raise ValueError("VaR horizon must be positive.")
    if horizon_days is not None and horizon_days <= 0:
        raise ValueError("VaR horizon days must be positive.")
    data = normalize_daily_bars(bars)
    close = data.loc[data.index < entry_day, "close"].astype(float)
    cutoff = entry_day - pd.DateOffset(months=lookback_months)
    close = close[close.index >= cutoff]
    horizon_sessions = (
        int(horizon_days)
        if horizon_days is not None
        else max(1, int(round(63 * horizon_months / 3)))
    )
    if method == "historical":
        if len(close) <= horizon_sessions:
            raise ValueError(
                f"Insufficient VaR history on {entry_day.date()}: "
                f"need more than {horizon_sessions} sessions in prior {lookback_months} months."
            )
        returns = (
            close.iloc[horizon_sessions:].to_numpy(dtype=float)
            / close.iloc[:-horizon_sessions].to_numpy(dtype=float)
            - 1.0
        )
        lower_tail = float(np.quantile(returns, 1.0 - confidence))
        return max(0.0, -lower_tail)
    if method == "historical_scaled":
        if len(close) < 3:
            raise ValueError(f"Insufficient VaR history on {entry_day.date()}.")
        daily = np.log(close / close.shift(1)).dropna()
        if len(daily) < 2:
            raise ValueError(f"Insufficient VaR history on {entry_day.date()}.")
        lower_tail = float(np.quantile(daily.to_numpy(dtype=float), 1.0 - confidence))
        return max(0.0, -lower_tail * math.sqrt(horizon_sessions))
    if method == "parametric":
        if len(close) < 3:
            raise ValueError(f"Insufficient VaR history on {entry_day.date()}.")
        daily = np.log(close / close.shift(1)).dropna()
        if len(daily) < 2:
            raise ValueError(f"Insufficient VaR history on {entry_day.date()}.")
        sigma_daily = float(daily.std(ddof=1))
        z = NormalDist().inv_cdf(confidence)
        loss = z * sigma_daily * math.sqrt(horizon_sessions)
        return max(0.0, loss)
    raise ValueError(f"Unknown VaR method: {method}")


def _max_drawdown(equity: dict[pd.Timestamp, float], initial_capital: float) -> float:
    peak = float(initial_capital)
    max_dd = 0.0
    for value in equity.values():
        value = float(value)
        if value > peak:
            peak = value
        drawdown = value / peak - 1.0
        if drawdown < max_dd:
            max_dd = drawdown
    return max_dd * 100.0


def simulate_ewma_month(
    bars: pd.DataFrame,
    sigma: pd.Series,
    days: list[pd.Timestamp],
    *,
    k: float = 5.0,
    limit_offset_sigma: float = 0.5,
    initial_capital: float = 100_000.0,
    slippage_bps: float = 0.0,
    entry_loss_gate_pct: float = 0.0,
    gate_combine: str = "and",
    gate_enabled: bool = True,
) -> dict[str, Any]:
    """Simulate one monthly sleeve with a daily-resubmitted EWMA stop-limit."""
    if gate_combine not in ("and", "or"):
        raise ValueError(f"Unknown gate combination: {gate_combine}")
    data = normalize_daily_bars(bars)
    entry_day = days[0]
    entry_price = float(data.at[entry_day, "close"])
    slippage_rate = slippage_bps / 10_000.0
    shares = initial_capital / entry_price

    peak = entry_price
    resting_limit: float | None = None
    holding = True
    triggered = False
    trigger_date: str | None = None
    trigger_source: str | None = None
    exit_date: str | None = None
    exit_raw: float | None = None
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
                raise ValueError(f"Insufficient EWMA volatility history on {day.date()}.")
            trail_stop = peak * (1.0 - k * sig)
            stop = trail_stop
            gate_price: float | None = None
            if gate_enabled and (entry_loss_gate_pct > 0.0 or gate_combine == "or"):
                gate_price = entry_price * (1.0 - entry_loss_gate_pct / 100.0)
                if gate_combine == "and":
                    # Both conditions must be true: the trailing stop and the
                    # entry-loss/VaR gate.
                    stop = min(stop, gate_price)
                else:
                    # Either condition may trigger: the higher price is hit first.
                    stop = max(stop, gate_price)
            limit = stop * (1.0 - limit_offset_sigma * sig)
            order_count += 1

            if low <= stop:
                if not triggered:
                    triggered = True
                    trigger_date = day.date().isoformat()
                    if gate_price is None:
                        trigger_source = "ewma_trail"
                    elif gate_price > trail_stop:
                        trigger_source = "var_gate"
                    elif trail_stop > gate_price:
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
        "order_count": order_count,
    }


def run_universe(
    symbols: list[str],
    *,
    start_date: str = "2025-01-01",
    end_date: str = "2026-12-29",
    warmup_days: int = 425,
    k: float = 5.0,
    ewma_window: int = 10,
    ewma_span: int = 10,
    indicator: str = "sigma",
    atr_window: int | None = None,
    atr_span: int | None = None,
    limit_offset_sigma: float = 0.5,
    initial_capital: float = 100_000.0,
    slippage_bps: float = 0.0,
    entry_loss_gate_pct: float = 0.0,
    holding_months: int = 1,
    risk_budget_mode: str = "static",
    var_confidence: float = 0.95,
    var_lookback_months: int = 6,
    var_horizon_months: int = 3,
    var_horizon_days: int | None = None,
    var_method: str = "historical",
    gate_combine: str = "and",
    gate_enabled: bool = True,
    frames: dict[str, pd.DataFrame] | None = None,
) -> tuple[pd.DataFrame, list[str]]:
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
        if indicator == "sigma":
            vol_indicator = compute_prior_ewma_sigma(
                bars, window=ewma_window, span=ewma_span
            )
        elif indicator == "atr":
            vol_indicator = compute_prior_ewma_atr_pct(
                bars,
                window=atr_window if atr_window is not None else ewma_window,
                span=atr_span if atr_span is not None else ewma_span,
            )
        else:
            raise ValueError(f"Unknown volatility indicator: {indicator}")
        norm = normalize_daily_bars(bars)
        idx = norm.index
        for period in pd.period_range(pd.Timestamp(start_date), pd.Timestamp(end_date), freq="M"):
            end_period = period + (holding_months - 1)
            if end_period > max_period:
                continue
            start_days = list(idx[(idx.year == period.year) & (idx.month == period.month)])
            end_days = list(idx[(idx.year == end_period.year) & (idx.month == end_period.month)])
            if not start_days or not end_days:
                continue
            month_days = list(idx[(idx >= start_days[0]) & (idx <= end_days[-1])])
            if len(month_days) < 2:
                continue
            try:
                if risk_budget_mode == "var":
                    gate_pct = 100.0 * compute_prior_var_loss_pct(
                        bars,
                        start_days[0],
                        lookback_months=var_lookback_months,
                        horizon_months=var_horizon_months,
                        horizon_days=var_horizon_days,
                        confidence=var_confidence,
                        method=var_method,
                    )
                elif risk_budget_mode == "static":
                    gate_pct = entry_loss_gate_pct
                else:
                    raise ValueError(f"Unknown risk budget mode: {risk_budget_mode}")
                result = simulate_ewma_month(
                    bars,
                    vol_indicator,
                    month_days,
                    k=k,
                    limit_offset_sigma=limit_offset_sigma,
                    initial_capital=initial_capital,
                    slippage_bps=slippage_bps,
                    entry_loss_gate_pct=gate_pct,
                    gate_combine=gate_combine,
                    gate_enabled=gate_enabled,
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
                    "risk_budget_mode": risk_budget_mode,
                    "risk_budget_pct": gate_pct,
                    "gate_combine": gate_combine,
                    **result,
                }
            )
    return pd.DataFrame(rows), skipped


def summarize(df: pd.DataFrame, label: str) -> None:
    n = len(df)
    if n == 0:
        print(f"{label}: no sleeves")
        return
    stop_pnl = (df["total_return_pct"] * 100_000.0 / 100.0).sum()
    bh_pnl = (df["buy_hold_return_pct"] * 100_000.0 / 100.0).sum()
    excess = df["excess_return_pct"]
    print(f"\n{label}: sleeves={n} ETFs={df.symbol.nunique()}")
    print(
        f"  mean stop={df['total_return_pct'].mean():+.3f}% "
        f"B&H={df['buy_hold_return_pct'].mean():+.3f}% "
        f"excess={excess.mean():+.3f}pp"
    )
    print(
        f"  sum P&L stop=${stop_pnl:,.0f} B&H=${bh_pnl:,.0f} "
        f"diff=${stop_pnl - bh_pnl:,.0f}"
    )
    print(
        f"  triggers={int(df['triggered'].sum())}/{n} "
        f"({df['triggered'].mean() * 100:.1f}%) "
        f"avg orders sleeve={df['order_count'].mean():.1f}"
    )
    print(
        f"  wins={int((excess > 0.01).sum())} "
        f"ties={int((excess.abs() <= 0.01).sum())} "
        f"losses={int((excess < -0.01).sum())}"
    )
    print(
        f"  mean MDD stop={df['max_drawdown_pct'].mean():.2f}% "
        f"B&H={df['buy_hold_mdd_pct'].mean():.2f}% "
        f"diff={df['max_drawdown_pct'].mean() - df['buy_hold_mdd_pct'].mean():+.2f}pp"
    )
    print(
        f"  worst month stop={df['total_return_pct'].min():.2f}% "
        f"B&H={df['buy_hold_return_pct'].min():.2f}%"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--universe", default="core/universes/ETF_universe.json")
    parser.add_argument("--start", default="2025-01-01")
    parser.add_argument("--end", default="2026-12-29")
    parser.add_argument("--k", type=float, default=5.0)
    parser.add_argument("--ewma-window", type=int, default=10)
    parser.add_argument("--ewma-span", type=int, default=10)
    parser.add_argument(
        "--indicator",
        choices=("sigma", "atr"),
        default="sigma",
        help="Trailing-stop volatility indicator (EWMA sigma or EWMA ATR).",
    )
    parser.add_argument("--atr-window", type=int, default=None)
    parser.add_argument("--atr-span", type=int, default=None)
    parser.add_argument("--offset", type=float, default=0.5)
    parser.add_argument("--holding-months", type=int, default=1)
    parser.add_argument("--slippage-bps", type=float, default=0.0)
    parser.add_argument(
        "--entry-loss-gate",
        type=float,
        default=0.0,
        help="Require price to be at least this percent below entry before stopping.",
    )
    parser.add_argument(
        "--risk-budget",
        choices=("static", "var"),
        default="static",
        help="Use static entry-loss gate or a prior-window VaR gate.",
    )
    parser.add_argument("--var-confidence", type=float, default=0.95)
    parser.add_argument("--var-lookback-months", type=int, default=6)
    parser.add_argument("--var-horizon-months", type=int, default=3)
    parser.add_argument(
        "--var-horizon-days",
        type=int,
        default=None,
        help="VaR horizon in sessions; overrides --var-horizon-months when set.",
    )
    parser.add_argument(
        "--var-method",
        choices=("historical", "historical_scaled", "parametric"),
        default="historical",
    )
    parser.add_argument(
        "--gate-combine",
        choices=("and", "or"),
        default="and",
        help="Require both triggers (and) or either trigger (or).",
    )
    parser.add_argument("--output", default="")
    args = parser.parse_args()

    universe_path = Path(args.universe)
    payload = json.loads(universe_path.read_text())
    symbols = list(payload["symbols"])
    df, skipped = run_universe(
        symbols,
        start_date=args.start,
        end_date=args.end,
        k=args.k,
        ewma_window=args.ewma_window,
        ewma_span=args.ewma_span,
        indicator=args.indicator,
        atr_window=args.atr_window,
        atr_span=args.atr_span,
        limit_offset_sigma=args.offset,
        slippage_bps=args.slippage_bps,
        entry_loss_gate_pct=args.entry_loss_gate,
        holding_months=args.holding_months,
        risk_budget_mode=args.risk_budget,
        var_confidence=args.var_confidence,
        var_lookback_months=args.var_lookback_months,
        var_horizon_months=args.var_horizon_months,
        var_horizon_days=args.var_horizon_days,
        var_method=args.var_method,
        gate_combine=args.gate_combine,
    )
    budget_label = (
        f"static {args.entry_loss_gate}%"
        if args.risk_budget == "static"
        else (
            f"VaR {args.var_method} {args.var_confidence:.1%} "
            f"{args.var_horizon_days}d" if args.var_horizon_days is not None else
            f"VaR {args.var_method} {args.var_confidence:.1%} "
            f"{args.var_horizon_months}m"
        ) + (
            f" (prior {args.var_lookback_months}m)"
        )
    )
    print(
        f"EWMA stop-limit: indicator={args.indicator}, k={args.k}, "
        f"prior window={args.ewma_window} sessions, span={args.ewma_span}, "
        f"limit_offset={args.offset} indicator, "
        f"risk_budget={budget_label}, gate_combine={args.gate_combine}, "
        f"holding_months={args.holding_months}"
    )
    print(
        f"rows={len(df)} ETFs={df.symbol.nunique()} skipped={len(skipped)}"
    )
    if skipped:
        print("skipped sample:", skipped[:5])
    summarize(df, "ALL")
    summarize(df[df.period <= "2026-06"], "CALIBRATION 2025-01..2026-06")
    summarize(
        df[(df.period >= "2026-07") & (df.period <= "2026-09")],
        "VALIDATION 2026-07..2026-09",
    )
    summarize(df[df.period >= "2026-10"], "OOS 2026-10..2026-12")
    if args.output:
        df.to_csv(args.output, index=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
