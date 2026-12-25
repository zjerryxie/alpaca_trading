"""Lookahead-free 4-Hour / Daily Multi-Timeframe backtest and evidence engine.

Decisions made at the close of 4H bar ``T`` execute at bar ``T+1`` open with
slippage. Protective ATR stop-losses and optional take-profit limits are
evaluated conservatively on subsequent bars (gap-downs fill at ``open``; if
both stop and target fall inside the same bar, stop-loss triggers first).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from research.strategies.mtf_rsi_pullback.config import MTFRSIPullbackConfig
from research.strategies.mtf_rsi_pullback.strategy import MTFRSIPullbackStrategy

DEFAULT_BPS_LEVELS: tuple[float, ...] = (0.0, 5.0, 10.0, 25.0)


@dataclass
class MTFTradeRecord:
    symbol: str
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    entry_price: float
    exit_price: float
    shares: float
    pnl: float
    return_pct: float
    exit_reason: str  # "stop_loss", "trailing_stop", "take_profit", "rsi_exit", "end_of_test"


@dataclass
class MTFBacktestReport:
    strategy: str
    initial_capital: float
    final_equity: float
    total_return_pct: float
    sharpe_ratio: float
    max_drawdown_pct: float
    total_trades: int
    win_rate_pct: float
    profit_factor: float | None
    max_concurrent_positions: int
    benchmark_symbol: str | None = None
    benchmark_return_pct: float | None = None
    excess_return_pct: float | None = None
    trades: list[MTFTradeRecord] = field(default_factory=list)


@dataclass
class _OpenPosition:
    symbol: str
    shares: float
    entry_time: pd.Timestamp
    entry_price: float
    stop_price: float | None
    take_profit_price: float | None
    highest_high: float


def _daily_sharpe(equity_series: pd.Series) -> float:
    if len(equity_series) < 2:
        return 0.0
    daily_eq = equity_series.resample("1D").last().dropna()
    returns = daily_eq.pct_change().dropna()
    if len(returns) < 2 or returns.std() == 0:
        return 0.0
    return float((returns.mean() / returns.std()) * np.sqrt(252))


def _benchmark_metrics(
    benchmark_df: pd.DataFrame | None,
    benchmark_symbol: str | None,
    index: pd.DatetimeIndex,
    total_return_pct: float,
) -> tuple[str | None, float | None, float | None]:
    if benchmark_df is None or len(benchmark_df) < 2:
        return None, None, None
    bench = benchmark_df.copy()
    idx = pd.DatetimeIndex(bench.index)
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    else:
        idx = idx.tz_convert("UTC")
    bench.index = idx
    bench_close = bench["close"].astype(float).sort_index().reindex(index, method="ffill").bfill()
    if len(bench_close) < 2 or bench_close.iloc[0] <= 0 or pd.isna(bench_close.iloc[0]):
        return None, None, None
    bench_ret = float(bench_close.iloc[-1] / bench_close.iloc[0] - 1.0) * 100.0
    return benchmark_symbol, round(bench_ret, 2), round(total_return_pct - bench_ret, 2)


class MTFBacktestEngine:
    """Portfolio & single-symbol simulator for the Daily Trend + 4H RSI strategy."""

    def __init__(
        self,
        cfg: MTFRSIPullbackConfig | None = None,
        initial_capital: float = 25_000.0,
        slippage_bps: float | None = None,
    ) -> None:
        self.cfg = cfg or MTFRSIPullbackConfig()
        self.cfg.validate()
        if initial_capital <= 0:
            raise ValueError("initial_capital must be positive.")
        self.initial_capital = float(initial_capital)
        bps = self.cfg.slippage_bps if slippage_bps is None else float(slippage_bps)
        if bps < 0:
            raise ValueError("slippage_bps must be non-negative.")
        self.slippage_rate = bps / 10_000.0

    def _compute_entry_levels(self, fill_price: float, atr_val: float) -> tuple[float | None, float | None]:
        stop_price: float | None = None
        if not np.isnan(atr_val) and atr_val > 0:
            raw = fill_price - self.cfg.atr_stop_multiplier * atr_val
            if raw > 0:
                stop_price = raw
        tp_price: float | None = None
        if self.cfg.take_profit_pct is not None:
            tp_price = fill_price * (1.0 + self.cfg.take_profit_pct)
        elif self.cfg.atr_take_profit_multiplier is not None and not np.isnan(atr_val) and atr_val > 0:
            tp_price = fill_price + self.cfg.atr_take_profit_multiplier * atr_val
        return stop_price, tp_price

    def run_portfolio(
        self,
        daily_data: dict[str, pd.DataFrame],
        four_hr_data: dict[str, pd.DataFrame],
        strategy: MTFRSIPullbackStrategy | None = None,
        benchmark_df: pd.DataFrame | None = None,
        benchmark_symbol: str | None = None,
        start_time: pd.Timestamp | None = None,
    ) -> MTFBacktestReport:
        """Simulate portfolio trading across all symbols with max-positions cap."""
        strat = strategy or MTFRSIPullbackStrategy(self.cfg)
        evaluated: dict[str, pd.DataFrame] = {}
        for sym in sorted(set(daily_data) & set(four_hr_data)):
            try:
                frame = strat.evaluate_symbol(daily_data[sym], four_hr_data[sym])
            except ValueError:
                continue
            if start_time is not None:
                frame = frame.loc[frame.index >= start_time].copy()
            if len(frame) >= 2:
                evaluated[sym] = frame

        if not evaluated:
            raise ValueError("No symbols had sufficient data to backtest.")

        timeline = sorted({ts for df in evaluated.values() for ts in df.index})
        index = pd.DatetimeIndex(timeline, tz="UTC")

        cash = float(self.initial_capital)
        positions: dict[str, _OpenPosition] = {}
        pending_entries: dict[str, float] = {}  # symbol -> atr at decision bar
        pending_exits: set[str] = set()
        last_known_close: dict[str, float] = {}
        trades: list[MTFTradeRecord] = []
        equity_curve: list[float] = []

        for ts in index:
            # 1. Execute pending RSI exits at this bar's open.
            for sym in sorted(list(pending_exits)):
                if sym in positions and sym in evaluated and ts in evaluated[sym].index:
                    row = evaluated[sym].loc[ts]
                    open_px = float(row["open"])
                    fill_px = open_px * (1.0 - self.slippage_rate)
                    pos = positions.pop(sym)
                    proceeds = pos.shares * fill_px
                    cash += proceeds
                    cost_basis = pos.shares * pos.entry_price
                    pnl = proceeds - cost_basis
                    ret_pct = (fill_px / pos.entry_price - 1.0) * 100.0
                    trades.append(
                        MTFTradeRecord(
                            symbol=sym,
                            entry_time=pos.entry_time,
                            exit_time=ts,
                            entry_price=round(pos.entry_price, 4),
                            exit_price=round(fill_px, 4),
                            shares=round(pos.shares, 6),
                            pnl=round(pnl, 2),
                            return_pct=round(ret_pct, 2),
                            exit_reason="rsi_exit",
                        )
                    )
                pending_exits.discard(sym)

            # 2. Check intra-bar stop-loss & take-profit on open positions.
            for sym in sorted(list(positions)):
                if sym not in evaluated or ts not in evaluated[sym].index:
                    continue
                row = evaluated[sym].loc[ts]
                open_px = float(row["open"])
                high_px = float(row["high"])
                low_px = float(row["low"])
                pos = positions[sym]

                exit_px: float | None = None
                exit_reason: str | None = None

                # Conservative ordering: stop-loss checked before take-profit.
                if pos.stop_price is not None and low_px <= pos.stop_price:
                    raw_exit = min(open_px, pos.stop_price)
                    exit_px = raw_exit * (1.0 - self.slippage_rate)
                    exit_reason = "trailing_stop" if self.cfg.trailing_atr_multiplier else "stop_loss"
                elif pos.take_profit_price is not None and high_px >= pos.take_profit_price:
                    raw_exit = max(open_px, pos.take_profit_price)
                    exit_px = raw_exit * (1.0 - self.slippage_rate)
                    exit_reason = "take_profit"

                if exit_px is not None and exit_reason is not None:
                    positions.pop(sym)
                    proceeds = pos.shares * exit_px
                    cash += proceeds
                    pnl = proceeds - (pos.shares * pos.entry_price)
                    ret_pct = (exit_px / pos.entry_price - 1.0) * 100.0
                    trades.append(
                        MTFTradeRecord(
                            symbol=sym,
                            entry_time=pos.entry_time,
                            exit_time=ts,
                            entry_price=round(pos.entry_price, 4),
                            exit_price=round(exit_px, 4),
                            shares=round(pos.shares, 6),
                            pnl=round(pnl, 2),
                            return_pct=round(ret_pct, 2),
                            exit_reason=exit_reason,
                        )
                    )
                else:
                    pos.highest_high = max(pos.highest_high, high_px)
                    if self.cfg.trailing_atr_multiplier is not None:
                        atr_val = float(row["atr_14"]) if pd.notna(row["atr_14"]) else float("nan")
                        if not np.isnan(atr_val) and atr_val > 0:
                            trail = pos.highest_high - self.cfg.trailing_atr_multiplier * atr_val
                            if pos.stop_price is None or trail > pos.stop_price:
                                pos.stop_price = trail

            # 3. Execute pending entries at this bar's open up to max_concurrent_positions.
            if pending_entries:
                # Estimate current equity at bar open to size slots evenly.
                open_nav = cash
                for sym, pos in positions.items():
                    px = (
                        float(evaluated[sym].loc[ts, "open"])
                        if ts in evaluated[sym].index
                        else last_known_close.get(sym, pos.entry_price)
                    )
                    open_nav += pos.shares * px

                investable_nav = open_nav * (1.0 - self.cfg.cash_buffer_weight)
                slot_dollars = investable_nav / self.cfg.max_concurrent_positions

                for sym in list(pending_entries):
                    if len(positions) >= self.cfg.max_concurrent_positions:
                        break
                    if sym in positions or sym not in evaluated or ts not in evaluated[sym].index:
                        continue
                    row = evaluated[sym].loc[ts]
                    open_px = float(row["open"])
                    if open_px <= 0 or np.isnan(open_px):
                        continue
                    fill_px = open_px * (1.0 + self.slippage_rate)
                    alloc = min(slot_dollars, cash)
                    if alloc < 1.0:
                        continue
                    shares = alloc / fill_px
                    cash -= shares * fill_px
                    stop_px, tp_px = self._compute_entry_levels(fill_px, pending_entries[sym])
                    positions[sym] = _OpenPosition(
                        symbol=sym,
                        shares=shares,
                        entry_time=ts,
                        entry_price=fill_px,
                        stop_price=stop_px,
                        take_profit_price=tp_px,
                        highest_high=float(row["high"]),
                    )
                pending_entries.clear()

            # 4. Mark-to-market at bar close and collect next-bar signals.
            bar_candidates: list[tuple[float, str, float]] = []
            for sym, df in evaluated.items():
                if ts not in df.index:
                    continue
                row = df.loc[ts]
                last_known_close[sym] = float(row["close"])

                if sym in positions:
                    if bool(row["overbought_exit"]) or int(row["signal"]) == -1:
                        pending_exits.add(sym)
                else:
                    if int(row["signal"]) == 1:
                        atr_val = float(row["atr_14"]) if pd.notna(row["atr_14"]) else float("nan")
                        rsi_prev = float(row["prev_rsi_4h"]) if pd.notna(row["prev_rsi_4h"]) else 50.0
                        bar_candidates.append((rsi_prev, sym, atr_val))

            # Deterministic priority: deepest prior pullback first, then symbol name.
            for _, sym, atr_val in sorted(bar_candidates, key=lambda item: (item[0], item[1])):
                pending_entries[sym] = atr_val

            mtm = cash + sum(
                pos.shares * last_known_close.get(sym, pos.entry_price)
                for sym, pos in positions.items()
            )
            equity_curve.append(mtm)

        equity_series = pd.Series(equity_curve, index=index)
        final_equity = float(equity_series.iloc[-1])
        total_return_pct = (final_equity / self.initial_capital - 1.0) * 100.0
        sharpe = _daily_sharpe(equity_series)
        running_max = equity_series.cummax()
        max_dd = float(((equity_series - running_max) / running_max).min() * 100.0)

        wins = [t.pnl for t in trades if t.pnl > 0]
        losses = [-t.pnl for t in trades if t.pnl < 0]
        win_rate = (len(wins) / len(trades) * 100.0) if trades else 0.0
        profit_factor = round(sum(wins) / sum(losses), 2) if losses and sum(losses) > 0 else None

        bench_sym, bench_ret, excess = _benchmark_metrics(
            benchmark_df, benchmark_symbol, index, total_return_pct
        )

        return MTFBacktestReport(
            strategy=strat.name,
            initial_capital=round(self.initial_capital, 2),
            final_equity=round(final_equity, 2),
            total_return_pct=round(total_return_pct, 2),
            sharpe_ratio=round(sharpe, 2),
            max_drawdown_pct=round(max_dd, 2),
            total_trades=len(trades),
            win_rate_pct=round(win_rate, 2),
            profit_factor=profit_factor,
            max_concurrent_positions=self.cfg.max_concurrent_positions,
            benchmark_symbol=bench_sym,
            benchmark_return_pct=bench_ret,
            excess_return_pct=excess,
            trades=trades,
        )


def run_mtf_evidence(
    daily_data: dict[str, pd.DataFrame],
    four_hr_data: dict[str, pd.DataFrame],
    cfg: MTFRSIPullbackConfig | None = None,
    initial_capital: float = 25_000.0,
    bps_levels: tuple[float, ...] = DEFAULT_BPS_LEVELS,
    benchmark_df: pd.DataFrame | None = None,
) -> dict[str, object]:
    """Run positional OOS split + slippage sweep with frozen parameters.

    Daily bars prior to the OOS split timestamp are retained solely for
    indicator warmup (200-SMA / 50-EMA), while all OOS trade evaluation and
    equity accounting occur strictly on the OOS 4-Hour bars.
    """
    config = cfg or MTFRSIPullbackConfig()
    config.validate()
    strat = MTFRSIPullbackStrategy(config)

    all_4h_ts = sorted({ts for df in four_hr_data.values() for ts in pd.DatetimeIndex(df.index)})
    if len(all_4h_ts) < 10:
        raise ValueError("Need at least 10 4-Hour timestamps across universe for OOS split.")
    n_oos = max(2, min(len(all_4h_ts) - 2, int(round(len(all_4h_ts) * config.oos_split_ratio))))
    split_ts = pd.Timestamp(all_4h_ts[-n_oos])
    if split_ts.tzinfo is None:
        split_ts = split_ts.tz_localize("UTC")
    else:
        split_ts = split_ts.tz_convert("UTC")

    is_4h = {sym: df.loc[df.index < split_ts].copy() for sym, df in four_hr_data.items()}
    is_daily = {sym: df.loc[df.index < split_ts].copy() for sym, df in daily_data.items()}

    base_engine = MTFBacktestEngine(config, initial_capital=initial_capital)
    in_sample = base_engine.run_portfolio(
        is_daily,
        is_4h,
        strategy=strat,
        benchmark_df=benchmark_df,
        benchmark_symbol=config.benchmark_symbol,
    )
    out_of_sample = base_engine.run_portfolio(
        daily_data,
        four_hr_data,
        strategy=strat,
        benchmark_df=benchmark_df,
        benchmark_symbol=config.benchmark_symbol,
        start_time=split_ts,
    )

    sweep: list[tuple[float, MTFBacktestReport]] = []
    for bps in bps_levels:
        sweep_engine = MTFBacktestEngine(config, initial_capital=initial_capital, slippage_bps=bps)
        rep = sweep_engine.run_portfolio(
            daily_data,
            four_hr_data,
            strategy=strat,
            benchmark_df=benchmark_df,
            benchmark_symbol=config.benchmark_symbol,
            start_time=split_ts,
        )
        sweep.append((bps, rep))

    return {
        "split_timestamp": split_ts.isoformat(),
        "in_sample": in_sample,
        "out_of_sample": out_of_sample,
        "slippage_sweep": sweep,
        "oos_ratio": config.oos_split_ratio,
        "in_sample_bars": len(all_4h_ts) - n_oos,
        "out_of_sample_bars": n_oos,
    }
