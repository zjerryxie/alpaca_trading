"""Tests for the Session VWAP + VWMA/EXPMA breakdown research strategy."""

from __future__ import annotations

import json

import pandas as pd
import pytest

from research import vwma_monitor
from research.strategies.vwma_volume_breakdown import (
    ACTION_EXIT_ALERT,
    ACTION_HOLD,
    ACTION_WATCH_TIGHTEN_STOP,
    TIER_CONFIRMED_BREAKDOWN,
    TIER_EARLY_WARNING,
    TIER_HOLD,
    VWMABreakdownParams,
    VWMAVolumeBreakdownStrategy,
    compute_vwma_features,
    run_exit_overlay_backtest,
    summarize_alert_events,
)

TZ = "America/New_York"


def _daily_bars(
    closes: list[float],
    volumes: list[float],
    *,
    time: str = "15:00",
    lows: list[float] | None = None,
    highs: list[float] | None = None,
) -> pd.DataFrame:
    index = pd.date_range(
        f"2026-01-02 {time}", periods=len(closes), freq="B", tz=TZ
    )
    # Default high/low keep typical price above close so Session VWAP is
    # above close on a single-bar session.
    if lows is None:
        lows = [value + 0.2 for value in closes]
    if highs is None:
        highs = [value + 1.0 for value in closes]
    return pd.DataFrame(
        {
            "open": closes,
            "high": highs,
            "low": lows,
            "close": closes,
            "volume": volumes,
        },
        index=index,
    )


def _breakdown_bars() -> pd.DataFrame:
    # The final bar follows the alert so the exit overlay can fill at the next
    # bar open after the confirmed alert.
    closes = [100.0] * 17 + [99.5, 99.0, 98.0, 96.0, 94.0, 92.0, 90.0, 89.5]
    volumes = [100.0] * 23 + [200.0, 100.0]
    return _daily_bars(closes, volumes)


def _early_warning_bars() -> pd.DataFrame:
    closes = [100.0] * 19 + [99.8, 99.6, 99.4, 99.2, 99.0]
    volumes = [100.0] * 24
    return _daily_bars(closes, volumes)


def test_params_validate_windows_and_thresholds():
    with pytest.raises(ValueError, match="fast < slow < trend"):
        VWMABreakdownParams(fast_window=10, slow_window=5, trend_window=20).validate()
    with pytest.raises(ValueError, match="high_conviction_volume"):
        VWMABreakdownParams(
            volume_conviction_min=1.5, high_conviction_volume=1.3
        ).validate()
    with pytest.raises(ValueError, match="volume_min_periods"):
        VWMABreakdownParams(
            volume_lookback_sessions=5, volume_min_periods=6
        ).validate()
    with pytest.raises(ValueError, match="HH:MM"):
        VWMABreakdownParams(moc_bar_start_et="4pm").validate()


def test_corrected_bearish_stack_and_confirmed_breakdown_alert():
    params = VWMABreakdownParams(symbol="TEST")
    features = compute_vwma_features(_breakdown_bars(), params)
    alert_row = features.loc[features["alert"]].iloc[-1]
    assert alert_row["close"] < alert_row["vwma_fast"] < alert_row["vwma_slow"]
    assert alert_row["vwma_gap"] == pytest.approx(
        alert_row["vwma_slow"] - alert_row["vwma_fast"]
    )
    assert alert_row["vwma_gap"] > 0
    assert alert_row["vwma_gap_pct"] >= params.min_gap_pct
    assert alert_row["volume_ratio_tod"] >= params.volume_conviction_min
    assert alert_row["close"] < alert_row["session_vwap"]
    assert alert_row["close"] < alert_row["expma_fast"] < alert_row["expma_slow"]
    assert alert_row["tier"] == TIER_CONFIRMED_BREAKDOWN
    assert alert_row["action"] == ACTION_EXIT_ALERT
    assert bool(alert_row["alert"]) is True

    strategy = VWMAVolumeBreakdownStrategy(params)
    signals = strategy.generate_signals(_breakdown_bars())
    assert "signal" in signals
    assert {"session_vwap", "expma_fast", "expma_slow", "expma_trend"} <= set(
        signals.columns
    )
    assert set(signals["signal"].unique()).issubset({-1, 0})
    assert (signals["signal"] == -1).any()
    assert not (signals["signal"] == 1).any()


