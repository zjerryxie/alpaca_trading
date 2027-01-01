"""Single-stock adaptation of the MOC EWMA + VaR stop framework.

This module applies the single-stock settings documented for the MOC strategy
to one ticker (default ``MU``):

- wider single-stock calibration grid: VaR confidence 97.5%, 99.0%, 99.7%,
  99.9% and ``k`` = 10, 12, 14, 16 (instead of the ETF grid 95%-99.9%,
  ``k`` = 7..11);
- optional peer-pooled calibration across a semiconductor peer group;
- optional earnings-event rule using SEC EDGAR 8-K Item 2.02 filing dates
  (earnings released after the close; reduce half at the filing-date close and
  restore at the next session close, or widen the stop on the reaction day);
- optional one-shot trend re-entry after a stop exit when the close moves back
  above its 20-session moving average.

This remains exploratory research. The same-day close fill is an optimistic MOC
proxy and the 2026 OOS window has already been inspected, so results are not
Gate-2 evidence.
"""

from __future__ import annotations

import argparse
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

SINGLE_STOCK_CONFS: tuple[float, ...] = (0.975, 0.99, 0.997, 0.999)
SINGLE_STOCK_KS: tuple[int, ...] = (10, 12, 14, 16)
PEER_SYMBOLS: tuple[str, ...] = ("MU", "NVDA", "AMD", "QCOM", "AMAT", "LRCX")
DEFAULT_START = "2025-01-01"
DEFAULT_VALIDATION_END = "2026-09-30"
DEFAULT_OOS_START = "2026-10-01"
DEFAULT_OOS_END = "2026-12-29"

# Earnings release dates from SEC EDGAR 8-K filings with Item 2.02
# ("Results of Operations and Financial Condition"), retrieved 2026-12-30.
EARNINGS_DATES: dict[str, tuple[str, ...]] = {
    "MU": (
        "2024-12-18", "2025-03-20", "2025-06-25", "2025-09-23",
        "2025-12-17", "2026-03-18", "2026-06-24", "2026-09-30",
        "2026-12-17",
    ),
    "NVDA": (
        "2024-11-20", "2025-02-26", "2025-05-28", "2025-08-27",
        "2025-11-19", "2026-02-25", "2026-05-20", "2026-08-26",
        "2026-11-17",
    ),
    "AMD": (
        "2025-02-04", "2025-05-06", "2025-08-05", "2025-11-04",
        "2026-02-03", "2026-05-05", "2026-08-04", "2026-11-03",
    ),
    "QCOM": (
        "2024-11-06", "2025-02-05", "2025-04-30", "2025-07-30",
        "2025-11-05", "2026-02-04", "2026-04-29", "2026-07-29",
        "2026-11-04",
    ),
    "AMAT": (
        "2024-11-14", "2025-02-13", "2025-05-15", "2025-08-14",
        "2025-11-13", "2026-02-12", "2026-05-14", "2026-08-13",
        "2026-11-12",
    ),
    "LRCX": (
        "2025-01-29", "2025-04-23", "2025-07-30", "2025-10-22",
        "2026-01-28", "2026-04-22", "2026-07-29", "2026-10-21",
    ),
}


