"""Research prototype: Two-Tranche Adjustable Trailing Stop strategy for 3x ETFs.

Designed for staging in `research/strategies/two_tranche_adjustable_stop.py` inside
`zjerryxie/alpaca_trading`.

Implements:
1. A broker-agnostic strategy interface compatible with `core/contracts.py`
   (`SignalStrategy` / `PortfolioStrategy` style weight & signal generation)
   while encapsulating the exact intrabar two-tranche state machine used in
   the live TECL and TQQQ setups:
   - Tranche A (OCA Profit-Taker + Fixed Downside Stop): ~50% weight.
   - Tranche B (Adjustable Trailing Stop Runner): ~50% weight; holds a fixed
     downside stop until `trigger_price` is reached, then converts into a
     trailing stop (`trail_pct`, default 20%) with an initial floor at
     `trigger_price * (1 - trail_pct)`.
2. A self-contained intrabar backtest & parameter-sweep runner (compatible with
   OHLCV DataFrames from `core/data.py` Parquet cache or Alpaca bars) with
   conservative stop-first intrabar conflict resolution.
3. A cash-distribution credit table keyed by symbol and ex-date. Stops,
   targets and trailing triggers use the raw (split-adjusted, not
   dividend-adjusted) OHLC bars, matching how live GTC stop prices behave,
   while total return credits cash distributions when a tranche is held across
   an ex-dividend date (including when the ex-date gap triggers the stop).

The strategy implements both ``core.contracts.BaseStrategy``
(``generate_signals``) and ``core.contracts.PortfolioStrategy``
(``target_weights``), while remaining broker-agnostic. It is a research
prototype only and is not wired into paper or live execution.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any, Dict, List, Optional, Tuple
import math
import pandas as pd

from core.contracts import BaseStrategy, PortfolioStrategy, validate_weights


@dataclass(frozen=True)
class TwoTrancheParams:
    """Frozen parameters matching the live TECL and TQQQ order setups."""

    symbol: str
    tranche_a_weight: float = 0.50       # OCA Profit-Taker + Stop tranche
    tranche_b_weight: float = 0.50       # Adjustable Trailing Stop runner
    stop_a_pct: float = 0.16             # Fixed stop % below entry (Tranche A)
    stop_b_pct: float = 0.165            # Initial fixed stop % below entry (Tranche B)
    target_pct: float = 0.2712           # Profit-taker limit & conversion trigger (+27.12%)
    trail_pct: float = 0.20              # Post-trigger trailing stop % (20.0%)
    slippage_bps: float = 5.0            # Conservative slippage on stop fills (5 bps)
    entry_sma_fast: int = 10             # Optional trend entry filter for multi-trade backtests
    entry_sma_slow: int = 30

    def validate(self) -> None:
        if not math.isclose(self.tranche_a_weight + self.tranche_b_weight, 1.0, rel_tol=1e-6):
            raise ValueError("tranche_a_weight + tranche_b_weight must equal 1.0")
        if not (0.0 < self.stop_a_pct < 1.0 and 0.0 < self.stop_b_pct < 1.0):
            raise ValueError("stop percentages must be between 0 and 1")
        if self.target_pct <= 0.0 or not (0.0 < self.trail_pct < 1.0):
            raise ValueError("target_pct must be > 0 and trail_pct must be in (0, 1)")


@dataclass(frozen=True)
class CashDistribution:
    """Cash distribution paid per share on an ex-dividend/ex-distribution date."""

    ex_date: date
    amount_per_share: float

    def validate(self) -> None:
        if not isinstance(self.ex_date, date):
            raise ValueError("ex_date must be a datetime.date")
        if not math.isfinite(self.amount_per_share) or self.amount_per_share <= 0.0:
            raise ValueError("amount_per_share must be positive and finite")


# 2026 TECL distributions (ex-dates). June/September are small quarterly
# payouts; the December short-term capital gains distribution is large enough
# to mechanically drop the ex-date open while still paying cash to holders.
TECL_DISTRIBUTIONS: Tuple[CashDistribution, ...] = (
    CashDistribution(ex_date=date(2026, 6, 23), amount_per_share=0.2093),
    CashDistribution(ex_date=date(2026, 9, 22), amount_per_share=0.2093),
    CashDistribution(ex_date=date(2026, 12, 10), amount_per_share=19.56162),
)

# 2026 TQQQ quarterly regular income distributions (four payouts; no 2026
# year-end capital gains distribution).
TQQQ_DISTRIBUTIONS: Tuple[CashDistribution, ...] = (
    CashDistribution(ex_date=date(2026, 3, 25), amount_per_share=0.071616),
    CashDistribution(ex_date=date(2026, 6, 24), amount_per_share=0.171229),
    CashDistribution(ex_date=date(2026, 9, 23), amount_per_share=0.156012),
    CashDistribution(ex_date=date(2026, 12, 23), amount_per_share=0.194707),
)

CASH_DISTRIBUTIONS: Dict[str, Tuple[CashDistribution, ...]] = {
    "TECL": TECL_DISTRIBUTIONS,
    "TQQQ": TQQQ_DISTRIBUTIONS,
}


# Preset configurations calibrated to the exact TECL and TQQQ live orders
TECL_LIVE_PRESET = TwoTrancheParams(
    symbol="TECL",
    tranche_a_weight=700.0 / 1253.0,     # 700 shares OCA ($75.00 stop / $113.14 limit)
    tranche_b_weight=553.0 / 1253.0,     # 553 shares Adjustable ($74.50 -> $113.14 -> 20% trail)
    stop_a_pct=1.0 - (75.00 / 89.00),    # ~15.73% below $89.00 reference entry
    stop_b_pct=1.0 - (74.50 / 89.00),    # ~16.29% below $89.00 reference entry
    target_pct=(113.14 / 89.00) - 1.0,   # +27.12% ($113.14)
    trail_pct=0.20,                      # 20.0% trail -> $90.51 initial floor
)

TQQQ_LIVE_PRESET = TwoTrancheParams(
    symbol="TQQQ",
    tranche_a_weight=1000.0 / 2003.0,    # 1,000 shares OCA ($42.50 stop / $65.39 limit)
    tranche_b_weight=1003.0 / 2003.0,    # 1,003 shares Adjustable ($42.40 -> $65.39 -> 20% trail)
    stop_a_pct=1.0 - (42.50 / 51.44),    # ~17.38% below $51.44 avg cost
    stop_b_pct=1.0 - (42.40 / 51.44),    # ~17.57% below $51.44 avg cost
    target_pct=(65.39 / 51.44) - 1.0,    # +27.12% ($65.39)
    trail_pct=0.20,                      # 20.0% trail -> $52.31 initial floor
)


@dataclass
class TrancheState:
    """Tracks live intrabar state for a single position lifecycle."""

    entry_time: Any
    entry_price: float
    a_open: bool = True
    b_open: bool = True
    b_trailing: bool = False
    b_peak: float = 0.0
    a_exit_price: Optional[float] = None
    a_exit_time: Any = None
    a_exit_reason: Optional[str] = None
    b_exit_price: Optional[float] = None
    b_exit_time: Any = None
    b_exit_reason: Optional[str] = None
    a_distributions: float = 0.0
    b_distributions: float = 0.0


class TwoTrancheAdjustableStopStrategy(BaseStrategy, PortfolioStrategy):
    """Broker-agnostic strategy prototype matching `core/contracts.py` conventions."""

    def __init__(
        self,
        params: TwoTrancheParams,
        distributions: Optional[Tuple[CashDistribution, ...]] = None,
    ) -> None:
        params.validate()
        if distributions is None:
            distributions = CASH_DISTRIBUTIONS.get(params.symbol.strip().upper(), ())
        seen_dates = set()
        for distribution in distributions:
            distribution.validate()
            if distribution.ex_date in seen_dates:
                raise ValueError(
                    f"Duplicate cash distribution ex_date: {distribution.ex_date}"
                )
            seen_dates.add(distribution.ex_date)
        self.distributions = tuple(sorted(distributions, key=lambda item: item.ex_date))
        self.params = params
        super().__init__(name=f"two_tranche_adj_stop_{params.symbol.lower()}")

    def _apply_stop_slippage(self, raw_price: float) -> float:
        return raw_price * (1.0 - self.params.slippage_bps / 10_000.0)

    def generate_signals(self, bars: pd.DataFrame) -> pd.DataFrame:
        """Signal-contract helper: emits entry signals (1), exit signals (-1), and active weight."""
        df = bars.copy()
        df.columns = [c.lower() for c in df.columns]
        fast = df["close"].rolling(self.params.entry_sma_fast).mean()
        slow = df["close"].rolling(self.params.entry_sma_slow).mean()
        raw_entry = (fast > slow) & (fast.shift(1) <= slow.shift(1))

        weights: List[float] = []
        signals: List[int] = []
        state: Optional[TrancheState] = None

        for idx, row in df.iterrows():
            if state is None:
                if bool(raw_entry.loc[idx]):
                    state = TrancheState(
                        entry_time=idx,
                        entry_price=float(row["close"]),
                        b_peak=float(row["close"]),
                    )
                    signals.append(1)
                    weights.append(1.0)
                else:
                    signals.append(0)
                    weights.append(0.0)
                continue

            self._step_bar(state, idx, row)
            active_w = (
                (self.params.tranche_a_weight if state.a_open else 0.0)
                + (self.params.tranche_b_weight if state.b_open else 0.0)
            )
            if active_w == 0.0:
                signals.append(-1)
                weights.append(0.0)
                state = None
            else:
                signals.append(0)
                weights.append(round(active_w, 6))

        out = bars.copy()
        out["signal"] = signals
        out["target_weight"] = weights
        return out

    def target_weights(
        self, bars: pd.DataFrame | Mapping[str, pd.DataFrame]
    ) -> Dict[str, float]:
        """PortfolioStrategy-compatible latest target weight snapshot.

        Accepts either the symbol's bars frame directly (research convenience)
        or the contract's ``{symbol: bars}`` mapping. With a mapping, the
        strategy selects its configured symbol when present.
        """
        if isinstance(bars, Mapping):
            symbol = self.params.symbol.upper()
            frame: Optional[pd.DataFrame] = None
            for key, candidate in bars.items():
                if str(key).strip().upper() == symbol:
                    frame = candidate
                    break
            if frame is None:
                return {}
            sig_df = self.generate_signals(frame)
        else:
            sig_df = self.generate_signals(bars)
        latest_w = float(sig_df["target_weight"].iloc[-1]) if not sig_df.empty else 0.0
        weights = {self.params.symbol: latest_w}
        validate_weights(weights)
        return weights

    def _step_bar(self, state: TrancheState, ts: Any, row: pd.Series) -> None:
        """Advances Tranche A (OCA) and Tranche B (Adjustable Trail) across one OHLC bar."""
        bar_open = float(row["open"])
        bar_high = float(row["high"])
        bar_low = float(row["low"])

        # Credit distributions to tranches held into the ex-date open. A tranche
        # that exits on the ex-date (e.g. the ex-date gap triggers its stop)
        # still receives the cash payout. Positions entered on the ex-date
        # itself are not entitled to that distribution.
        bar_date = pd.Timestamp(ts).date()
        entry_date = pd.Timestamp(state.entry_time).date()
        for distribution in self.distributions:
            if distribution.ex_date != bar_date or entry_date >= bar_date:
                continue
            if state.a_open:
                state.a_distributions += distribution.amount_per_share
            if state.b_open:
                state.b_distributions += distribution.amount_per_share

        stop_a = state.entry_price * (1.0 - self.params.stop_a_pct)
        target_a = state.entry_price * (1.0 + self.params.target_pct)
        stop_b_init = state.entry_price * (1.0 - self.params.stop_b_pct)
        trigger_b = state.entry_price * (1.0 + self.params.target_pct)

        # --- Tranche A: OCA Profit-Taker + Fixed Downside Stop ---
        if state.a_open:
            if bar_open <= stop_a:
                state.a_open = False
                state.a_exit_price = self._apply_stop_slippage(bar_open)
                state.a_exit_time = ts
                state.a_exit_reason = "tranche_a_gap_stop"
            elif bar_open >= target_a:
                state.a_open = False
                state.a_exit_price = bar_open
                state.a_exit_time = ts
                state.a_exit_reason = "tranche_a_gap_target"
            elif bar_low <= stop_a:
                # Conservative rule: if both stop and target touch in same bar, stop fills first
                state.a_open = False
                state.a_exit_price = self._apply_stop_slippage(stop_a)
                state.a_exit_time = ts
                state.a_exit_reason = "tranche_a_stop"
            elif bar_high >= target_a:
                state.a_open = False
                state.a_exit_price = target_a
                state.a_exit_time = ts
                state.a_exit_reason = "tranche_a_profit_target"

        # --- Tranche B: Adjustable Trailing Stop Runner ---
        if state.b_open:
            if not state.b_trailing:
                if bar_open <= stop_b_init:
                    state.b_open = False
                    state.b_exit_price = self._apply_stop_slippage(bar_open)
                    state.b_exit_time = ts
                    state.b_exit_reason = "tranche_b_initial_gap_stop"
                elif bar_low <= stop_b_init:
                    state.b_open = False
                    state.b_exit_price = self._apply_stop_slippage(stop_b_init)
                    state.b_exit_time = ts
                    state.b_exit_reason = "tranche_b_initial_stop"
                elif bar_high >= trigger_b:
                    # Trigger price hit -> permanently convert to trailing stop
                    state.b_trailing = True
                    state.b_peak = max(bar_high, trigger_b)
                    trail_floor = state.b_peak * (1.0 - self.params.trail_pct)
                    if bar_low <= trail_floor:
                        state.b_open = False
                        state.b_exit_price = self._apply_stop_slippage(trail_floor)
                        state.b_exit_time = ts
                        state.b_exit_reason = "tranche_b_trail_stop_same_bar"
            else:
                trail_floor_prev = state.b_peak * (1.0 - self.params.trail_pct)
                if bar_open <= trail_floor_prev:
                    state.b_open = False
                    state.b_exit_price = self._apply_stop_slippage(bar_open)
                    state.b_exit_time = ts
                    state.b_exit_reason = "tranche_b_trail_gap_stop"
                else:
                    state.b_peak = max(state.b_peak, bar_high)
                    trail_floor = state.b_peak * (1.0 - self.params.trail_pct)
                    if bar_low <= trail_floor:
                        state.b_open = False
                        state.b_exit_price = self._apply_stop_slippage(trail_floor)
                        state.b_exit_time = ts
                        state.b_exit_reason = "tranche_b_trail_stop"

    def run_intrabar_backtest(
        self,
        bars: pd.DataFrame,
        fixed_entry_price: Optional[float] = None,
        fixed_entry_date: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Runs either a single-entry evaluation (like your live lot) or SMA-triggered multi-trade backtest."""
        df = bars.copy()
        df.columns = [c.lower() for c in df.columns]
        trades: List[Dict[str, Any]] = []

        if fixed_entry_price is not None:
            sub = df.loc[fixed_entry_date:] if fixed_entry_date else df
            if sub.empty:
                raise ValueError("No bars available on or after fixed_entry_date")
            state = TrancheState(
                entry_time=sub.index[0],
                entry_price=float(fixed_entry_price),
                b_peak=float(fixed_entry_price),
            )
            for ts, row in sub.iterrows():
                self._step_bar(state, ts, row)
                if not state.a_open and not state.b_open:
                    break
            trades.append(self._summarize_trade(state, float(sub["close"].iloc[-1])))
        else:
            fast = df["close"].rolling(self.params.entry_sma_fast).mean()
            slow = df["close"].rolling(self.params.entry_sma_slow).mean()
            entry_sig = (fast > slow) & (fast.shift(1) <= slow.shift(1))
            state = None
            for ts, row in df.iterrows():
                if state is None:
                    if bool(entry_sig.loc[ts]):
                        state = TrancheState(
                            entry_time=ts,
                            entry_price=float(row["close"]),
                            b_peak=float(row["close"]),
                        )
                    continue
                self._step_bar(state, ts, row)
                if not state.a_open and not state.b_open:
                    trades.append(self._summarize_trade(state, float(row["close"])))
                    state = None
            if state is not None:
                trades.append(self._summarize_trade(state, float(df["close"].iloc[-1])))

        trades_df = pd.DataFrame(trades)
        return {
            "symbol": self.params.symbol,
            "num_trades": len(trades_df),
            "avg_blended_return_pct": round(float(trades_df["blended_return_pct"].mean()), 2)
            if not trades_df.empty
            else 0.0,
            "win_rate_pct": round(float((trades_df["blended_return_pct"] > 0).mean() * 100.0), 2)
            if not trades_df.empty
            else 0.0,
            "trades": trades_df,
        }

    def _summarize_trade(self, state: TrancheState, mark_price: float) -> Dict[str, Any]:
        px_a = state.a_exit_price if state.a_exit_price is not None else mark_price
        px_b = state.b_exit_price if state.b_exit_price is not None else mark_price
        total_px_a = px_a + state.a_distributions
        total_px_b = px_b + state.b_distributions
        ret_a = (total_px_a / state.entry_price) - 1.0
        ret_b = (total_px_b / state.entry_price) - 1.0
        blended = (self.params.tranche_a_weight * ret_a) + (self.params.tranche_b_weight * ret_b)
        distribution_return = (
            self.params.tranche_a_weight * state.a_distributions
            + self.params.tranche_b_weight * state.b_distributions
        ) / state.entry_price
        return {
            "entry_time": state.entry_time,
            "entry_price": round(state.entry_price, 4),
            "tranche_a_exit": round(px_a, 4),
            "tranche_a_reason": state.a_exit_reason or "open_mark_to_market",
            "tranche_b_exit": round(px_b, 4),
            "tranche_b_reason": state.b_exit_reason or "open_mark_to_market",
            "tranche_b_triggered_trail": state.b_trailing,
            "tranche_a_distribution_per_share": round(state.a_distributions, 6),
            "tranche_b_distribution_per_share": round(state.b_distributions, 6),
            "cash_distribution_return_pct": round(distribution_return * 100.0, 4),
            "blended_return_pct": round(blended * 100.0, 2),
        }


