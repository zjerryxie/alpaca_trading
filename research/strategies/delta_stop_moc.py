"""Exploratory Black-Scholes-style Delta-hedged trailing stop (MOC proxy).

This is a separate research prototype. It does not change the binary intraday
stop-limit simulator or the existing binary MOC stop.

The rule maps a volatility-normalized pullback from the running closing peak
into a target risky-asset exposure:

    z_t      = (peak_t - close_t) / (peak_t * sigma_t)
    Delta_t  = clip(1 - Phi((z_t - k_mid) / k_width), 0, 1)

where ``sigma_t`` is the prior fixed-window EWMA volatility (126 sessions,
span 5, shifted one session) and ``Phi`` is the standard normal CDF. Exposure
is quantized to ``step_size`` bands (default 25%) with a hysteresis band so a
price hovering near a threshold does not churn. A prior 6-month 1-month
historical VaR gate is a hard kill inside the sleeve.

Two modes are supported:

- ``allow_reentry=False`` (one-way ratchet): target exposure only steps down
  during a drawdown and resets toward 100% only on a new closing peak (or the
  next sleeve); the VaR gate never resets.
- ``allow_reentry=True`` (two-way Delta hedge): exposure follows the target
  curve up and down with the hysteresis band.

Dollar accounting tracks separate risky and cash balances. Each rebalance
trades only the difference between current risky value and target risky value,
charging slippage on the traded notional and on entry/final liquidation. This
avoids the implicit free daily rebalancing of a naive ``weight * return`` loop.

As with ``ewma_stop_loss_moc.py``, the same-day close signal/fill is an
optimistic MOC proxy: daily bars do not contain the closing auction feed or the
3:50 p.m. ET order-entry cutoff. This is an analogy/heuristic, not true option
delta hedging. Exploratory research only.
"""

from __future__ import annotations

import argparse
import json
import math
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

DEFAULT_K_MID = 8.0
DEFAULT_K_WIDTH = 2.5
DEFAULT_STEP_SIZE = 0.25
DEFAULT_REBALANCE_BAND = 0.15
DEFAULT_VOL_WINDOW = 126
DEFAULT_VOL_SPAN = 5
DEFAULT_VAR_CONFIDENCE = 0.95
DEFAULT_VAR_LOOKBACK_MONTHS = 6
DEFAULT_VAR_HORIZON_MONTHS = 1


def normal_cdf(value: float) -> float:
    """Standard normal CDF using only the standard library."""
    return 0.5 * (1.0 + math.erf(float(value) / math.sqrt(2.0)))


def quantize_weight(raw_delta: float, step_size: float = DEFAULT_STEP_SIZE) -> float:
    """Round a target exposure to the nearest discrete step in [0, 1]."""
    if not 0.0 < step_size <= 1.0:
        raise ValueError("step_size must be in (0, 1].")
    clipped = min(max(float(raw_delta), 0.0), 1.0)
    steps = math.floor(clipped / step_size + 0.5)
    return float(min(max(steps * step_size, 0.0), 1.0))


def _validate_parameters(
    *,
    k_mid: float,
    k_width: float,
    step_size: float,
    rebalance_band: float,
    initial_capital: float,
    slippage_bps: float,
    entry_loss_gate_pct: float,
) -> None:
    if not math.isfinite(k_mid) or k_mid <= 0.0:
        raise ValueError("k_mid must be positive.")
    if not math.isfinite(k_width) or k_width <= 0.0:
        raise ValueError("k_width must be positive.")
    if not 0.0 < step_size <= 1.0:
        raise ValueError("step_size must be in (0, 1].")
    if not math.isfinite(rebalance_band) or rebalance_band < 0.0:
        raise ValueError("rebalance_band must be non-negative.")
    if initial_capital <= 0.0:
        raise ValueError("initial_capital must be positive.")
    if slippage_bps < 0.0:
        raise ValueError("slippage_bps must be non-negative.")
    if not 0.0 <= entry_loss_gate_pct < 100.0:
        raise ValueError("entry_loss_gate_pct must be in [0, 100).")