def simulate_single_stock_sleeve(
    bars: pd.DataFrame,
    sigma: pd.Series,
    days: list[pd.Timestamp],
    *,
    k: float = 10.0,
    initial_capital: float = 100_000.0,
    slippage_bps: float = 0.0,
    entry_loss_gate_pct: float = 0.0,
    reentry_ma: int | None = None,
    max_reentries: int = 0,
    earnings_dates: tuple[str, ...] | set[str] | None = None,
    earnings_mode: str = "none",
    earnings_reduce_fraction: float = 0.5,
    earnings_widen_mult: float = 1.5,
) -> dict[str, Any]:
    """Simulate one sleeve with optional earnings and re-entry rules.

    The baseline path (no earnings rule, no re-entry) reproduces the original
    close-based MOC simulator. When ``earnings_mode == 'reduce_half'``, the
    position is reduced by ``earnings_reduce_fraction`` at the close of the
    earnings filing date and the reserved cash is used to restore shares at the
    next session close if the position is still open. When
    ``earnings_mode == 'widen_stop'``, both the EWMA trail multiplier and the
    VaR gate are widened by ``earnings_widen_mult`` on the reaction session
    (the session after the filing date). Earnings dates follow the after-close
    release convention used by the SEC 8-K Item 2.02 dates in this module.
    """
    data = normalize_daily_bars(bars)
    entry_day = days[0]
    entry_price = float(data.at[entry_day, "close"])
    slippage_rate = slippage_bps / 10_000.0
    gate_pct = entry_loss_gate_pct / 100.0
    shares = initial_capital / (entry_price * (1.0 + slippage_rate))
    cash = 0.0
    peak = entry_price
    gate_price = entry_price * (1.0 - gate_pct)
    holding = True
    triggered = False
    trigger_date: str | None = None
    trigger_source: str | None = None
    exit_date: str | None = None
    exit_reason: str | None = None
    exit_count = 0
    reentry_dates: list[str] = []
    earnings_events = 0
    pending_restores: list[dict[str, Any]] = []
    earn_set = {str(d) for d in (earnings_dates or ())}
    ma_series = (
        data["close"].astype(float).rolling(reentry_ma).mean()
        if reentry_ma
        else None
    )
    equity: dict[pd.Timestamp, float] = {}

    for i, day in enumerate(days):
        day_str = day.date().isoformat()
        close = float(data.at[day, "close"])
        if i == 0:
            equity[day] = shares * close
            continue

        if holding:
            sig = float(sigma.at[day]) if pd.notna(sigma.at[day]) else float("nan")
            if not np.isfinite(sig):
                raise ValueError(
                    f"Insufficient EWMA volatility history on {day.date()}."
                )
            peak = max(peak, close)
            k_eff = k
            gate_eff = gate_price
            prev_day_str = days[i - 1].date().isoformat()
            if (
                earnings_mode == "widen_stop"
                and prev_day_str in earn_set
            ):
                k_eff = k * earnings_widen_mult
                gate_eff = entry_price * (1.0 - gate_pct * earnings_widen_mult)
            trail_stop = peak * (1.0 - k_eff * sig)
            stop = max(trail_stop, gate_eff)
            if close <= stop:
                triggered = True
                if trigger_date is None:
                    trigger_date = day_str
                    if gate_eff > trail_stop:
                        trigger_source = "var_gate"
                    elif trail_stop > gate_eff:
                        trigger_source = "ewma_trail"
                    else:
                        trigger_source = "both"
                exit_date = day_str
                exit_reason = "MOC close-fill proxy: close at/below stop"
                cash += shares * close * (1.0 - slippage_rate)
                shares = 0.0
                holding = False
                exit_count += 1
                pending_restores = []

        if holding:
            # Restore any earnings reduction due at this close.
            remaining: list[dict[str, Any]] = []
            for item in pending_restores:
                if item["restore_idx"] == i:
                    shares += item["cash"] / (close * (1.0 + slippage_rate))
                    cash -= item["cash"]
                else:
                    remaining.append(item)
            pending_restores = remaining

            # Earnings de-risking at the filing-date close.
            if (
                earnings_mode == "reduce_half"
                and day_str in earn_set
                and i + 1 < len(days)
                and shares > 0
            ):
                sold_shares = shares * earnings_reduce_fraction
                proceeds = sold_shares * close * (1.0 - slippage_rate)
                shares -= sold_shares
                cash += proceeds
                pending_restores.append(
                    {"restore_idx": i + 1, "cash": proceeds}
                )
                earnings_events += 1

        if not holding:
            if (
                max_reentries > 0
                and reentry_ma
                and len(reentry_dates) < max_reentries
                and cash > 0
                and i + 1 < len(days)
            ):
                ma_val = (
                    float(ma_series.at[day])
                    if ma_series is not None and pd.notna(ma_series.at[day])
                    else float("nan")
                )
                if np.isfinite(ma_val) and close > ma_val:
                    shares = cash / (close * (1.0 + slippage_rate))
                    cash = 0.0
                    holding = True
                    peak = close
                    gate_price = close * (1.0 - gate_pct)
                    reentry_dates.append(day_str)

        if holding:
            equity[day] = shares * close + cash
        else:
            equity[day] = cash

    last_close = float(data.at[days[-1], "close"])
    if holding:
        if exit_date is None:
            exit_date = days[-1].date().isoformat()
            exit_reason = "month-end close"
        final_equity = shares * last_close * (1.0 - slippage_rate) + cash
    else:
        final_equity = cash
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
        "reentry_count": len(reentry_dates),
        "reentry_dates": ",".join(reentry_dates),
        "exit_count": exit_count,
        "earnings_events": earnings_events,
        "stop_variant": "ewma_moc_single_stock",
    }


