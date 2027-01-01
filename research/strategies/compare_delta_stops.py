"""Diagnostic comparison: binary stop, one-way ratchet and two-way Delta.

This script compares the exploratory ``delta_stop_moc`` prototype against a
binary trailing-stop baseline using the **same** close-based MOC conventions:

- prior fixed-window EWMA sigma (126 sessions, span 5, shifted one session);
- prior 6-month / 1-month historical VaR hard gate;
- identical risky/cash dollar accounting and slippage on entry, rebalances
  and final liquidation;
- fail-closed handling of missing volatility history and zero VaR gate.

It computes four sleeve diagnostics: total turnover, up/down capture, whipsaw
regret on strong-rally sleeves and time-weighted exposure. The V-shaped
synthetic dataset is only a smoke test; real runs should use the fixed
calibration/validation split and never tune on the locked 2027 OOS.
"""

from __future__ import annotations

import argparse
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
from research.strategies.delta_stop_moc import (
    DEFAULT_K_MID,
    DEFAULT_K_WIDTH,
    DEFAULT_REBALANCE_BAND,
    DEFAULT_STEP_SIZE,
    DEFAULT_VAR_CONFIDENCE,
    DEFAULT_VAR_HORIZON_MONTHS,
    DEFAULT_VAR_LOOKBACK_MONTHS,
    DEFAULT_VOL_SPAN,
    DEFAULT_VOL_WINDOW,
    simulate_delta_stop_sleeve,
)
from research.strategies.ewma_stop_loss import (
    _max_drawdown,
    compute_prior_ewma_sigma,
    compute_prior_var_loss_pct,
)

DEFAULT_SLEEVE_LEN = 63
DEFAULT_STEP_DAYS = 21
DEFAULT_SLIPPAGE_BPS = 2.0
WHIPSAW_RALLY_THRESHOLD = 0.20


def simulate_binary_stop_sleeve(
    bars: pd.DataFrame,
    sigma: pd.Series,
    days: list[pd.Timestamp],
    *,
    k_stop: float = DEFAULT_K_MID,
    initial_capital: float = 100_000.0,
    slippage_bps: float = 0.0,
    entry_loss_gate_pct: float = 0.0,
) -> tuple[dict[str, Any], pd.DataFrame]:
    """Simulate the binary 100% -> 0% trailing stop baseline.

    Returns ``(summary, daily_path)``. Accounting, sigma/VaR gates and final
    liquidation mirror ``simulate_delta_stop_sleeve`` so the comparison is
    apples-to-apples.
    """
    if not math.isfinite(k_stop) or k_stop <= 0.0:
        raise ValueError("k_stop must be positive.")
    if initial_capital <= 0.0:
        raise ValueError("initial_capital must be positive.")
    if slippage_bps < 0.0:
        raise ValueError("slippage_bps must be non-negative.")
    if not 0.0 <= entry_loss_gate_pct < 100.0:
        raise ValueError("entry_loss_gate_pct must be in [0, 100).")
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

    entry_cost = initial_capital * slippage_rate / (1.0 + slippage_rate)
    risky_value = initial_capital - entry_cost
    cash = 0.0
    equity = risky_value
    peak = entry_price
    stopped_out = False

    triggered = False
    trigger_date: str | None = None
    trigger_source: str | None = None
    exit_date: str | None = None
    exit_reason: str | None = None
    rebalances = 0
    rebalance_turnover = 0.0
    total_turnover = 1.0
    weights: list[float] = []
    rows: list[dict[str, Any]] = []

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

        peak = max(peak, close)
        actual_weight = risky_value / equity if equity > 0.0 else 0.0
        gate_hit = gate_price is not None and close <= gate_price
        z_score = float("nan")

        if not stopped_out:
            if gate_hit:
                stopped_out = True
                triggered = True
                trigger_date = day.date().isoformat()
                trigger_source = "var_gate"
            else:
                z_score = (peak - close) / (peak * sig)
                if z_score >= k_stop:
                    stopped_out = True
                    triggered = True
                    trigger_date = day.date().isoformat()
                    trigger_source = "ewma_trail"

        target_weight = 0.0 if stopped_out else 1.0
        turnover_fraction = 0.0
        cost = 0.0
        if abs(target_weight - actual_weight) > 1e-12:
            target_risky = target_weight * equity
            trade_notional = target_risky - risky_value
            cost = abs(trade_notional) * slippage_rate
            turnover_fraction = abs(trade_notional) / equity if equity > 0.0 else 0.0
            risky_value = target_risky
            if trade_notional > 0.0:
                cash -= trade_notional + cost
            else:
                cash += -trade_notional - cost
            equity = risky_value + cash
            rebalances += 1
            rebalance_turnover += turnover_fraction
            total_turnover += turnover_fraction
            if target_weight <= 1e-12 and exit_date is None:
                exit_date = day.date().isoformat()
                exit_reason = (
                    "VaR tail gate" if trigger_source == "var_gate" else "ewma trail"
                )

        post_weight = risky_value / equity if equity > 0.0 else 0.0
        weights.append(post_weight)
        rows.append(
            {
                "date": day,
                "close": close,
                "peak": peak,
                "sigma": sig,
                "z_score": z_score,
                "weight": post_weight,
                "turnover": turnover_fraction,
                "cost": cost,
                "risky_value": risky_value,
                "cash": cash,
                "equity": equity,
                "daily_ret": equity / prev_equity - 1.0 if prev_equity > 0 else 0.0,
            }
        )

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
        "k_stop": float(k_stop),
        "rebalances": rebalances,
        "turnover": rebalance_turnover,
        "total_turnover": total_turnover,
        "min_weight": float(min(weights)),
        "avg_weight": float(np.mean(weights)),
        "final_weight": float(weights[-1]),
        "stop_variant": "binary_moc",
    }
    return summary, path