def _simulate_delta_stop_moc(
    bars: pd.DataFrame,
    sigma: pd.Series,
    days: list[pd.Timestamp],
    *,
    k_mid: float,
    k_width: float,
    step_size: float,
    rebalance_band: float,
    allow_reentry: bool,
    initial_capital: float,
    slippage_bps: float,
    entry_loss_gate_pct: float,
) -> tuple[dict[str, Any], pd.DataFrame]:
    _validate_parameters(
        k_mid=k_mid,
        k_width=k_width,
        step_size=step_size,
        rebalance_band=rebalance_band,
        initial_capital=initial_capital,
        slippage_bps=slippage_bps,
        entry_loss_gate_pct=entry_loss_gate_pct,
    )
    if not days:
        raise ValueError("Sleeve has no sessions.")
    data = normalize_daily_bars(bars)
    entry_day = days[0]
    entry_price = float(data.at[entry_day, "close"])
    slippage_rate = slippage_bps / 10_000.0
    gate_price = (
        entry_price * (1.0 - entry_loss_gate_pct / 100.0)
        if entry_loss_gate_pct > 0.0
        else None
    )

    # Initial full investment: equivalent to buying at entry * (1 + slippage).
    entry_cost = initial_capital * slippage_rate / (1.0 + slippage_rate)
    risky_value = initial_capital - entry_cost
    cash = 0.0
    equity = risky_value
    peak = entry_price
    ratchet_cap = 1.0
    var_triggered = False

    triggered = False
    trigger_date: str | None = None
    trigger_source: str | None = None
    exit_date: str | None = None
    exit_reason: str | None = None
    rebalances = 0
    rebalance_turnover = 0.0
    total_turnover = 1.0  # Initial entry notional / capital.
    weights: list[float] = []
    rows: list[dict[str, Any]] = []

    last_index = len(days) - 1
    for i, day in enumerate(days):
        close = float(data.at[day, "close"])

        if i == 0:
            weights.append(1.0)
            rows.append(
                {
                    "date": day,
                    "close": close,
                    "peak": peak,
                    "sigma": float("nan"),
                    "z_score": float("nan"),
                    "raw_delta": 1.0,
                    "weight": 1.0,
                    "turnover": 1.0,
                    "cost": entry_cost,
                    "risky_value": risky_value,
                    "cash": cash,
                    "equity": equity,
                    "daily_ret": risky_value / initial_capital - 1.0,
                }
            )
            continue

        prev_equity = equity
        asset_ret = close / float(data.at[days[i - 1], "close"]) - 1.0
        risky_value *= 1.0 + asset_ret
        equity = risky_value + cash

        sig_raw = sigma.at[day] if pd.notna(sigma.at[day]) else float("nan")
        sig = float(sig_raw)
        if not math.isfinite(sig) or sig <= 0.0:
            raise ValueError(
                f"Insufficient EWMA volatility history on {day.date()}."
            )

        made_new_peak = close > peak
        peak = max(peak, close)

        actual_weight = risky_value / equity if equity > 0.0 else 0.0
        gate_hit = gate_price is not None and close <= gate_price
        z_score = float("nan")
        raw_delta = 0.0
        if var_triggered or gate_hit:
            var_triggered = True
            raw_delta = 0.0
            new_cap = 0.0
        else:
            z_score = (peak - close) / (peak * sig)
            raw_delta = float(
                min(
                    max(
                        1.0 - normal_cdf((z_score - k_mid) / k_width),
                        0.0,
                    ),
                    1.0,
                )
            )
            new_cap = quantize_weight(raw_delta, step_size)

        turnover_fraction = 0.0
        cost = 0.0
        target_weight = actual_weight

        # The final close is horizon liquidation; avoid a pointless last-day
        # rebalance before that liquidation.
        if i < last_index:
            if var_triggered:
                target_weight = 0.0
            elif allow_reentry:
                if abs(raw_delta - actual_weight) >= rebalance_band:
                    target_weight = new_cap
            else:
                if made_new_peak:
                    ratchet_cap = 1.0
                    target_weight = 1.0
                else:
                    if raw_delta <= ratchet_cap - rebalance_band:
                        ratchet_cap = min(ratchet_cap, new_cap)
                    target_weight = min(actual_weight, ratchet_cap)

            if abs(target_weight - actual_weight) > 1e-12:
                target_risky = target_weight * equity
                trade_notional = target_risky - risky_value
                cost = abs(trade_notional) * slippage_rate
                turnover_fraction = (
                    abs(trade_notional) / equity if equity > 0.0 else 0.0
                )
                risky_value = target_risky
                if trade_notional > 0.0:
                    cash -= trade_notional + cost
                else:
                    cash += -trade_notional - cost
                equity = risky_value + cash
                rebalances += 1
                rebalance_turnover += turnover_fraction
                total_turnover += turnover_fraction
                if target_weight < actual_weight - 1e-12 and not triggered:
                    triggered = True
                    trigger_date = day.date().isoformat()
                    trigger_source = (
                        "var_gate" if gate_hit or var_triggered else "delta_ramp"
                    )
                if target_weight <= 1e-12 and exit_date is None:
                    exit_date = day.date().isoformat()
                    if var_triggered:
                        exit_reason = "VaR tail gate"
                    else:
                        exit_reason = "delta exposure reached 0"

        post_weight = risky_value / equity if equity > 0.0 else 0.0
        weights.append(post_weight)
        rows.append(
            {
                "date": day,
                "close": close,
                "peak": peak,
                "sigma": sig,
                "z_score": z_score,
                "raw_delta": raw_delta,
                "weight": post_weight,
                "turnover": turnover_fraction,
                "cost": cost,
                "risky_value": risky_value,
                "cash": cash,
                "equity": equity,
                "daily_ret": equity / prev_equity - 1.0 if prev_equity > 0 else 0.0,
            }
        )

    # Horizon liquidation at the final close; charge slippage on remaining risk.
    if risky_value > 0.0:
        exit_cost = risky_value * slippage_rate
        final_equity = risky_value - exit_cost + cash
        total_turnover += risky_value / equity if equity > 0.0 else 0.0
    else:
        exit_cost = 0.0
        final_equity = cash
    rows[-1]["equity"] = final_equity
    rows[-1]["cost"] = float(rows[-1]["cost"]) + exit_cost
    if len(rows) > 1 and float(rows[-2]["equity"]) > 0.0:
        rows[-1]["daily_ret"] = final_equity / float(rows[-2]["equity"]) - 1.0

    path = pd.DataFrame(rows).set_index("date")
    total_return_pct = (final_equity / initial_capital - 1.0) * 100.0
    bh_report, _ = _buy_and_hold(
        data,
        days,
        entry_price,
        initial_capital,
        "close",
        slippage_rate,
    )
    if exit_date is None:
        exit_date = days[-1].date().isoformat()
        exit_reason = "month-end close"
    equity_map = {day: float(value) for day, value in path["equity"].items()}
    summary = {
        "final_equity": final_equity,
        "total_return_pct": total_return_pct,
        "buy_hold_return_pct": float(bh_report.total_return_pct),
        "excess_return_pct": total_return_pct - float(bh_report.total_return_pct),
        "max_drawdown_pct": _max_drawdown(equity_map, initial_capital),
        "buy_hold_mdd_pct": float(bh_report.max_drawdown_pct),
        "triggered": triggered,
        "trigger_date": trigger_date,
        "trigger_source": trigger_source,
        "exit_date": exit_date,
        "exit_reason": exit_reason,
        "entry_gate_pct": entry_loss_gate_pct,
        "k_mid": float(k_mid),
        "k_width": float(k_width),
        "step_size": float(step_size),
        "rebalance_band": float(rebalance_band),
        "allow_reentry": bool(allow_reentry),
        "rebalances": rebalances,
        "turnover": rebalance_turnover,
        "total_turnover": total_turnover,
        "min_weight": float(min(weights)),
        "avg_weight": float(np.mean(weights)),
        "final_weight": float(weights[-1]),
        "stop_variant": (
            "delta_moc_twoway" if allow_reentry else "delta_moc_ratchet"
        ),
    }
    return summary, path