def build_single_stock_pool(
    symbols: list[str] | tuple[str, ...],
    *,
    frames: dict[str, pd.DataFrame],
    start_date: str = DEFAULT_START,
    validation_end: str = DEFAULT_VALIDATION_END,
    confs: tuple[float, ...] = SINGLE_STOCK_CONFS,
    ks: tuple[int, ...] = SINGLE_STOCK_KS,
    reentry_ma: int | None = None,
    max_reentries: int = 0,
    earnings_mode: str = "none",
    earnings_reduce_fraction: float = 0.5,
    earnings_widen_mult: float = 1.5,
    slippage_bps: float = 0.0,
) -> pd.DataFrame:
    """Precompute sleeve results for all symbols, periods and candidates."""
    rows: list[dict[str, Any]] = []
    max_period = pd.Timestamp(validation_end).to_period("M")
    for sym in symbols:
        if sym not in frames:
            continue
        bars = frames[sym]
        sigma = compute_prior_ewma_sigma(bars, window=126, span=5)
        norm = normalize_daily_bars(bars)
        idx = norm.index
        for period in pd.period_range(
            pd.Timestamp(start_date), pd.Timestamp(validation_end), freq="M"
        ):
            end_period = period + 2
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
            for conf in confs:
                try:
                    gate_pct = 100.0 * compute_prior_var_loss_pct(
                        bars,
                        start_days[0],
                        lookback_months=6,
                        horizon_months=1,
                        confidence=conf,
                        method="historical",
                    )
                except ValueError:
                    continue
                for k in ks:
                    try:
                        result = simulate_single_stock_sleeve(
                            bars,
                            sigma,
                            month_days,
                            k=float(k),
                            slippage_bps=slippage_bps,
                            entry_loss_gate_pct=gate_pct,
                            reentry_ma=reentry_ma,
                            max_reentries=max_reentries,
                            earnings_dates=EARNINGS_DATES.get(sym),
                            earnings_mode=earnings_mode,
                            earnings_reduce_fraction=earnings_reduce_fraction,
                            earnings_widen_mult=earnings_widen_mult,
                        )
                    except ValueError:
                        continue
                    rows.append(
                        {
                            "symbol": sym,
                            "period": str(period),
                            "end_period": str(end_period),
                            "var_conf": float(conf),
                            "k": int(k),
                            "risk_budget_pct": gate_pct,
                            **result,
                        }
                    )
    return pd.DataFrame(rows)


def purged_peer_walk_forward(
    pool: pd.DataFrame,
    *,
    target_symbol: str = "MU",
    peer_symbols: tuple[str, ...] | list[str] | None = None,
    min_cal_windows: int = 6,
    purge_months: int = 3,
) -> pd.DataFrame:
    """Expand walk-forward folds with a purge gap and optional peer pooling."""
    if pool.empty:
        return pd.DataFrame()
    peers = list(peer_symbols) if peer_symbols is not None else [target_symbol]
    target_pool = pool[pool["symbol"] == target_symbol]
    periods = sorted(target_pool["period"].unique())
    end_by_period = (
        target_pool.drop_duplicates("period")
        .set_index("period")["end_period"]
        .to_dict()
    )
    rows: list[dict[str, Any]] = []
    for val_period in periods:
        val_p = pd.Period(val_period, freq="M")
        cal_periods: list[str] = []
        for period in periods:
            if period == val_period:
                continue
            end_p = pd.Period(end_by_period[period], freq="M")
            if (val_p - end_p).n - 1 >= purge_months:
                cal_periods.append(period)
        if len(cal_periods) < min_cal_windows:
            continue
        cal = pool[
            pool["symbol"].isin(peers)
            & pool["period"].isin(cal_periods)
        ]
        cal_mean = (
            cal.groupby(["var_conf", "k"], as_index=False)["total_return_pct"]
            .mean()
            .sort_values(
                ["total_return_pct", "k", "var_conf"],
                ascending=[False, True, True],
            )
        )
        if cal_mean.empty:
            continue
        sel = cal_mean.iloc[0]
        val_match = target_pool[
            (target_pool["period"] == val_period)
            & (target_pool["var_conf"] == sel["var_conf"])
            & (target_pool["k"] == sel["k"])
        ]
        if val_match.empty:
            continue
        val = val_match.iloc[0]
        rows.append(
            {
                "symbol": target_symbol,
                "fold": val_period,
                "val_period": val_period,
                "sel_var_conf": float(sel["var_conf"]),
                "sel_k": int(sel["k"]),
                "cal_mean_ret": float(sel["total_return_pct"]),
                "cal_periods": len(cal_periods),
                "cal_sleeves": int(len(cal)),
                "peer_symbols": ",".join(peers),
                "val_total_return_pct": float(val["total_return_pct"]),
                "val_buy_hold_return_pct": float(
                    val["buy_hold_return_pct"]
                ),
                "val_excess_return_pct": float(val["excess_return_pct"]),
                "val_mdd": float(val["max_drawdown_pct"]),
                "val_bh_mdd": float(val["buy_hold_mdd_pct"]),
                "triggered": bool(val["triggered"]),
                "trigger_source": (
                    val["trigger_source"]
                    if pd.notna(val["trigger_source"])
                    else None
                ),
                "reentry_count": int(val["reentry_count"]),
                "earnings_events": int(val["earnings_events"]),
            }
        )
    return pd.DataFrame(rows)