def test_early_warning_tier_uses_expma_and_session_vwap():
    params = VWMABreakdownParams(symbol="TEST")
    features = compute_vwma_features(_early_warning_bars(), params)
    row = features.iloc[-1]
    assert row["close"] < row["expma_fast"] < row["expma_slow"]
    assert row["close"] < row["session_vwap"]
    assert row["volume_ratio_tod"] == pytest.approx(1.0)
    assert bool(row["expma_bearish_stack"]) is True
    assert bool(row["early_warning"]) is True
    assert row["tier"] == TIER_EARLY_WARNING
    assert row["action"] == ACTION_WATCH_TIGHTEN_STOP
    assert not bool(row["alert"])


def test_confirmed_alert_requires_close_below_session_vwap():
    bars = _breakdown_bars()
    initial = compute_vwma_features(bars, VWMABreakdownParams(symbol="TEST"))
    alert_time = initial.index[initial["alert"]][-1]
    # Make the alert session's typical price below its close while preserving
    # the bearish VWMA stack and volume spike.
    bars.loc[alert_time, "high"] = 90.2
    bars.loc[alert_time, "low"] = 80.0
    features = compute_vwma_features(bars, VWMABreakdownParams(symbol="TEST"))
    row = features.loc[alert_time]
    assert bool(row["bearish_stack"]) is True
    assert bool(row["meaningful_gap"]) is True
    assert bool(row["volume_conviction"]) is True
    assert row["close"] > row["session_vwap"]
    assert bool(row["below_session_vwap"]) is False
    assert bool(row["alert"]) is False
    assert row["action"] == ACTION_HOLD


def test_flat_or_mild_price_above_vwap_holds():
    bars = _daily_bars([100.0] * 24, [100.0] * 24)
    features = compute_vwma_features(bars, VWMABreakdownParams(symbol="TEST"))
    row = features.iloc[-1]
    assert row["close"] == pytest.approx(row["session_vwap"] - 0.4)
    assert row["tier"] == TIER_HOLD
    assert row["action"] == ACTION_HOLD
    assert not bool(row["alert"])

    # Flat close is not a bearish EXPMA stack even though close < VWAP.
    flat = _daily_bars([100.0] * 24, [100.0] * 24)
    flat_features = compute_vwma_features(
        flat, VWMABreakdownParams(symbol="TEST")
    )
    assert flat_features.iloc[-1]["close"] < flat_features.iloc[-1]["session_vwap"]
    assert not bool(flat_features.iloc[-1]["expma_bearish_stack"])
    assert not bool(flat_features.iloc[-1]["bearish_stack"])
    assert flat_features.iloc[-1]["tier"] == TIER_HOLD


def test_session_vwap_resets_each_session_with_typical_price_weights():
    rows = [
        {"open": 10.0, "high": 12.0, "low": 9.0, "close": 9.0, "volume": 10.0},
        {"open": 9.0, "high": 15.0, "low": 9.0, "close": 15.0, "volume": 30.0},
        {"open": 20.0, "high": 24.0, "low": 18.0, "close": 21.0, "volume": 5.0},
        {"open": 21.0, "high": 27.0, "low": 18.0, "close": 24.0, "volume": 5.0},
    ]
    index = pd.DatetimeIndex(
        [
            pd.Timestamp("2026-01-02 09:30", tz=TZ),
            pd.Timestamp("2026-01-02 10:00", tz=TZ),
            pd.Timestamp("2026-01-05 09:30", tz=TZ),
            pd.Timestamp("2026-01-05 10:00", tz=TZ),
        ]
    )
    bars = pd.DataFrame(rows, index=index)
    features = compute_vwma_features(bars, VWMABreakdownParams(symbol="TEST"))
    typical = (bars["high"] + bars["low"] + bars["close"]) / 3.0
    day1_bar1 = typical.iloc[0]
    day1_bar2 = (
        typical.iloc[0] * bars["volume"].iloc[0]
        + typical.iloc[1] * bars["volume"].iloc[1]
    ) / (bars["volume"].iloc[0] + bars["volume"].iloc[1])
    day2_bar1 = typical.iloc[2]
    assert features["session_vwap"].iloc[0] == pytest.approx(day1_bar1)
    assert features["session_vwap"].iloc[1] == pytest.approx(day1_bar2)
    assert features["session_vwap"].iloc[2] == pytest.approx(day2_bar1)