def simulate_delta_stop_sleeve(
    bars: pd.DataFrame,
    sigma: pd.Series,
    days: list[pd.Timestamp],
    *,
    k_mid: float = DEFAULT_K_MID,
    k_width: float = DEFAULT_K_WIDTH,
    step_size: float = DEFAULT_STEP_SIZE,
    rebalance_band: float = DEFAULT_REBALANCE_BAND,
    allow_reentry: bool = False,
    initial_capital: float = 100_000.0,
    slippage_bps: float = 0.0,
    entry_loss_gate_pct: float = 0.0,
) -> tuple[dict[str, Any], pd.DataFrame]:
    """Simulate one sleeve and return ``(summary, daily_path)``."""
    return _simulate_delta_stop_moc(
        bars,
        sigma,
        days,
        k_mid=k_mid,
        k_width=k_width,
        step_size=step_size,
        rebalance_band=rebalance_band,
        allow_reentry=allow_reentry,
        initial_capital=initial_capital,
        slippage_bps=slippage_bps,
        entry_loss_gate_pct=entry_loss_gate_pct,
    )


def simulate_delta_stop_moc(
    bars: pd.DataFrame,
    sigma: pd.Series,
    days: list[pd.Timestamp],
    *,
    k_mid: float = DEFAULT_K_MID,
    k_width: float = DEFAULT_K_WIDTH,
    step_size: float = DEFAULT_STEP_SIZE,
    rebalance_band: float = DEFAULT_REBALANCE_BAND,
    allow_reentry: bool = False,
    initial_capital: float = 100_000.0,
    slippage_bps: float = 0.0,
    entry_loss_gate_pct: float = 0.0,
) -> dict[str, Any]:
    """Simulate one sleeve and return a summary compatible with MOC rows."""
    summary, _ = simulate_delta_stop_sleeve(
        bars,
        sigma,
        days,
        k_mid=k_mid,
        k_width=k_width,
        step_size=step_size,
        rebalance_band=rebalance_band,
        allow_reentry=allow_reentry,
        initial_capital=initial_capital,
        slippage_bps=slippage_bps,
        entry_loss_gate_pct=entry_loss_gate_pct,
    )
    return summary