def select_oos_model(
    rounds: pd.DataFrame,
    pool: pd.DataFrame,
    *,
    target_symbol: str = "MU",
) -> tuple[float, int, dict[str, Any]]:
    """Pick the OOS model from calibration-eligible candidates.

    Candidates eligibility comes from the purged walk-forward calibration: a
    candidate must have been selected in at least one fold. Among those
    eligible candidates, compare mean validation excess return across **all**
    validation folds (so every eligible candidate is scored on the same path),
    tie-breaking by selection count, lower ``k``, then lower VaR confidence.
    """
    if rounds.empty:
        raise ValueError("No validation folds to select from.")
    folds = sorted(rounds["val_period"].unique())
    eligible = rounds[["sel_var_conf", "sel_k"]].drop_duplicates()
    eligible.columns = ["var_conf", "k"]
    n_selected = (
        rounds.groupby(["sel_var_conf", "sel_k"])
        .size()
        .rename("n_selected")
        .reset_index()
        .rename(columns={"sel_var_conf": "var_conf", "sel_k": "k"})
    )
    val = pool[
        (pool["symbol"] == target_symbol)
        & (pool["period"].isin(folds))
        & (pool["var_conf"].isin(eligible["var_conf"]))
        & (pool["k"].isin(eligible["k"]))
    ]
    cand = (
        val.groupby(["var_conf", "k"], as_index=False)
        .agg(
            val_excess=("excess_return_pct", "mean"),
            val_ret=("total_return_pct", "mean"),
            val_bh=("buy_hold_return_pct", "mean"),
            n_folds=("period", "nunique"),
        )
        .merge(eligible, on=["var_conf", "k"], how="inner")
        .merge(n_selected, on=["var_conf", "k"], how="left")
        .sort_values(
            ["val_excess", "n_selected", "k", "var_conf"],
            ascending=[False, False, True, True],
        )
    )
    top = cand.iloc[0]
    return float(top["var_conf"]), int(top["k"]), {
        "n_selected": int(top["n_selected"]),
        "val_excess": float(top["val_excess"]),
        "val_ret": float(top["val_ret"]),
        "val_bh": float(top["val_bh"]),
    }


def run_variant(
    *,
    frames: dict[str, pd.DataFrame],
    target: str = "MU",
    peers: tuple[str, ...] = PEER_SYMBOLS,
    confs: tuple[float, ...] = SINGLE_STOCK_CONFS,
    ks: tuple[int, ...] = SINGLE_STOCK_KS,
    peer_pooled: bool = True,
    reentry_ma: int | None = None,
    max_reentries: int = 0,
    earnings_mode: str = "none",
    earnings_reduce_fraction: float = 0.5,
    earnings_widen_mult: float = 1.5,
    slippage_bps: float = 0.0,
) -> dict[str, Any]:
    """Build pool, validate, select a model and evaluate the fixed OOS."""
    all_symbols = tuple(dict.fromkeys((target, *peers)))
    pool = build_single_stock_pool(
        all_symbols,
        frames=frames,
        confs=confs,
        ks=ks,
        reentry_ma=reentry_ma,
        max_reentries=max_reentries,
        earnings_mode=earnings_mode,
        earnings_reduce_fraction=earnings_reduce_fraction,
        earnings_widen_mult=earnings_widen_mult,
        slippage_bps=slippage_bps,
    )
    val_peers = peers if peer_pooled else (target,)
    rounds = purged_peer_walk_forward(
        pool,
        target_symbol=target,
        peer_symbols=val_peers,
    )
    conf, k, sel_info = select_oos_model(rounds, pool, target_symbol=target)
    oos_pool = build_single_stock_pool(
        (target,),
        frames=frames,
        start_date=DEFAULT_OOS_START,
        validation_end=DEFAULT_OOS_END,
        confs=(conf,),
        ks=(k,),
        reentry_ma=reentry_ma,
        max_reentries=max_reentries,
        earnings_mode=earnings_mode,
        earnings_reduce_fraction=earnings_reduce_fraction,
        earnings_widen_mult=earnings_widen_mult,
        slippage_bps=slippage_bps,
    )
    return {
        "rounds": rounds,
        "conf": conf,
        "k": k,
        "sel_info": sel_info,
        "oos": oos_pool,
        "pool": pool,
    }