def test_time_of_day_volume_normalization_and_no_current_bar_lookahead():
    # 22 sessions x 2 bars: morning volume 1000, afternoon 100. The final
    # afternoon bar has volume 150 => 150 / prior same-time average (100).
    rows: list[dict[str, float]] = []
    index = []
    for session in pd.bdate_range("2026-01-02", periods=22, tz=TZ):
        for clock, volume in (("10:00", 1000.0), ("15:00", 100.0)):
            index.append(pd.Timestamp(f"{session.date()} {clock}", tz=TZ))
            rows.append(
                {
                    "open": 100.0,
                    "high": 101.0,
                    "low": 99.0,
                    "close": 100.0,
                    "volume": volume,
                }
            )
    rows[-1]["volume"] = 150.0
    bars = pd.DataFrame(rows, index=pd.DatetimeIndex(index))
    base_params = VWMABreakdownParams(symbol="TEST")
    features = compute_vwma_features(bars, base_params)
    last = features.iloc[-1]
    assert last["tod_avg_volume"] == pytest.approx(100.0)
    assert last["volume_ratio_tod"] == pytest.approx(1.5)

    # Current bar volume must not enter its own time-of-day benchmark.
    changed = bars.copy()
    changed.iloc[-1, changed.columns.get_loc("volume")] = 900.0
    features_changed = compute_vwma_features(changed, base_params)
    changed_last = features_changed.iloc[-1]
    assert changed_last["tod_avg_volume"] == pytest.approx(100.0)
    assert changed_last["volume_ratio_tod"] == pytest.approx(9.0)


def test_closing_moc_bar_is_excluded_from_alerts_and_decision_requires_ready_bar():
    bars = _daily_bars(
        _breakdown_bars()["close"].tolist(),
        _breakdown_bars()["volume"].tolist(),
        time="15:45",
    )
    monitor = VWMAVolumeBreakdownStrategy(VWMABreakdownParams(symbol="TEST"))
    features = monitor.evaluate(bars)
    assert features["is_moc_bar"].all()
    assert features["tier"].isna().all()
    assert not features["alert"].any()
    decision = monitor.latest_decision(bars)
    assert decision["status"] == "moc_excluded"
    assert decision["action"] is None
    assert decision["alert"] is False


def test_atr_gap_fallback_is_optional_and_configurable():
    # Small percentage gap (<0.25%) but large gap relative to ATR.
    closes = [100.0] * 19 + [99.9, 99.8, 99.7, 99.6, 99.5, 99.4]
    highs = [value + 0.3 for value in closes]
    lows = [value - 0.1 for value in closes]
    volumes = [100.0] * 22 + [200.0, 120.0, 200.0]
    bars = _daily_bars(closes, volumes, highs=highs, lows=lows)

    default_features = compute_vwma_features(
        bars, VWMABreakdownParams(symbol="TEST")
    )
    default_row = default_features.iloc[-1]
    assert default_row["vwma_gap_pct"] < 0.0025
    assert bool(default_row["meaningful_gap"]) is False

    atr_features = compute_vwma_features(
        bars, VWMABreakdownParams(symbol="TEST", min_gap_atr_mult=0.15)
    )
    atr_row = atr_features.iloc[-1]
    assert atr_row["vwma_gap"] >= 0.15 * atr_row["atr"]
    assert bool(atr_row["meaningful_gap"]) is True
    assert atr_row["tier"] == TIER_CONFIRMED_BREAKDOWN


