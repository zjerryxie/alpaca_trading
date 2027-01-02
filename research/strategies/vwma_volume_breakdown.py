"""Research prototype: Session VWAP + VWMA/EXPMA/KDJ volume-breakdown monitor.

This module implements the owner-supplied intraday exit-alert specification for
TECL/TQQQ as a separate research strategy. It intentionally leaves strategy #1
(`two_tranche_adjustable_stop`, the static-stop / adjustable-stop design)
unchanged.

Indicators:
- Rolling VWMA(5), VWMA(10) and VWMA(20) on close with volume weights.
- Rolling EXPMA / EMA(5, 10, 20) with ``alpha = 2 / (N + 1)``.
- Session VWAP reset at 09:30 ET each session, using typical price
  ``(high + low + close) / 3`` weighted by volume.
- KDJ(9, 3, 3): RSV over the last 9 bars, K/D smoothed with
  ``alpha = 1 / 3`` (K = 2/3 K_prev + 1/3 RSV, D = 2/3 D_prev + 1/3 K) and
  J = 3K - 2D. Zero-range/warmup RSV is neutral 50.
- Time-of-day-normalized volume conviction: current volume compared with the
  average volume of the same exchange clock-time bucket over prior sessions
  (default 15-session lookback, minimum 3 observations; current bar excluded).

Exit logic (latest attached specification):
- Tier 0 default: ``HOLD``.
- Tier 1 early warning:
  - ``close < EXPMA5 < EXPMA10`` and ``close < Session_VWAP`` ->
    ``TIER_1_WATCH_TIGHTEN_STOP``.
  - KDJ overbought turn (``J > 80`` and ``J < K``), ``close < EXPMA5`` and
    time-of-day volume ratio ``>= 1.1x`` -> ``TIER_1_OVERBOUGHT_TRIM_ALERT``.
  - Breakdown conditions plus KDJ deep oversold (``J < 0`` or ``K < 20``) ->
    ``OVERSOLD_HOLD_WATCH_BOUNCE`` (suppresses panic exits at oversold lows).
- Tier 2 confirmed breakdown: ``close < VWMA5 < VWMA10``,
  ``close < Session_VWAP``, ``VWMA10 - VWMA5 >= 0.25% * close`` (optional ATR
  fallback if enabled), time-of-day volume ratio ``>= 1.3x``, and KDJ death
  cross (``J < K`` and ``K < D``), and not deeply oversold ->
  ``TIER_2_CONFIRMED_EXIT_ALERT``.
- Closing-auction exclusion: bars starting at 15:45 ET or later (the
  15:45-16:00 last 15-minute bar and any 16:00 MOC label) are excluded from
  evaluation and alerts. Extended-hours bars are filtered out.

The supplied design is an exit/alert monitor for an existing long position, not
a complete entry system. This module does not invent an entry rule and never
places or modifies broker orders. The exploratory exit-overlay backtest is a
research diagnostic only, not Gate-2 evidence.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from core.contracts import BaseStrategy

MARKET_TZ = "America/New_York"

TIER_HOLD = 0
TIER_EARLY_WARNING = 1
TIER_CONFIRMED_BREAKDOWN = 2

TIER_LABELS = {
    TIER_HOLD: "hold",
    TIER_EARLY_WARNING: "early_warning",
    TIER_CONFIRMED_BREAKDOWN: "confirmed_breakdown",
}

ACTION_HOLD = "HOLD"
ACTION_WATCH_TIGHTEN_STOP = "TIER_1_WATCH_TIGHTEN_STOP"
ACTION_OVERBOUGHT_TRIM_ALERT = "TIER_1_OVERBOUGHT_TRIM_ALERT"
ACTION_OVERSOLD_HOLD_WATCH_BOUNCE = "OVERSOLD_HOLD_WATCH_BOUNCE"
ACTION_EXIT_ALERT = "TIER_2_CONFIRMED_EXIT_ALERT"


def _parse_hhmm(value: str) -> int:
    try:
        hours_text, minutes_text = value.strip().split(":")
        hours = int(hours_text)
        minutes = int(minutes_text)
    except (AttributeError, ValueError) as exc:
        raise ValueError(f"Expected HH:MM time, got {value!r}") from exc
    if not (0 <= hours <= 23 and 0 <= minutes <= 59):
        raise ValueError(f"Expected HH:MM time, got {value!r}")
    return hours * 60 + minutes


@dataclass(frozen=True)
class VWMABreakdownParams:
    """Configuration for the Session VWAP + VWMA/EXPMA/KDJ monitor."""

    symbol: str = ""
    fast_window: int = 5
    slow_window: int = 10
    trend_window: int = 20
    atr_window: int = 14
    volume_lookback_sessions: int = 15
    volume_min_periods: int = 3
    volume_conviction_min: float = 1.3
    high_conviction_volume: float = 1.5
    min_gap_pct: float = 0.0025
    min_gap_atr_mult: float = 0.0
    persistence_bars: int = 2
    kdj_window: int = 9
    kdj_smoothing: int = 3
    kdj_overbought_threshold: float = 80.0
    kdj_overbought_volume_min: float = 1.1
    kdj_oversold_j_threshold: float = 0.0
    kdj_oversold_k_threshold: float = 20.0
    exclude_moc_bar: bool = True
    moc_bar_start_et: str = "15:45"
    regular_hours_only: bool = True
    session_start_et: str = "09:30"
    session_end_et: str = "16:00"
    market_timezone: str = MARKET_TZ

    def validate(self) -> None:
        windows = (
            self.fast_window,
            self.slow_window,
            self.trend_window,
            self.atr_window,
            self.volume_lookback_sessions,
            self.volume_min_periods,
            self.persistence_bars,
            self.kdj_window,
            self.kdj_smoothing,
        )
        if any(not isinstance(window, int) or window < 1 for window in windows):
            raise ValueError("All windows must be positive integers.")
        if not (self.fast_window < self.slow_window < self.trend_window):
            raise ValueError("Windows must satisfy fast < slow < trend.")
        if self.volume_min_periods > self.volume_lookback_sessions:
            raise ValueError(
                "volume_min_periods must not exceed volume_lookback_sessions."
            )
        if self.volume_conviction_min <= 0.0:
            raise ValueError("volume_conviction_min must be positive.")
        if self.high_conviction_volume < self.volume_conviction_min:
            raise ValueError(
                "high_conviction_volume must be >= volume_conviction_min."
            )
        if self.min_gap_pct < 0.0 or self.min_gap_atr_mult < 0.0:
            raise ValueError("Gap thresholds must be non-negative.")
        if not 0.0 < self.kdj_overbought_threshold < 100.0:
            raise ValueError("kdj_overbought_threshold must be between 0 and 100.")
        if self.kdj_overbought_volume_min <= 0.0:
            raise ValueError("kdj_overbought_volume_min must be positive.")
        if not 0.0 < self.kdj_oversold_k_threshold < 100.0:
            raise ValueError("kdj_oversold_k_threshold must be between 0 and 100.")
        _parse_hhmm(self.moc_bar_start_et)
        start = _parse_hhmm(self.session_start_et)
        end = _parse_hhmm(self.session_end_et)
        if start >= end:
            raise ValueError("session_start_et must be before session_end_et.")


def _prepare_bars(bars: pd.DataFrame) -> pd.DataFrame:
    if not isinstance(bars, pd.DataFrame):
        raise ValueError("bars must be a pandas DataFrame.")
    if bars.empty:
        raise ValueError("bars must not be empty.")
    df = bars.copy()
    df.columns = [str(column).lower() for column in df.columns]
    required = {"open", "high", "low", "close", "volume"}
    missing = sorted(required.difference(df.columns))
    if missing:
        raise ValueError(f"bars missing required columns: {missing}")
    if not isinstance(df.index, pd.DatetimeIndex):
        raise ValueError("bars must use a DatetimeIndex.")
    if df.index.has_duplicates:
        raise ValueError("bars must not contain duplicate timestamps.")
    numeric_columns = ["open", "high", "low", "close", "volume"]
    for column in numeric_columns:
        df[column] = pd.to_numeric(df[column], errors="coerce")
    if df[numeric_columns].isna().any().any():
        raise ValueError("OHLCV columns must be numeric and non-null.")
    if (df["volume"] < 0).any():
        raise ValueError("volume must be non-negative.")
    if (df[["open", "high", "low", "close"]] <= 0).any().any():
        raise ValueError("OHLC prices must be positive.")
    return df.sort_index()


def _exchange_index(index: pd.DatetimeIndex, timezone: str) -> pd.DatetimeIndex:
    utc = index.tz_localize("UTC") if index.tz is None else index.tz_convert("UTC")
    return utc.tz_convert(timezone)


def compute_vwma_features(
    bars: pd.DataFrame, params: VWMABreakdownParams | None = None
) -> pd.DataFrame:
    """Compute Session VWAP, VWMA, EXPMA, KDJ, volume ratio, tier and action.

    Every feature at bar ``t`` uses only data available at the close of bar
    ``t`` (or earlier). The same-time-of-day volume average explicitly shifts
    by one session before rolling, so the current bar never enters its own
    benchmark.
    """

    params = params or VWMABreakdownParams()
    params.validate()
    full = _prepare_bars(bars)
    original_columns = list(full.columns)
    et_index = _exchange_index(full.index, params.market_timezone)
    full["session_date"] = pd.Index(et_index.date, name="session_date")
    full["tod_minutes"] = (
        pd.Index(et_index.hour * 60 + et_index.minute, name="tod_minutes")
    ).astype("int64")
    moc_start = _parse_hhmm(params.moc_bar_start_et)
    full["is_moc_bar"] = (
        full["tod_minutes"] >= moc_start if params.exclude_moc_bar else False
    )
    full["outside_regular_hours"] = False
    if params.regular_hours_only:
        session_counts = full.groupby("session_date")["close"].transform("size")
        if bool((session_counts > 1).any()):
            session_start = _parse_hhmm(params.session_start_et)
            session_end = _parse_hhmm(params.session_end_et)
            outside = (full["tod_minutes"] < session_start) | (
                full["tod_minutes"] >= session_end
            )
            full["outside_regular_hours"] = outside
    df = full.loc[~full["outside_regular_hours"]].copy()
    if df.empty:
        raise ValueError("No bars fall inside regular session hours.")

    volume = df["volume"].astype("float64")
    close = df["close"].astype("float64")
    high = df["high"].astype("float64")
    low = df["low"].astype("float64")

    # Session VWAP resets each exchange session and uses typical price.
    typical_price = (high + low + close) / 3.0
    cum_pv = (typical_price * volume).groupby(df["session_date"]).cumsum()
    cum_volume = volume.groupby(df["session_date"]).cumsum()
    safe_cum_volume = cum_volume.where(cum_volume > 0, np.nan)
    df["session_vwap"] = (cum_pv / safe_cum_volume).where(cum_volume > 0, np.nan)

    def _vwma(window: int) -> pd.Series:
        volume_sum = volume.rolling(window, min_periods=window).sum()
        weighted_sum = (close * volume).rolling(window, min_periods=window).sum()
        result = weighted_sum / volume_sum
        return result.where(volume_sum > 0, np.nan)

    df["vwma_fast"] = _vwma(params.fast_window)
    df["vwma_slow"] = _vwma(params.slow_window)
    df["vwma_trend"] = _vwma(params.trend_window)

    # EXPMA / EMA with alpha = 2 / (N + 1); catches sharp moves before a
    # delayed volume spike reaches the rolling VWMAs.
    df["expma_fast"] = close.ewm(span=params.fast_window, adjust=False).mean()
    df["expma_slow"] = close.ewm(span=params.slow_window, adjust=False).mean()
    df["expma_trend"] = close.ewm(span=params.trend_window, adjust=False).mean()

    # KDJ(9, 3, 3): RSV = (close - low_9) / (high_9 - low_9) * 100;
    # K = 2/3 K_prev + 1/3 RSV, D = 2/3 D_prev + 1/3 K, J = 3K - 2D.
    low_window = low.rolling(params.kdj_window, min_periods=params.kdj_window).min()
    high_window = high.rolling(params.kdj_window, min_periods=params.kdj_window).max()
    denominator = (high_window - low_window).replace(0.0, np.nan)
    rsv = ((close - low_window) / denominator * 100.0).fillna(50.0)
    kdj_alpha = 1.0 / params.kdj_smoothing
    df["kdj_rsv"] = rsv
    df["kdj_k"] = rsv.ewm(alpha=kdj_alpha, adjust=False).mean()
    df["kdj_d"] = df["kdj_k"].ewm(alpha=kdj_alpha, adjust=False).mean()
    df["kdj_j"] = 3.0 * df["kdj_k"] - 2.0 * df["kdj_d"]

    # Bearish separation uses the positive downward gap: VWMA10 - VWMA5.
    df["vwma_gap"] = df["vwma_slow"] - df["vwma_fast"]
    df["vwma_gap_pct"] = df["vwma_gap"] / close
    df["vwma_gap_abs_pct"] = df["vwma_gap"].abs() / close

    previous_close = close.shift(1)
    true_range = pd.concat(
        [
            high - low,
            (high - previous_close).abs(),
            (low - previous_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    df["atr"] = true_range.rolling(params.atr_window, min_periods=params.atr_window).mean()

    # Same-time-of-day average over prior sessions. Grouping by clock minute
    # removes the intraday U-shape from the volume benchmark; shifting inside
    # each group excludes the current session/bar.
    tod_average = pd.Series(np.nan, index=df.index, dtype="float64")
    grouped = df.groupby("tod_minutes", sort=False)["volume"]
    for _, group in grouped:
        prior_average = (
            group.shift(1)
            .rolling(
                params.volume_lookback_sessions,
                min_periods=params.volume_min_periods,
            )
            .mean()
        )
        tod_average.loc[group.index] = prior_average.values
    df["tod_avg_volume"] = tod_average
    df["volume_ratio_tod"] = (
        volume / df["tod_avg_volume"]
    ).where(df["tod_avg_volume"] > 0, np.nan)

    df["bearish_stack"] = (close < df["vwma_fast"]) & (
        df["vwma_fast"] < df["vwma_slow"]
    )
    df["expma_bearish_stack"] = (close < df["expma_fast"]) & (
        df["expma_fast"] < df["expma_slow"]
    )
    df["below_session_vwap"] = close < df["session_vwap"]
    pct_gap = df["vwma_gap"] >= params.min_gap_pct * close
    if params.min_gap_atr_mult > 0.0:
        atr_gap = df["vwma_gap"] >= params.min_gap_atr_mult * df["atr"]
    else:
        atr_gap = pd.Series(False, index=df.index)
    df["meaningful_gap"] = pct_gap | atr_gap
    df["volume_conviction"] = df["volume_ratio_tod"] >= params.volume_conviction_min
    df["high_conviction"] = df["volume_ratio_tod"] >= params.high_conviction_volume

    df["kdj_death_cross"] = (df["kdj_j"] < df["kdj_k"]) & (
        df["kdj_k"] < df["kdj_d"]
    )
    df["kdj_overbought_turn"] = (
        df["kdj_j"] > params.kdj_overbought_threshold
    ) & (df["kdj_j"] < df["kdj_k"])
    df["kdj_deep_oversold"] = (
        df["kdj_j"] < params.kdj_oversold_j_threshold
    ) | (df["kdj_k"] < params.kdj_oversold_k_threshold)

    below_slow = close < df["vwma_slow"]
    persistence = (
        below_slow.astype("float64")
        .rolling(params.persistence_bars, min_periods=params.persistence_bars)
        .sum()
        >= params.persistence_bars
    )
    df["below_vwma10_persistence"] = persistence
    df["below_vwma20"] = close < df["vwma_trend"]
    df["persistence_ok"] = persistence | df["below_vwma20"]

    data_ready = (
        df[
            [
                "session_vwap",
                "vwma_fast",
                "vwma_slow",
                "vwma_trend",
                "expma_fast",
                "expma_slow",
                "expma_trend",
                "kdj_k",
                "kdj_d",
                "kdj_j",
                "atr",
                "tod_avg_volume",
                "volume_ratio_tod",
            ]
        ]
        .notna()
        .all(axis=1)
        & np.isfinite(
            df[["volume_ratio_tod", "kdj_k", "kdj_d", "kdj_j"]]
        ).all(axis=1)
    )
    df["data_ready"] = data_ready
    df["evaluated"] = data_ready & ~df["is_moc_bar"].astype(bool)

    watch_tighten_stop = (
        df["evaluated"]
        & df["expma_bearish_stack"]
        & df["below_session_vwap"]
    )
    overbought_trim_alert = (
        df["evaluated"]
        & df["kdj_overbought_turn"]
        & (close < df["expma_fast"])
        & (df["volume_ratio_tod"] >= params.kdj_overbought_volume_min)
    )
    raw_confirmed = (
        df["evaluated"]
        & df["bearish_stack"]
        & df["meaningful_gap"]
        & df["volume_conviction"]
        & df["below_session_vwap"]
        & df["kdj_death_cross"]
    )
    oversold_bounce_watch = raw_confirmed & df["kdj_deep_oversold"]
    confirmed = raw_confirmed & ~df["kdj_deep_oversold"]

    action = pd.Series(pd.NA, index=df.index, dtype="object")
    action.loc[df["evaluated"]] = ACTION_HOLD
    action.loc[watch_tighten_stop] = ACTION_WATCH_TIGHTEN_STOP
    action.loc[overbought_trim_alert] = ACTION_OVERBOUGHT_TRIM_ALERT
    action.loc[oversold_bounce_watch] = ACTION_OVERSOLD_HOLD_WATCH_BOUNCE
    action.loc[confirmed] = ACTION_EXIT_ALERT

    tier = pd.Series(pd.NA, index=df.index, dtype="Int64")
    tier.loc[df["evaluated"]] = TIER_HOLD
    tier.loc[watch_tighten_stop | overbought_trim_alert | oversold_bounce_watch] = TIER_EARLY_WARNING
    tier.loc[confirmed] = TIER_CONFIRMED_BREAKDOWN
    df["watch_tighten_stop"] = watch_tighten_stop
    df["overbought_trim_alert"] = overbought_trim_alert
    df["oversold_bounce_watch"] = oversold_bounce_watch
    df["early_warning"] = tier.eq(TIER_EARLY_WARNING).fillna(False).astype(bool)
    df["tier"] = tier
    df["tier_label"] = tier.map(TIER_LABELS)
    df["action"] = action
    df["alert"] = confirmed

    if len(df) == len(full):
        return df
    result = df.reindex(full.index)
    for column in original_columns:
        result[column] = full[column]
    result["session_date"] = full["session_date"]
    result["tod_minutes"] = full["tod_minutes"]
    result["is_moc_bar"] = full["is_moc_bar"]
    result["outside_regular_hours"] = full["outside_regular_hours"]
    boolean_columns = [
        "bearish_stack",
        "expma_bearish_stack",
        "below_session_vwap",
        "meaningful_gap",
        "volume_conviction",
        "high_conviction",
        "kdj_death_cross",
        "kdj_overbought_turn",
        "kdj_deep_oversold",
        "below_vwma10_persistence",
        "below_vwma20",
        "persistence_ok",
        "watch_tighten_stop",
        "overbought_trim_alert",
        "oversold_bounce_watch",
        "early_warning",
        "data_ready",
        "evaluated",
        "alert",
    ]
    for column in boolean_columns:
        result[column] = result[column].fillna(False).astype(bool)
    result["tier"] = result["tier"].astype("Int64")
    return result


class VWMAVolumeBreakdownStrategy(BaseStrategy):
    """Exit-only research monitor/strategy implementing the supplied rules."""

    def __init__(self, params: VWMABreakdownParams | None = None) -> None:
        self.params = params or VWMABreakdownParams()
        self.params.validate()
        label = self.params.symbol.lower() or "monitor"
        super().__init__(name=f"vwma_volume_breakdown_{label}")

    def evaluate(self, bars: pd.DataFrame) -> pd.DataFrame:
        return compute_vwma_features(bars, self.params)

    def generate_signals(self, bars: pd.DataFrame) -> pd.DataFrame:
        """Emit ``-1`` on confirmed Tier 2 exit alerts and ``0`` otherwise.

        The supplied specification defines an exit alert for an existing long
        position and no entry rule. Consequently this strategy never emits a
        ``1`` entry signal; entry logic belongs to a separate approved design.
        Tier 1 monitor states (watch/tighten, overbought trim, oversold bounce
        watch) are reported in the ``action`` column but do not emit a full
        exit signal.
        """
        evaluated = compute_vwma_features(bars, self.params)
        out = bars.copy()
        out.columns = [str(column).lower() for column in out.columns]
        out = out.sort_index()
        out["signal"] = np.where(evaluated["alert"].to_numpy(), -1, 0)
        for column in (
            "tier",
            "tier_label",
            "action",
            "alert",
            "early_warning",
            "watch_tighten_stop",
            "overbought_trim_alert",
            "oversold_bounce_watch",
            "kdj_rsv",
            "kdj_k",
            "kdj_d",
            "kdj_j",
            "kdj_death_cross",
            "kdj_overbought_turn",
            "kdj_deep_oversold",
            "session_vwap",
            "expma_fast",
            "expma_slow",
            "expma_trend",
            "vwma_fast",
            "vwma_slow",
            "vwma_trend",
            "vwma_gap",
            "vwma_gap_pct",
            "atr",
            "tod_avg_volume",
            "volume_ratio_tod",
            "high_conviction",
            "is_moc_bar",
            "data_ready",
            "evaluated",
        ):
            out[column] = evaluated[column].to_numpy()
        return out

    def latest_decision(self, bars: pd.DataFrame) -> dict[str, Any]:
        """Return the latest evaluated non-MOC decision, or a warmup status."""

        evaluated = compute_vwma_features(bars, self.params)
        latest_row = evaluated.iloc[-1]
        ready_rows = evaluated.loc[evaluated["evaluated"]]
        latest_bar_was_moc = bool(latest_row["is_moc_bar"])
        if ready_rows.empty:
            status = "moc_excluded" if latest_bar_was_moc else "warmup"
            row = latest_row
            tier_value: int | None = None
        else:
            row = ready_rows.iloc[-1]
            status = "ok"
            tier_value = int(row["tier"])
        timestamp = row.name
        action_value = row.get("action")
        if action_value is None or pd.isna(action_value):
            action_value = None
        else:
            action_value = str(action_value)
        return {
            "symbol": self.params.symbol or None,
            "status": status,
            "timestamp": timestamp,
            "timestamp_utc": pd.Timestamp(timestamp).tz_convert("UTC").isoformat()
            if pd.Timestamp(timestamp).tz is not None
            else pd.Timestamp(timestamp).isoformat(),
            "latest_bar_timestamp": latest_row.name,
            "latest_bar_was_moc": latest_bar_was_moc,
            "tier": tier_value,
            "tier_label": TIER_LABELS.get(tier_value) if tier_value is not None else None,
            "action": action_value,
            "alert": tier_value == TIER_CONFIRMED_BREAKDOWN,
            "early_warning": tier_value == TIER_EARLY_WARNING,
            "watch_tighten_stop": bool(row.get("watch_tighten_stop", False)),
            "overbought_trim_alert": bool(row.get("overbought_trim_alert", False)),
            "oversold_bounce_watch": bool(row.get("oversold_bounce_watch", False)),
            "high_conviction": bool(row.get("high_conviction", False)),
            "close": float(row["close"]),
            "session_vwap": _optional_float(row.get("session_vwap")),
            "kdj_rsv": _optional_float(row.get("kdj_rsv")),
            "kdj_k": _optional_float(row.get("kdj_k")),
            "kdj_d": _optional_float(row.get("kdj_d")),
            "kdj_j": _optional_float(row.get("kdj_j")),
            "kdj_death_cross": bool(row.get("kdj_death_cross", False)),
            "kdj_overbought_turn": bool(row.get("kdj_overbought_turn", False)),
            "kdj_deep_oversold": bool(row.get("kdj_deep_oversold", False)),
            "expma_fast": _optional_float(row.get("expma_fast")),
            "expma_slow": _optional_float(row.get("expma_slow")),
            "expma_trend": _optional_float(row.get("expma_trend")),
            "vwma_fast": _optional_float(row.get("vwma_fast")),
            "vwma_slow": _optional_float(row.get("vwma_slow")),
            "vwma_trend": _optional_float(row.get("vwma_trend")),
            "vwma_gap": _optional_float(row.get("vwma_gap")),
            "vwma_gap_pct": _optional_float(row.get("vwma_gap_pct")),
            "atr": _optional_float(row.get("atr")),
            "tod_avg_volume": _optional_float(row.get("tod_avg_volume")),
            "volume_ratio_tod": _optional_float(row.get("volume_ratio_tod")),
            "is_moc_bar": bool(row.get("is_moc_bar", False)),
        }


def _optional_float(value: Any) -> float | None:
    if value is None or pd.isna(value):
        return None
    return float(value)


def _session_open_entries(
    evaluated: pd.DataFrame,
) -> list[int]:
    """Return integer row positions of the first bar of each evaluated session."""

    if evaluated.empty:
        return []
    # A session becomes eligible only after all indicators (including the
    # configured time-of-day volume benchmark) are ready. Entries are taken at
    # the first bar of the following session, not on the signal bar itself.
    ready_positions = np.flatnonzero(evaluated["data_ready"].to_numpy())
    if ready_positions.size == 0:
        return []
    first_ready_pos = int(ready_positions[0])
    first_session = evaluated["session_date"].iloc[first_ready_pos]
    eligible_regular = ~evaluated["outside_regular_hours"].astype(bool) & ~evaluated[
        "is_moc_bar"
    ].astype(bool)
    session_first_positions: list[int] = []
    seen: set[Any] = set()
    sessions = evaluated["session_date"].to_numpy()
    for position in np.flatnonzero(eligible_regular.to_numpy()):
        position = int(position)
        session = sessions[position]
        if session in seen:
            continue
        seen.add(session)
        if session > first_session:
            session_first_positions.append(position)
    return session_first_positions


def _simulate_entry_exit(
    evaluated: pd.DataFrame,
    entry_position: int,
    *,
    static_stop_pct: float,
    use_vwma_alert: bool,
    slippage_bps: float,
) -> dict[str, Any]:
    entry_row = evaluated.iloc[entry_position]
    entry_price = float(entry_row["open"]) * (1.0 + slippage_bps / 10_000.0)
    stop_price = entry_price * (1.0 - static_stop_pct)
    alerts = evaluated["alert"].to_numpy(dtype=bool)
    opens = evaluated["open"].to_numpy(dtype="float64")
    lows = evaluated["low"].to_numpy(dtype="float64")
    highs = evaluated["high"].to_numpy(dtype="float64")  # noqa: F841 - documented OHLC access
    closes = evaluated["close"].to_numpy(dtype="float64")
    exit_position = len(evaluated) - 1
    exit_price = closes[exit_position] * (1.0 - slippage_bps / 10_000.0)
    exit_reason = "end_mark_to_market"

    for position in range(entry_position, len(evaluated)):
        bar_open = opens[position]
        if bar_open <= stop_price:
            exit_position = position
            exit_price = bar_open * (1.0 - slippage_bps / 10_000.0)
            exit_reason = "gap_stop"
            break
        if use_vwma_alert and position > entry_position and alerts[position - 1]:
            exit_position = position
            exit_price = bar_open * (1.0 - slippage_bps / 10_000.0)
            exit_reason = "vwma_alert"
            break
        if lows[position] <= stop_price:
            exit_position = position
            exit_price = stop_price * (1.0 - slippage_bps / 10_000.0)
            exit_reason = "stop"
            break

    return {
        "entry_time": evaluated.index[entry_position],
        "entry_price": entry_price,
        "exit_time": evaluated.index[exit_position],
        "exit_price": exit_price,
        "exit_reason": exit_reason,
        "return_pct": (exit_price / entry_price - 1.0) * 100.0,
        "holding_bars": exit_position - entry_position,
    }


def _summarize_trades(trades: list[dict[str, Any]]) -> dict[str, Any]:
    if not trades:
        return {
            "entries": 0,
            "avg_return_pct": 0.0,
            "median_return_pct": 0.0,
            "win_rate_pct": 0.0,
            "avg_holding_bars": 0.0,
            "exit_reasons": {},
            "pct_exits_by_alert": 0.0,
        }
    frame = pd.DataFrame(trades)
    reasons = frame["exit_reason"].value_counts().to_dict()
    return {
        "entries": int(len(frame)),
        "avg_return_pct": round(float(frame["return_pct"].mean()), 4),
        "median_return_pct": round(float(frame["return_pct"].median()), 4),
        "win_rate_pct": round(float((frame["return_pct"] > 0.0).mean() * 100.0), 2),
        "avg_holding_bars": round(float(frame["holding_bars"].mean()), 2),
        "exit_reasons": {str(key): int(value) for key, value in reasons.items()},
        "pct_exits_by_alert": round(
            float((frame["exit_reason"] == "vwma_alert").mean() * 100.0), 2
        ),
    }


def summarize_alert_events(
    evaluated: pd.DataFrame,
    horizons: tuple[int, ...] = (1, 4, 13, 26),
) -> dict[str, Any]:
    """Summarize forward returns after confirmed breakdown alerts.

    Forward returns use close-to-close changes after the alert bar. They are
    descriptive diagnostics only and are not a tradable P&L calculation.
    """

    alert = evaluated["alert"].to_numpy(dtype=bool)
    evaluated_mask = evaluated["evaluated"].to_numpy(dtype=bool)
    result: dict[str, Any] = {
        "alerts": int(alert.sum()),
        "evaluated_bars": int(evaluated_mask.sum()),
        "tier_counts": {
            str(key): int(value)
            for key, value in evaluated["tier"].value_counts(dropna=True).items()
        },
        "forward_returns": {},
    }
    close = evaluated["close"].astype("float64")
    for horizon in horizons:
        forward = (close.shift(-horizon) / close - 1.0) * 100.0
        alert_values = forward[alert].dropna()
        baseline_values = forward[evaluated_mask].dropna()
        result["forward_returns"][str(horizon)] = {
            "alert_mean_pct": round(float(alert_values.mean()), 4)
            if not alert_values.empty
            else None,
            "alert_negative_pct": round(float((alert_values < 0).mean() * 100.0), 2)
            if not alert_values.empty
            else None,
            "baseline_mean_pct": round(float(baseline_values.mean()), 4)
            if not baseline_values.empty
            else None,
            "baseline_negative_pct": round(float((baseline_values < 0).mean() * 100.0), 2)
            if not baseline_values.empty
            else None,
            "window_alert_obs": int(alert_values.size),
            "window_baseline_obs": int(baseline_values.size),
        }
    return result


def run_exit_overlay_backtest(
    bars: pd.DataFrame,
    params: VWMABreakdownParams | None = None,
    *,
    static_stop_pct: float = 0.16,
    slippage_bps: float = 5.0,
) -> dict[str, Any]:
    """Compare static -16% exit, VWMA breakdown overlay (+static backstop), and buy-and-hold.

    To avoid inventing an entry rule that the supplied specification does not
    define, the diagnostic evaluates every eligible session-open entry as a
    hypothetical existing long position. Each entry is simulated independently
    until exit or end of data. A confirmed alert at bar close exits at the next
    bar open. The VWMA variant keeps the static -16% stop as a hard backstop so
    a gap or missing alert cannot create unlimited downside.

    This is an exploratory exit-overlay diagnostic, not a complete strategy
    backtest and not Gate-2 evidence.
    """

    if not 0.0 < static_stop_pct < 1.0:
        raise ValueError("static_stop_pct must be in (0, 1).")
    if slippage_bps < 0.0:
        raise ValueError("slippage_bps must be non-negative.")
    params = params or VWMABreakdownParams()
    evaluated = compute_vwma_features(bars, params)
    entry_positions = _session_open_entries(evaluated)
    static_trades: list[dict[str, Any]] = []
    overlay_trades: list[dict[str, Any]] = []
    for entry_position in entry_positions:
        static_trades.append(
            _simulate_entry_exit(
                evaluated,
                entry_position,
                static_stop_pct=static_stop_pct,
                use_vwma_alert=False,
                slippage_bps=slippage_bps,
            )
        )
        overlay_trades.append(
            _simulate_entry_exit(
                evaluated,
                entry_position,
                static_stop_pct=static_stop_pct,
                use_vwma_alert=True,
                slippage_bps=slippage_bps,
            )
        )

    first = evaluated.iloc[entry_positions[0]] if entry_positions else evaluated.iloc[-1]
    last = evaluated.iloc[-1]
    buy_and_hold_return_pct = (
        (float(last["close"]) / float(first["open"]) - 1.0) * 100.0
        if len(evaluated)
        else 0.0
    )
    static_summary = _summarize_trades(static_trades)
    overlay_summary = _summarize_trades(overlay_trades)
    return {
        "symbol": params.symbol,
        "start": evaluated.index[0],
        "end": evaluated.index[-1],
        "static_stop_pct": static_stop_pct * 100.0,
        "slippage_bps": slippage_bps,
        "eligible_session_open_entries": len(entry_positions),
        "first_entry_time": first.name if entry_positions else None,
        "buy_and_hold_return_pct": round(buy_and_hold_return_pct, 4),
        "static_stop": static_summary,
        "vwma_overlay_with_static_backstop": overlay_summary,
        "avg_return_delta_pct": round(
            overlay_summary["avg_return_pct"] - static_summary["avg_return_pct"], 4
        ),
        "median_return_delta_pct": round(
            overlay_summary["median_return_pct"] - static_summary["median_return_pct"],
            4,
        ),
        "alert_diagnostics": summarize_alert_events(evaluated),
    }


if __name__ == "__main__":  # pragma: no cover - manual smoke helper
    dates = pd.date_range("2026-01-02 15:00", periods=25, freq="B", tz=MARKET_TZ)
    closes = [100.0] * 19 + [98.0, 96.0, 94.0, 92.0, 91.0, 90.0]
    volumes = [100.0] * 22 + [200.0, 120.0, 100.0]
    sample = pd.DataFrame(
        {
            "open": closes,
            "high": [value + 0.5 for value in closes],
            "low": [value - 0.5 for value in closes],
            "close": closes,
            "volume": volumes,
        },
        index=dates,
    )
    monitor = VWMAVolumeBreakdownStrategy(VWMABreakdownParams(symbol="SAMPLE"))
    decision = monitor.latest_decision(sample)
    print("Smoke decision:", decision)
    print(run_exit_overlay_backtest(sample, VWMABreakdownParams(symbol="SAMPLE")))