def summarize_variant(name: str, result: dict[str, Any]) -> None:
    rounds = result["rounds"]
    oos = result["oos"]
    ex = rounds["val_excess_return_pct"]
    print(f"\n== {name} ==")
    print(
        f"  selected: VaR {result['conf']:.1%}, k={result['k']} "
        f"(selected in {result['sel_info']['n_selected']}/{len(rounds)} folds; "
        f"mean selected-fold val excess "
        f"{result['sel_info']['val_excess']:+.2f} pp)"
    )
    print(
        f"  validation: stop={rounds.val_total_return_pct.mean():+.2f}% "
        f"B&H={rounds.val_buy_hold_return_pct.mean():+.2f}% "
        f"excess={ex.mean():+.2f}pp "
        f"beat/tie/lose={int((ex > 0.01).sum())}/"
        f"{int((ex.abs() <= 0.01).sum())}/{int((ex < -0.01).sum())} "
        f"MDD={rounds.val_mdd.mean():.2f}/{rounds.val_bh_mdd.mean():.2f}"
    )
    print(
        f"  validation triggers={rounds.triggered.sum()}/{len(rounds)} "
        f"reentries={rounds.reentry_count.sum()} "
        f"earnings_events={rounds.earnings_events.sum()}"
    )
    if not oos.empty:
        r = oos.iloc[0]
        print(
            f"  OOS: stop={r.total_return_pct:+.2f}% "
            f"B&H={r.buy_hold_return_pct:+.2f}% "
            f"excess={r.excess_return_pct:+.2f}pp "
            f"MDD={r.max_drawdown_pct:.2f}/{r.buy_hold_mdd_pct:.2f} "
            f"trigger={bool(r.triggered)} source={r.trigger_source} "
            f"exit={r.exit_date} reentries={int(r.reentry_count)} "
            f"earnings_events={int(r.earnings_events)}"
        )
    print(f"  folds:\n{rounds[['fold','sel_var_conf','sel_k','val_total_return_pct','val_buy_hold_return_pct','val_excess_return_pct','trigger_source']].to_string(index=False)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", default="MU")
    parser.add_argument("--peers", default=",".join(PEER_SYMBOLS))
    parser.add_argument("--reentry-ma", type=int, default=0)
    parser.add_argument("--max-reentries", type=int, default=0)
    parser.add_argument(
        "--earnings-mode",
        choices=["none", "reduce_half", "widen_stop"],
        default="none",
    )
    parser.add_argument("--peer-pooled", action="store_true")
    parser.add_argument("--slippage-bps", type=float, default=0.0)
    parser.add_argument("--output-prefix", default="")
    args = parser.parse_args()

    symbols = [s.strip().upper() for s in args.peers.split(",") if s.strip()]
    if args.symbol not in symbols:
        symbols.insert(0, args.symbol)
    frames, _ = fetch_alpaca_bars(
        symbols,
        "2025-01-01",
        "2026-12-29",
        warmup_days=425,
        save_parquet=False,
    )
    result = run_variant(
        frames=frames,
        target=args.symbol,
        peers=tuple(symbols),
        peer_pooled=args.peer_pooled,
        reentry_ma=args.reentry_ma or None,
        max_reentries=args.max_reentries,
        earnings_mode=args.earnings_mode or "none",
        slippage_bps=args.slippage_bps,
    )
    summarize_variant(f"{args.symbol} single-stock run", result)
    if args.output_prefix:
        prefix = Path(args.output_prefix)
        result["rounds"].to_csv(
            prefix.with_name(prefix.name + "_rounds.csv"), index=False
        )
        result["oos"].to_csv(
            prefix.with_name(prefix.name + "_oos.csv"), index=False
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