def compute_sleeve_diagnostics(
    path: pd.DataFrame,
    summary: dict[str, Any] | None = None,
    *,
    initial_capital: float = 100_000.0,
) -> dict[str, float]:
    """Compute the four sleeve diagnostics from a daily simulation path."""
    if path.empty or len(path) < 2:
        raise ValueError("Diagnostic path needs at least two sessions.")
    asset_ret = path["close"].pct_change().iloc[1:]
    strat_ret = path["daily_ret"].iloc[1:]

    bh_total_ret = float(path["close"].iloc[-1] / path["close"].iloc[0] - 1.0)
    if summary is not None:
        strat_total_ret = float(summary["total_return_pct"]) / 100.0
        total_turnover = float(summary["total_turnover"])
    else:
        strat_total_ret = float(path["equity"].iloc[-1] / initial_capital - 1.0)
        total_turnover = float(path["turnover"].sum() + path["weight"].iloc[-1])

    up_days = asset_ret > 0
    down_days = asset_ret < 0
    up_denom = float(asset_ret[up_days].mean()) if up_days.any() else 0.0
    down_denom = float(asset_ret[down_days].mean()) if down_days.any() else 0.0
    up_capture = (
        float(strat_ret[up_days].mean() / up_denom)
        if up_days.any() and up_denom != 0.0
        else float("nan")
    )
    down_capture = (
        float(strat_ret[down_days].mean() / down_denom)
        if down_days.any() and down_denom != 0.0
        else float("nan")
    )
    whipsaw_regret = (
        max(0.0, bh_total_ret - strat_total_ret)
        if bh_total_ret > WHIPSAW_RALLY_THRESHOLD
        else float("nan")
    )
    return {
        "bh_ret": bh_total_ret,
        "strat_ret": strat_total_ret,
        "turnover": total_turnover,
        "up_capture": up_capture,
        "down_capture": down_capture,
        "whipsaw_regret": whipsaw_regret,
        "avg_exposure": float(path["weight"].mean()),
    }


def load_price_bars(path: str | Path) -> pd.DataFrame:
    """Load a CSV with date plus OHLC columns, or date plus close only."""
    df = pd.read_csv(path)
    date_col = next(
        (
            col
            for col in df.columns
            if str(col).lower() in {"date", "datetime", "timestamp", "time"}
        ),
        None,
    )
    if date_col is None:
        if df.index.name is not None:
            df.index = pd.to_datetime(df.index)
        else:
            date_col = df.columns[0]
    if date_col is not None:
        df[date_col] = pd.to_datetime(df[date_col])
        df = df.set_index(date_col)
    lower = {str(col).lower(): col for col in df.columns}
    if "close" not in lower:
        raise ValueError("CSV must include a close column.")
    close_col = lower["close"]
    if not {"open", "high", "low"} <= set(lower):
        df["open"] = df[close_col]
        df["high"] = df[close_col]
        df["low"] = df[close_col]
    else:
        df = df.rename(
            columns={
                lower["open"]: "open",
                lower["high"]: "high",
                lower["low"]: "low",
            }
        )
    df = df.rename(columns={close_col: "close"})
    if "volume" not in {str(col).lower() for col in df.columns}:
        df["volume"] = 0.0
    return normalize_daily_bars(df)