def test_exit_overlay_backtest_uses_next_bar_open_after_alert():
    bars = _breakdown_bars()
    params = VWMABreakdownParams(symbol="TEST")
    result = run_exit_overlay_backtest(
        bars, params, static_stop_pct=0.16, slippage_bps=0.0
    )
    assert result["eligible_session_open_entries"] > 0
    overlay = result["vwma_overlay_with_static_backstop"]
    static = result["static_stop"]
    assert overlay["exit_reasons"].get("vwma_alert", 0) > 0
    assert "vwma_alert" not in static["exit_reasons"]
    diagnostics = summarize_alert_events(
        compute_vwma_features(bars, params), horizons=(1,)
    )
    assert diagnostics["alerts"] == 1


def test_intraday_extended_hours_bars_are_excluded_from_features_and_alerts():
    index = []
    rows = []
    for session in pd.bdate_range("2026-01-02", periods=22, tz=TZ):
        for clock, volume in (("08:00", 1000.0), ("10:00", 100.0)):
            index.append(pd.Timestamp(f"{session.date()} {clock}", tz=TZ))
            rows.append(
                {
                    "open": 100.0,
                    "high": 101.0,
                    "low": 99.0,
                    "close": 100.0,
                    "volume": volume,
                }
            )
    bars = pd.DataFrame(rows, index=pd.DatetimeIndex(index))
    features = compute_vwma_features(bars, VWMABreakdownParams(symbol="TEST"))
    outside = features[features["outside_regular_hours"]]
    inside = features[~features["outside_regular_hours"]]
    assert len(outside) == 22
    assert len(inside) == 22
    assert not outside["evaluated"].any()
    assert outside["tier"].isna().all()
    assert inside["evaluated"].any()


def test_feature_validation_rejects_missing_columns_duplicates_and_bad_values():
    bars = _breakdown_bars()
    with pytest.raises(ValueError, match="missing required columns"):
        compute_vwma_features(bars.drop(columns=["volume"]))
    duplicated = pd.concat([bars, bars.iloc[[-1]]])
    with pytest.raises(ValueError, match="duplicate timestamps"):
        compute_vwma_features(duplicated)
    bad = bars.copy()
    bad.iloc[-1, bad.columns.get_loc("close")] = -1.0
    with pytest.raises(ValueError, match="positive"):
        compute_vwma_features(bad)


def test_monitor_cli_reads_parquet_and_reports_action(tmp_path, capsys):
    bars = _early_warning_bars()
    path = tmp_path / "bars.parquet"
    bars.to_parquet(path)
    assert (
        vwma_monitor.main(
            ["--symbol", "TEST", "--parquet", str(path), "--json"]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert len(payload) == 1
    assert payload[0]["symbol"] == "TEST"
    assert payload[0]["tier"] == TIER_EARLY_WARNING
    assert payload[0]["action"] == ACTION_WATCH_TIGHTEN_STOP
    assert payload[0]["session_vwap"] is not None
    assert payload[0]["expma_fast"] is not None
    assert payload[0]["alert"] is False

    assert vwma_monitor.main(["--symbol", "TEST", "--parquet", str(path)]) == 0
    text = capsys.readouterr().out
    assert "TEST" in text
    assert "WATCH_TIGHTEN_STOP" in text
    assert "session_vwap=" in text


def test_monitor_cli_reports_errors_for_unready_data(tmp_path, capsys):
    bars = _daily_bars([100.0, 101.0], [100.0, 100.0])
    path = tmp_path / "short.parquet"
    bars.to_parquet(path)
    assert vwma_monitor.main(["--symbol", "TEST", "--parquet", str(path)]) == 1
    out = capsys.readouterr().out
    assert "WARMUP" in out
