"""Pure Multi-Timeframe Daily Trend + 4-Hour RSI Pullback strategy.

No broker or network code belongs here. Given Daily and 4-Hour OHLCV frames,
this module computes indicators and emits structured ``TradeSignal`` intents.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from research.strategies.mtf_rsi_pullback.config import MTFRSIPullbackConfig

NY_TZ = ZoneInfo("America/New_York")


def compute_rsi(series: pd.Series, period: int = 14) -> pd.Series:
    """Compute Wilder's RSI using exponential smoothing (``alpha = 1/period``)."""
    if period <= 1:
        raise ValueError("RSI period must be > 1.")
    close = series.astype(float)
    delta = close.diff()
    gain = delta.clip(lower=0.0).ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    loss = (-delta.clip(upper=0.0)).ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    rs = gain / loss.replace(0.0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    # Handle zero-loss (all gains) and flat (zero gain & zero loss) segments explicitly.
    rsi = rsi.where(loss != 0.0, np.where(gain > 0.0, 100.0, 50.0))
    rsi = rsi.where(gain.notna() & loss.notna(), np.nan)
    return rsi


def compute_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """Compute Wilder's Average True Range (ATR) on OHLC bars."""
    if period <= 1:
        raise ValueError("ATR period must be > 1.")
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    prev_close = df["close"].astype(float).shift(1)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()


def compute_daily_trend(
    daily_df: pd.DataFrame,
    sma_window: int = 200,
    ema_window: int = 50,
) -> pd.DataFrame:
    """Compute Daily 200-SMA, 50-EMA, and uptrend boolean filter."""
    if len(daily_df) < sma_window:
        raise ValueError(
            f"Need at least {sma_window} Daily bars to compute SMA({sma_window}); got {len(daily_df)}."
        )
    out = daily_df.copy().sort_index()
    close = out["close"].astype(float)
    out["daily_close"] = close
    out["daily_sma_200"] = close.rolling(window=sma_window, min_periods=sma_window).mean()
    out["daily_ema_50"] = close.ewm(span=ema_window, adjust=False, min_periods=ema_window).mean()
    out["trend_ok"] = (out["daily_close"] > out["daily_sma_200"]) & (
        out["daily_ema_50"] > out["daily_sma_200"]
    )
    return out


def _as_utc_index(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    idx = pd.DatetimeIndex(out.index)
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    else:
        idx = idx.tz_convert("UTC")
    out.index = idx
    return out.sort_index()


def align_daily_trend_to_4h(daily_trend_df: pd.DataFrame, four_hr_df: pd.DataFrame) -> pd.DataFrame:
    """Align completed Daily trend bars onto 4-Hour bars without lookahead bias.

    Each Daily bar on ET date ``D`` is treated as known only at ``16:00 ET`` on
    date ``D``. Each 4-Hour bar starting at ``t`` closes at ``t + 4h``, so it
    receives the most recent Daily bar whose ``16:00 ET`` close is ``<= t + 4h``.
    """
    daily_utc = _as_utc_index(daily_trend_df)
    h4_utc = _as_utc_index(four_hr_df)

    daily_et_dates = daily_utc.index.tz_convert(NY_TZ).date
    daily_avail_utc = pd.DatetimeIndex(
        [pd.Timestamp(datetime.combine(d, time(16, 0), tzinfo=NY_TZ)).tz_convert("UTC") for d in daily_et_dates]
    )
    daily_lookup = pd.DataFrame(
        {
            "avail_ts": daily_avail_utc,
            "daily_close": daily_utc["daily_close"].values,
            "daily_sma_200": daily_utc["daily_sma_200"].values,
            "daily_ema_50": daily_utc["daily_ema_50"].values,
            "trend_ok": daily_utc["trend_ok"].astype(bool).values,
        }
    ).sort_values("avail_ts")

    h4_close_ts = h4_utc.index + timedelta(hours=4)
    h4_keys = pd.DataFrame(
        {
            "bar_start": h4_utc.index,
            "bar_close": h4_close_ts,
        }
    ).sort_values("bar_close")

    merged = pd.merge_asof(
        h4_keys,
        daily_lookup,
        left_on="bar_close",
        right_on="avail_ts",
        direction="backward",
    ).set_index("bar_start")

    out = h4_utc.copy()
    for col in ("daily_close", "daily_sma_200", "daily_ema_50"):
        out[col] = merged[col].astype(float)
    out["trend_ok"] = merged["trend_ok"].fillna(False).astype(bool)
    return out


@dataclass(frozen=True)
class TradeSignal:
    """Latest actionable or diagnostic signal emitted for a single symbol."""

    symbol: str
    timestamp: pd.Timestamp
    signal: int  # 1 = buy bounce, -1 = exit overbought, 0 = hold
    close_price: float
    rsi_4h: float
    prev_rsi_4h: float
    atr_14: float
    daily_close: float
    daily_sma_200: float
    daily_ema_50: float
    trend_ok: bool
    stop_loss_price: float | None
    take_profit_price: float | None
    reason: str


class MTFRSIPullbackStrategy:
    """Multi-Timeframe Daily Trend + 4-Hour RSI Pullback strategy."""

    def __init__(self, cfg: MTFRSIPullbackConfig | None = None) -> None:
        self.cfg = cfg or MTFRSIPullbackConfig()
        self.cfg.validate()
        self.name = (
            f"MTF_D{self.cfg.daily_ema_window}_{self.cfg.daily_sma_window}_"
            f"4H_RSI{self.cfg.rsi_period}_{int(self.cfg.rsi_entry_threshold)}_{int(self.cfg.rsi_exit_threshold)}"
        )

    def _compute_bracket_levels(self, entry_price: float, atr_val: float) -> tuple[float | None, float | None]:
        if np.isnan(entry_price) or entry_price <= 0:
            return None, None
        stop_price: float | None = None
        if not np.isnan(atr_val) and atr_val > 0:
            raw_stop = entry_price - self.cfg.atr_stop_multiplier * atr_val
            if raw_stop > 0:
                stop_price = round(float(raw_stop), 2)

        tp_price: float | None = None
        if self.cfg.take_profit_pct is not None:
            tp_price = round(float(entry_price * (1.0 + self.cfg.take_profit_pct)), 2)
        elif self.cfg.atr_take_profit_multiplier is not None and not np.isnan(atr_val) and atr_val > 0:
            tp_price = round(float(entry_price + self.cfg.atr_take_profit_multiplier * atr_val), 2)
        return stop_price, tp_price

    def evaluate_symbol(
        self,
        daily_df: pd.DataFrame,
        four_hr_df: pd.DataFrame,
    ) -> pd.DataFrame:
        """Compute indicators and entry/exit signals on 4-Hour bars."""
        min_4h = max(self.cfg.rsi_period, self.cfg.atr_period) + 2
        if len(four_hr_df) < min_4h:
            raise ValueError(
                f"Need at least {min_4h} 4-Hour bars; got {len(four_hr_df)}."
            )

        daily_trend = compute_daily_trend(
            daily_df,
            sma_window=self.cfg.daily_sma_window,
            ema_window=self.cfg.daily_ema_window,
        )
        data = align_daily_trend_to_4h(daily_trend, four_hr_df)
        data["rsi_4h"] = compute_rsi(data["close"], period=self.cfg.rsi_period)
        data["prev_rsi_4h"] = data["rsi_4h"].shift(1)
        data["atr_14"] = compute_atr(data, period=self.cfg.atr_period)

        entry_thresh = self.cfg.rsi_entry_threshold
        exit_thresh = self.cfg.rsi_exit_threshold

        data["entry_trigger"] = (
            data["trend_ok"]
            & (data["prev_rsi_4h"] < entry_thresh)
            & (data["rsi_4h"] >= entry_thresh)
        )
        data["overbought_exit"] = data["rsi_4h"] >= exit_thresh
        data["exit_trigger"] = (data["prev_rsi_4h"] < exit_thresh) & (data["rsi_4h"] >= exit_thresh)

        signal = np.zeros(len(data), dtype=int)
        signal = np.where(data["exit_trigger"], -1, signal)
        signal = np.where(data["entry_trigger"], 1, signal)
        data["signal"] = signal

        stop_prices: list[float | None] = []
        tp_prices: list[float | None] = []
        for c, a in zip(data["close"].astype(float), data["atr_14"].astype(float)):
            sp, tp = self._compute_bracket_levels(c, a)
            stop_prices.append(sp)
            tp_prices.append(tp)
        data["stop_loss_price"] = stop_prices
        data["take_profit_price"] = tp_prices
        return data

    def latest_signal(
        self,
        symbol: str,
        daily_df: pd.DataFrame,
        four_hr_df: pd.DataFrame,
    ) -> TradeSignal:
        """Return the latest closed 4-Hour bar's ``TradeSignal`` for ``symbol``."""
        evaluated = self.evaluate_symbol(daily_df, four_hr_df)
        row = evaluated.iloc[-1]
        sig = int(row["signal"])
        trend_ok = bool(row["trend_ok"])
        rsi_val = float(row["rsi_4h"]) if pd.notna(row["rsi_4h"]) else float("nan")
        prev_rsi = float(row["prev_rsi_4h"]) if pd.notna(row["prev_rsi_4h"]) else float("nan")
        atr_val = float(row["atr_14"]) if pd.notna(row["atr_14"]) else float("nan")

        if sig == 1:
            reason = (
                f"Daily uptrend confirmed and 4H RSI({self.cfg.rsi_period}) crossed "
                f"{prev_rsi:.1f} -> {rsi_val:.1f} (>= {self.cfg.rsi_entry_threshold:.1f})"
            )
        elif sig == -1 or bool(row["overbought_exit"]):
            reason = (
                f"4H RSI({self.cfg.rsi_period}) overbought at {rsi_val:.1f} "
                f"(>= {self.cfg.rsi_exit_threshold:.1f})"
            )
        elif not trend_ok:
            reason = "Daily trend filter inactive (Close <= SMA200 or EMA50 <= SMA200)"
        else:
            reason = f"Holding/watching: Daily trend OK, 4H RSI={rsi_val:.1f}"

        return TradeSignal(
            symbol=symbol.upper(),
            timestamp=evaluated.index[-1],
            signal=sig,
            close_price=round(float(row["close"]), 2),
            rsi_4h=rsi_val,
            prev_rsi_4h=prev_rsi,
            atr_14=atr_val,
            daily_close=float(row["daily_close"]) if pd.notna(row["daily_close"]) else float("nan"),
            daily_sma_200=float(row["daily_sma_200"]) if pd.notna(row["daily_sma_200"]) else float("nan"),
            daily_ema_50=float(row["daily_ema_50"]) if pd.notna(row["daily_ema_50"]) else float("nan"),
            trend_ok=trend_ok,
            stop_loss_price=row["stop_loss_price"],
            take_profit_price=row["take_profit_price"],
            reason=reason,
        )

    def scan_universe(
        self,
        daily_data: dict[str, pd.DataFrame],
        four_hr_data: dict[str, pd.DataFrame],
    ) -> list[TradeSignal]:
        """Scan all symbols present in both frames and return ``TradeSignal`` list."""
        signals: list[TradeSignal] = []
        for sym in sorted(set(daily_data) & set(four_hr_data)):
            try:
                sig = self.latest_signal(sym, daily_data[sym], four_hr_data[sym])
                signals.append(sig)
            except ValueError:
                continue
        # Prioritize buy signals (1), then exit signals (-1), then holds (0).
        priority = {1: 0, -1: 1, 0: 2}
        signals.sort(key=lambda s: (priority.get(s.signal, 3), s.symbol))
        return signals