def run_diagnostic_comparison(
    bars: pd.DataFrame | None = None,
    *,
    close: pd.Series | None = None,
    sleeve_len: int = DEFAULT_SLEEVE_LEN,
    step_days: int = DEFAULT_STEP_DAYS,
    k_mid: float = DEFAULT_K_MID,
    k_width: float = DEFAULT_K_WIDTH,
    k_stop: float | None = None,
    step_size: float = DEFAULT_STEP_SIZE,
    rebalance_band: float = DEFAULT_REBALANCE_BAND,
    var_confidence: float = DEFAULT_VAR_CONFIDENCE,
    var_lookback_months: int = DEFAULT_VAR_LOOKBACK_MONTHS,
    var_horizon_months: int = DEFAULT_VAR_HORIZON_MONTHS,
    vol_window: int = DEFAULT_VOL_WINDOW,
    vol_span: int = DEFAULT_VOL_SPAN,
    slippage_bps: float = DEFAULT_SLIPPAGE_BPS,
    start_date: str | None = None,
    end_date: str | None = None,
    return_records: bool = False,
) -> pd.DataFrame | tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    """Run rolling-sleeve diagnostics for the three stop modes.

    Supply either an OHLC ``bars`` frame or a close-only ``close`` series.
    Date filtering applies to sleeve entry and sleeve end: an included sleeve
    must start on/after ``start_date`` and end on/before ``end_date``.
    """
    if sleeve_len < 2:
        raise ValueError("sleeve_len must be at least 2.")
    if step_days <= 0:
        raise ValueError("step_days must be positive.")
    if vol_window <= 0:
        raise ValueError("vol_window must be positive.")
    if bars is None:
        if close is None:
            raise ValueError("Supply either bars or close.")
        close_series = pd.Series(close, dtype=float)
        bars = pd.DataFrame(
            {
                "open": close_series,
                "high": close_series,
                "low": close_series,
                "close": close_series,
                "volume": 0.0,
            },
            index=close_series.index,
        )
    normalized = normalize_daily_bars(bars)
    sigma = compute_prior_ewma_sigma(
        normalized, window=vol_window, span=vol_span
    )
    idx = normalized.index
    start_ts = pd.Timestamp(start_date) if start_date else None
    end_ts = pd.Timestamp(end_date) if end_date else None
    stop_level = float(k_mid if k_stop is None else k_stop)

    modes = ("Binary Stop", "One-Way Ratchet", "Two-Way Delta")
    records: dict[str, list[dict[str, float]]] = {mode: [] for mode in modes}
    max_entry_idx = len(idx) - sleeve_len
    if max_entry_idx < 0:
        raise ValueError("Not enough bars for one sleeve.")
    for entry_idx in range(vol_window + 1, max_entry_idx + 1, step_days):
        month_days = list(idx[entry_idx : entry_idx + sleeve_len])
        if not month_days:
            continue
        if start_ts is not None and month_days[0] < start_ts:
            continue
        if end_ts is not None and month_days[-1] > end_ts:
            continue
        entry_day = month_days[0]
        try:
            gate_pct = 100.0 * compute_prior_var_loss_pct(
                normalized,
                entry_day,
                lookback_months=var_lookback_months,
                horizon_months=var_horizon_months,
                confidence=var_confidence,
                method="historical",
            )
        except ValueError:
            continue
        try:
            bin_summary, bin_path = simulate_binary_stop_sleeve(
                normalized,
                sigma,
                month_days,
                k_stop=stop_level,
                slippage_bps=slippage_bps,
                entry_loss_gate_pct=gate_pct,
            )
            rat_summary, rat_path = simulate_delta_stop_sleeve(
                normalized,
                sigma,
                month_days,
                k_mid=k_mid,
                k_width=k_width,
                step_size=step_size,
                rebalance_band=rebalance_band,
                allow_reentry=False,
                slippage_bps=slippage_bps,
                entry_loss_gate_pct=gate_pct,
            )
            two_summary, two_path = simulate_delta_stop_sleeve(
                normalized,
                sigma,
                month_days,
                k_mid=k_mid,
                k_width=k_width,
                step_size=step_size,
                rebalance_band=rebalance_band,
                allow_reentry=True,
                slippage_bps=slippage_bps,
                entry_loss_gate_pct=gate_pct,
            )
        except ValueError:
            continue
        records["Binary Stop"].append(
            compute_sleeve_diagnostics(bin_path, bin_summary)
        )
        records["One-Way Ratchet"].append(
            compute_sleeve_diagnostics(rat_path, rat_summary)
        )
        records["Two-Way Delta"].append(
            compute_sleeve_diagnostics(two_path, two_summary)
        )

    if not records["Binary Stop"]:
        raise ValueError("No valid sleeves could be simulated for this range.")
    summary_rows = []
    for mode in modes:
        frame = pd.DataFrame(records[mode])
        summary_rows.append(
            {
                "mode": mode,
                "sleeves": len(frame),
                "mean_sleeve_return": float(frame["strat_ret"].mean()),
                "buy_hold_return": float(frame["bh_ret"].mean()),
                "mean_excess_pp": float(
                    (frame["strat_ret"] - frame["bh_ret"]).mean() * 100.0
                ),
                "total_turnover": float(frame["turnover"].mean()),
                "up_capture": float(frame["up_capture"].mean()),
                "down_capture": float(frame["down_capture"].mean()),
                "whipsaw_regret": float(frame["whipsaw_regret"].mean()),
                "time_weighted_exposure": float(frame["avg_exposure"].mean()),
            }
        )
    summary = pd.DataFrame(summary_rows).set_index("mode")
    if return_records:
        return summary, {mode: pd.DataFrame(records[mode]) for mode in modes}
    return summary