def simulate_delta_stop_path(
    bars: pd.DataFrame,
    sigma: pd.Series,
    days: list[pd.Timestamp],
    *,
    k_mid: float = DEFAULT_K_MID,
    k_width: float = DEFAULT_K_WIDTH,
    step_size: float = DEFAULT_STEP_SIZE,
    rebalance_band: float = DEFAULT_REBALANCE_BAND,
    allow_reentry: bool = False,
    initial_capital: float = 100_000.0,
    slippage_bps: float = 0.0,
    entry_loss_gate_pct: float = 0.0,
) -> pd.DataFrame:
    """Simulate one sleeve and return the daily exposure/equity path."""
    _, path = simulate_delta_stop_sleeve(
        bars,
        sigma,
        days,
        k_mid=k_mid,
        k_width=k_width,
        step_size=step_size,
        rebalance_band=rebalance_band,
        allow_reentry=allow_reentry,
        initial_capital=initial_capital,
        slippage_bps=slippage_bps,
        entry_loss_gate_pct=entry_loss_gate_pct,
    )
    return path


def run_delta_stop_universe(
    symbols: list[str],
    *,
    start_date: str,
    end_date: str,
    frames: dict[str, pd.DataFrame] | None = None,
    warmup_days: int = 425,
    k_mid: float = DEFAULT_K_MID,
    k_width: float = DEFAULT_K_WIDTH,
    step_size: float = DEFAULT_STEP_SIZE,
    rebalance_band: float = DEFAULT_REBALANCE_BAND,
    allow_reentry: bool = False,
    vol_window: int = DEFAULT_VOL_WINDOW,
    vol_span: int = DEFAULT_VOL_SPAN,
    initial_capital: float = 100_000.0,
    slippage_bps: float = 0.0,
    holding_months: int = 3,
    var_confidence: float = DEFAULT_VAR_CONFIDENCE,
    var_lookback_months: int = DEFAULT_VAR_LOOKBACK_MONTHS,
    var_horizon_months: int = DEFAULT_VAR_HORIZON_MONTHS,
    var_method: str = "historical",
) -> tuple[pd.DataFrame, list[str]]:
    """Run the Delta-stop MOC prototype over monthly-start sleeves."""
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
                result = simulate_delta_stop_moc(
                    bars,
                    sigma,
                    month_days,
                    k_mid=k_mid,
                    k_width=k_width,
                    step_size=step_size,
                    rebalance_band=rebalance_band,
                    allow_reentry=allow_reentry,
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
    print(f"\n{label}: sleeves={len(df)}")
    print(
        f"  stop={df.total_return_pct.mean():+.3f}% "
        f"B&H={df.buy_hold_return_pct.mean():+.3f}% "
        f"excess={ex.mean():+.3f}pp"
    )
    print(
        f"  triggers={int(df.triggered.sum())}/{len(df)} "
        f"sources={df.loc[df.triggered, 'trigger_source'].value_counts().to_dict()}"
    )
    print(
        f"  mean MDD={df.max_drawdown_pct.mean():.2f}% "
        f"B&H={df.buy_hold_mdd_pct.mean():.2f}% "
        f"avg weight={df.avg_weight.mean():.2f} "
        f"turnover={df.turnover.mean():.2f}x"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--universe", default="core/universes/Stock_universe.json"
    )
    parser.add_argument("--start", default="2024-05-01")
    parser.add_argument("--end", default="2025-11-30")
    parser.add_argument("--k-mid", type=float, default=DEFAULT_K_MID)
    parser.add_argument("--k-width", type=float, default=DEFAULT_K_WIDTH)
    parser.add_argument("--step-size", type=float, default=DEFAULT_STEP_SIZE)
    parser.add_argument(
        "--rebalance-band", type=float, default=DEFAULT_REBALANCE_BAND
    )
    parser.add_argument("--allow-reentry", action="store_true")
    parser.add_argument("--vol-window", type=int, default=DEFAULT_VOL_WINDOW)
    parser.add_argument("--vol-span", type=int, default=DEFAULT_VOL_SPAN)
    parser.add_argument("--holding-months", type=int, default=3)
    parser.add_argument("--slippage-bps", type=float, default=0.0)
    parser.add_argument(
        "--var-confidence", type=float, default=DEFAULT_VAR_CONFIDENCE
    )
    parser.add_argument(
        "--var-lookback-months", type=int, default=DEFAULT_VAR_LOOKBACK_MONTHS
    )
    parser.add_argument(
        "--var-horizon-months", type=int, default=DEFAULT_VAR_HORIZON_MONTHS
    )
    parser.add_argument("--output", default="")
    args = parser.parse_args()

    symbols = list(json.loads(Path(args.universe).read_text())["symbols"])
    df, skipped = run_delta_stop_universe(
        symbols,
        start_date=args.start,
        end_date=args.end,
        k_mid=args.k_mid,
        k_width=args.k_width,
        step_size=args.step_size,
        rebalance_band=args.rebalance_band,
        allow_reentry=args.allow_reentry,
        vol_window=args.vol_window,
        vol_span=args.vol_span,
        holding_months=args.holding_months,
        slippage_bps=args.slippage_bps,
        var_confidence=args.var_confidence,
        var_lookback_months=args.var_lookback_months,
        var_horizon_months=args.var_horizon_months,
    )
    mode = "two-way" if args.allow_reentry else "one-way ratchet"
    print(
        f"Delta-stop MOC ({mode}): k_mid={args.k_mid}, "
        f"k_width={args.k_width}, step={args.step_size}, "
        f"band={args.rebalance_band}, slippage={args.slippage_bps} bps"
    )
    if skipped:
        print(f"skipped={len(skipped)} sample={skipped[:3]}")
    _summarize(df, f"{args.start}..{args.end}")
    if args.output:
        df.to_csv(args.output, index=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