def run_intrabar_backtest(
    bars: pd.DataFrame,
    params: TwoTrancheParams,
    fixed_entry_price: Optional[float] = None,
    fixed_entry_date: Optional[str] = None,
    distributions: Optional[Tuple[CashDistribution, ...]] = None,
) -> Dict[str, Any]:
    """Module-level convenience wrapper around the strategy's backtest method."""
    strategy = TwoTrancheAdjustableStopStrategy(params, distributions=distributions)
    return strategy.run_intrabar_backtest(
        bars,
        fixed_entry_price=fixed_entry_price,
        fixed_entry_date=fixed_entry_date,
    )


def run_parameter_sweep(
    bars: pd.DataFrame,
    symbol: str,
    stop_grid: Tuple[float, ...] = (0.15, 0.17, 0.20, 0.25),
    trigger_grid: Tuple[float, ...] = (0.15, 0.20, 0.2712),
    trail_grid: Tuple[float, ...] = (0.15, 0.20, 0.25),
    distributions: Optional[Tuple[CashDistribution, ...]] = None,
) -> pd.DataFrame:
    """Grid search over stop, conversion trigger, and trailing stop percentages."""
    rows: List[Dict[str, Any]] = []
    for stop_pct in stop_grid:
        for trigger_pct in trigger_grid:
            for trail_pct in trail_grid:
                params = TwoTrancheParams(
                    symbol=symbol,
                    stop_a_pct=stop_pct,
                    stop_b_pct=stop_pct,
                    target_pct=trigger_pct,
                    trail_pct=trail_pct,
                )
                strat = TwoTrancheAdjustableStopStrategy(
                    params, distributions=distributions
                )
                res = strat.run_intrabar_backtest(bars)
                rows.append(
                    {
                        "symbol": symbol,
                        "stop_pct": round(stop_pct * 100, 1),
                        "trigger_pct": round(trigger_pct * 100, 2),
                        "trail_pct": round(trail_pct * 100, 1),
                        "num_trades": res["num_trades"],
                        "win_rate_pct": res["win_rate_pct"],
                        "avg_blended_return_pct": res["avg_blended_return_pct"],
                    }
                )
    return pd.DataFrame(rows).sort_values("avg_blended_return_pct", ascending=False)


if __name__ == "__main__":
    # Quick standalone smoke test using synthetic bars; replace with `core.data` Parquet bars
    dates = pd.date_range("2026-01-02", periods=60, freq="B")
    sample_bars = pd.DataFrame(
        {
            "open": [90.0 + i * 0.45 for i in range(60)],
            "high": [92.0 + i * 0.50 for i in range(60)],
            "low": [88.0 + i * 0.40 for i in range(60)],
            "close": [90.5 + i * 0.46 for i in range(60)],
        },
        index=dates,
    )
    strategy = TwoTrancheAdjustableStopStrategy(TECL_LIVE_PRESET)
    report = strategy.run_intrabar_backtest(sample_bars, fixed_entry_price=89.00)
    print("Smoke test summary:", {k: v for k, v in report.items() if k != "trades"})
    print(report["trades"].to_string(index=False))