def _fmt_ratio(value: float, digits: int = 1) -> str:
    return "n/a" if pd.isna(value) else f"{value:.{digits}%}"


def _fmt_pct(value: float, digits: int = 2) -> str:
    return "n/a" if pd.isna(value) else f"{value:.{digits}%}"


def format_diagnostic_summary(summary: pd.DataFrame) -> pd.DataFrame:
    """Format the numeric summary into the display table."""
    out = pd.DataFrame(index=summary.index)
    out["Sleeves"] = summary["sleeves"].astype(int)
    out["Mean Sleeve Ret"] = summary["mean_sleeve_return"].map(_fmt_pct)
    out["Buy & Hold Ret"] = summary["buy_hold_return"].map(_fmt_pct)
    out["Total Turnover"] = summary["total_turnover"].map(
        lambda value: f"{value:.2f}x"
    )
    out["Up-Capture"] = summary["up_capture"].map(_fmt_ratio)
    out["Down-Capture"] = summary["down_capture"].map(_fmt_ratio)
    out["Whipsaw Regret (>20% Rally)"] = summary["whipsaw_regret"].map(_fmt_pct)
    out["Time-Weighted Exposure"] = summary["time_weighted_exposure"].map(_fmt_ratio)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", default="MU")
    parser.add_argument("--csv", default="", help="Optional OHLC/close CSV path.")
    parser.add_argument("--start", default="2024-05-01")
    parser.add_argument("--end", default="2025-11-30")
    parser.add_argument("--sleeve-len", type=int, default=DEFAULT_SLEEVE_LEN)
    parser.add_argument("--step-days", type=int, default=DEFAULT_STEP_DAYS)
    parser.add_argument("--k-mid", type=float, default=DEFAULT_K_MID)
    parser.add_argument("--k-width", type=float, default=DEFAULT_K_WIDTH)
    parser.add_argument(
        "--k-stop",
        type=float,
        default=None,
        help="Binary stop threshold; defaults to --k-mid.",
    )
    parser.add_argument("--step-size", type=float, default=DEFAULT_STEP_SIZE)
    parser.add_argument(
        "--rebalance-band", type=float, default=DEFAULT_REBALANCE_BAND
    )
    parser.add_argument(
        "--var-confidence", type=float, default=DEFAULT_VAR_CONFIDENCE
    )
    parser.add_argument("--slippage-bps", type=float, default=DEFAULT_SLIPPAGE_BPS)
    parser.add_argument("--output", default="")
    args = parser.parse_args()

    if args.csv:
        bars = load_price_bars(args.csv)
        label = Path(args.csv).name
    else:
        symbols = [args.symbol.upper()]
        frames, _ = fetch_alpaca_bars(
            symbols,
            args.start,
            args.end,
            warmup_days=425,
            save_parquet=False,
        )
        if args.symbol.upper() not in frames:
            print(f"No bars for {args.symbol.upper()}.")
            return 1
        bars = frames[args.symbol.upper()]
        label = args.symbol.upper()

    try:
        summary = run_diagnostic_comparison(
            bars,
            sleeve_len=args.sleeve_len,
            step_days=args.step_days,
            k_mid=args.k_mid,
            k_width=args.k_width,
            k_stop=args.k_stop,
            step_size=args.step_size,
            rebalance_band=args.rebalance_band,
            var_confidence=args.var_confidence,
            slippage_bps=args.slippage_bps,
            start_date=args.start,
            end_date=args.end,
        )
    except ValueError as exc:
        print(f"Diagnostic comparison failed: {exc}")
        return 1
    mode = "rolling"
    print(
        f"Delta-stop diagnostics ({label}, {mode} {args.sleeve_len}-session "
        f"sleeves, step {args.step_days}, {args.start}..{args.end})"
    )
    print(
        f"k_mid={args.k_mid}, k_width={args.k_width}, "
        f"k_stop={args.k_stop if args.k_stop is not None else args.k_mid}, "
        f"step={args.step_size}, band={args.rebalance_band}, "
        f"var={args.var_confidence:.1%}, slippage={args.slippage_bps} bps"
    )
    print()
    print(format_diagnostic_summary(summary).to_string())
    if args.output:
        summary.to_csv(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
