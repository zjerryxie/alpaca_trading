"""Tests for the buy-with-stop-loss exploratory backtest (no network)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

import backtest.cli as backtest_cli
from backtest.buy_with_stop_loss import (
    BuyWithStopLossConfig,
    compute_indicators,
    format_buy_with_stop_loss_report,
    normalize_daily_bars,
    run_buy_with_stop_loss,
    simulate_stop_loss,
)
from core.reporting import RunOutput


def _base_frame(periods: int = 80) -> pd.DataFrame:
    """Oscillating uptrend with ET-midnight timestamps (Alpaca day convention)."""
    idx = pd.bdate_range("2025-01-02", periods=periods, tz="America/New_York")
    steps = np.arange(periods)
    close = 100.0 + 0.6 * steps + 5.0 * np.sin(steps / 2.0)
    open_ = close - 0.2
    high = np.maximum(open_, close) + 1.0
    low = np.minimum(open_, close) - 1.0
    return pd.DataFrame(
        {
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": 1_000_000.0,
        },
        index=idx,
    )


def _window_cfg(frame: pd.DataFrame, start_idx: int, end_idx: int, **overrides) -> BuyWithStopLossConfig:
    kwargs = dict(
        symbol="TEST",
        benchmark_symbol="BENCH",
        start_date=frame.index[start_idx].date().isoformat(),
        end_date=frame.index[end_idx].date().isoformat(),
        entry_at="open",
        initial_capital=100_000.0,
        k=5.0,
        rotation_days=14,
        slippage_bps=0.0,
    )
    kwargs.update(overrides)
    return BuyWithStopLossConfig(**kwargs)


def test_normalize_daily_bars_cleans_and_normalizes_dates():
    frame = _base_frame(5)
    frame.index = frame.index.tz_convert("UTC")
    duplicated = pd.concat([frame, frame.iloc[[0]]])
    normalized = normalize_daily_bars(duplicated)
    assert isinstance(normalized.index, pd.DatetimeIndex)
    assert normalized.index.tz is None
    assert list(normalized.index) == [
        pd.Timestamp(day.date()) for day in frame.index
    ]
    assert normalized.index.is_monotonic_increasing
    assert len(normalized) == 5

    with pytest.raises(ValueError, match="missing columns"):
        normalize_daily_bars(frame.drop(columns=["close"]))
    with pytest.raises(ValueError, match="no valid OHLC"):
        normalize_daily_bars(frame.assign(open=-1.0))


def test_indicators_are_lagged_and_use_completed_bars():
    frame = _base_frame(70)
    indicators = compute_indicators(frame, sigma_window=42, atr_window=14)

    # sigma first becomes valid after 42 returns plus the one-bar shift.
    assert indicators["sigma"].iloc[:42].isna().all()
    assert pd.notna(indicators["sigma"].iloc[43])
    assert pd.notna(indicators["atr_pct"].iloc[15])

    # Changing the last bar's close cannot alter that bar's lagged sigma/ATR.
    original_last = indicators.iloc[-1][["sigma", "atr", "atr_pct"]].copy()
    mutated = frame.copy()
    mutated.iloc[-1, mutated.columns.get_loc("close")] *= 1.5
    mutated_last = compute_indicators(mutated).iloc[-1][["sigma", "atr", "atr_pct"]]
    pd.testing.assert_series_equal(original_last, mutated_last.astype(float))


def test_non_reset_gap_through_stop_fills_at_open():
    frame = _base_frame(80)
    indicators = compute_indicators(frame)
    cfg = _window_cfg(frame, 60, 62)
    baseline = simulate_stop_loss(frame, cfg, indicators=indicators)
    assert baseline.report.triggered is False
    stop = baseline.trace[1]["stop"]
    limit = baseline.trace[1]["limit"]
    assert stop > limit

    trigger_day = frame.index[61]
    frame.loc[trigger_day, "open"] = (stop + limit) / 2.0
    frame.loc[trigger_day, "high"] = (stop + limit) / 2.0 + 0.05
    frame.loc[trigger_day, "low"] = limit - 1.0
    frame.loc[trigger_day, "close"] = limit - 0.5

    variant = simulate_stop_loss(frame, cfg, indicators=compute_indicators(frame))
    report = variant.report
    assert report.triggered is True
    assert report.exit_date == trigger_day.date().isoformat()
    assert report.exit_price == pytest.approx(frame.loc[trigger_day, "open"])
    assert report.exit_reason == "gap through stop, filled at open"
    assert report.triggered_not_filled is False
    assert report.stop_at_trigger == pytest.approx(stop, abs=1e-4)
    assert report.limit_at_trigger == pytest.approx(limit, abs=1e-4)


def test_non_reset_intraday_trigger_fills_at_limit():
    frame = _base_frame(80)
    indicators = compute_indicators(frame)
    cfg = _window_cfg(frame, 60, 62)
    baseline = simulate_stop_loss(frame, cfg, indicators=indicators)
    stop = baseline.trace[1]["stop"]
    limit = baseline.trace[1]["limit"]

    trigger_day = frame.index[61]
    frame.loc[trigger_day, "open"] = stop * 1.05
    frame.loc[trigger_day, "high"] = stop * 1.10
    frame.loc[trigger_day, "low"] = limit - 0.5
    frame.loc[trigger_day, "close"] = limit

    variant = simulate_stop_loss(frame, cfg, indicators=compute_indicators(frame))
    assert variant.report.triggered is True
    assert variant.report.exit_date == trigger_day.date().isoformat()
    assert variant.report.exit_price == pytest.approx(limit, abs=1e-4)
    assert variant.report.exit_reason == "intraday trigger, filled at limit"


def test_triggered_but_unfilled_limit_is_reported_then_rests_and_fills():
    frame = _base_frame(80)
    indicators = compute_indicators(frame)
    cfg = _window_cfg(frame, 60, 61)
    baseline = simulate_stop_loss(
        frame, _window_cfg(frame, 60, 62), indicators=indicators
    )
    stop = baseline.trace[1]["stop"]
    limit = baseline.trace[1]["limit"]

    trigger_day = frame.index[61]
    frame.loc[trigger_day, "open"] = stop * 1.02
    frame.loc[trigger_day, "high"] = stop * 1.05
    frame.loc[trigger_day, "low"] = (stop + limit) / 2.0
    frame.loc[trigger_day, "close"] = stop * 1.01

    unfilled = simulate_stop_loss(frame, cfg, indicators=compute_indicators(frame))
    assert unfilled.report.triggered is True
    assert unfilled.report.triggered_not_filled is True
    assert unfilled.report.exit_date is None
    assert unfilled.report.exit_reason == "triggered but limit not filled"
    # Equity is marked at the final close while the limit keeps resting.
    expected_mark = unfilled.report.shares * float(frame.loc[trigger_day, "close"])
    assert unfilled.report.final_equity == pytest.approx(expected_mark, abs=0.02)
    assert unfilled.report.final_limit == pytest.approx(limit, abs=1e-4)

    # Next session opens above the resting limit: sell limit fills at open.
    next_day = frame.index[62]
    frame.loc[next_day, "open"] = limit * 1.03
    frame.loc[next_day, "high"] = limit * 1.05
    frame.loc[next_day, "low"] = limit * 1.01
    frame.loc[next_day, "close"] = limit * 1.04
    filled = simulate_stop_loss(
        frame, _window_cfg(frame, 60, 62), indicators=compute_indicators(frame)
    )
    assert filled.report.triggered is True
    assert filled.report.triggered_not_filled is False
    assert filled.report.exit_date == next_day.date().isoformat()
    assert filled.report.exit_price == pytest.approx(frame.loc[next_day, "open"])
    assert filled.report.exit_reason == "resting limit filled at open"


def test_daily_reset_recomputes_stop_from_prior_close_and_atr():
    frame = _base_frame(80)
    indicators = compute_indicators(frame)
    cfg = _window_cfg(frame, 60, 62)
    variant = simulate_stop_loss(
        frame, cfg, scenario="daily_reset", daily_reset=True, k=3.0, indicators=indicators
    )
    norm = normalize_daily_bars(frame)
    days = list(indicators.index[60:63])
    for index, day in enumerate(days):
        ref = norm.at[day, "open"] if index == 0 else norm.at[days[index - 1], "close"]
        expected_stop = ref * (1.0 - 3.0 * indicators.at[day, "atr_pct"])
        expected_limit = expected_stop * (
            1.0 - cfg.limit_offset_sigma * indicators.at[day, "atr_pct"]
        )
        assert variant.trace[index]["stop"] == pytest.approx(expected_stop, abs=1e-4)
        assert variant.trace[index]["limit"] == pytest.approx(expected_limit, abs=1e-4)
    assert variant.report.daily_reset is True
    assert variant.report.k == 3.0


def test_rotation_reanchors_peak_to_prior_close():
    frame = _base_frame(80)
    indicators = compute_indicators(frame)
    cfg = _window_cfg(frame, 60, 62, rotation_days=2)
    variant = simulate_stop_loss(
        frame, cfg, rotation_days=cfg.rotation_days, indicators=indicators
    )
    norm = normalize_daily_bars(frame)
    days = list(indicators.index[60:63])
    rotation_day = days[2]
    prior_close = norm.at[days[1], "close"]
    expected_stop = prior_close * (1.0 - 5.0 * indicators.at[rotation_day, "sigma"])
    assert variant.trace[2]["peak"] == pytest.approx(prior_close, abs=1e-4)
    assert variant.trace[2]["stop"] == pytest.approx(expected_stop, abs=1e-4)


def test_run_buy_with_stop_loss_with_injected_data_reports_all_variants():
    frame = _base_frame(80)
    cfg = _window_cfg(frame, 60, 62, symbol="MU", benchmark_symbol="SPY")
    data = {"MU": frame, "SPY": frame.copy()}
    result = run_buy_with_stop_loss(
        cfg, data=data, fetch_metadata={"provider": "injected", "rows": {"MU": 80}}
    )
    assert result["mode"] == "buy-with-stop-loss"
    assert result["pipeline_id"] == "buy_with_stop_loss"
    assert result["evidence_status"] == "exploratory_not_gate2"
    assert set(result["variants"]) == {"no_rotation", "rotation_14d", "daily_reset"}
    assert result["variants"]["no_rotation"]["report"]["buy_hold_final_equity"] == (
        result["buy_and_hold"]["final_equity"]
    )
    assert result["benchmark"]["symbol"] == "SPY"
    assert result["data_source"]["provider"] == "injected"
    assert len(result["traces"]["no_rotation"]) == 3

    body = format_buy_with_stop_loss_report(result, cfg)
    assert "Buy-with-stop-loss Backtest — MU" in body
    assert "exploratory daily-bar simulation" in body
    assert "No rotation" in body
    assert "Daily reset" in body


def test_buy_with_stop_loss_config_validates_inputs():
    cfg = BuyWithStopLossConfig(start_date="2026-11-09", end_date="2026-07-29")
    with pytest.raises(ValueError, match="start_date must be on or before end_date"):
        cfg.validate()
    with pytest.raises(ValueError, match="entry_at"):
        BuyWithStopLossConfig(entry_at="midday").validate()
    with pytest.raises(ValueError, match="initial_capital"):
        BuyWithStopLossConfig(initial_capital=0).validate()


def test_backtest_cli_maps_buy_with_stop_loss_mode(monkeypatch):
    captured = []

    def fake_workflow(cfg, *, use_cache=False):
        captured.append((cfg, use_cache))
        return RunOutput("Backtest", "ok", {"mode": "buy-with-stop-loss"})

    monkeypatch.setattr(backtest_cli, "run_buy_with_stop_loss_workflow", fake_workflow)
    backtest_cli.main(["--mode", "buy-with-stop-loss", "--no-report"])

    cfg, use_cache = captured[0]
    assert use_cache is False
    assert cfg.symbol == "MU"
    assert cfg.benchmark_symbol == "SPY"
    assert cfg.start_date == "2026-07-29"
    assert cfg.end_date == "2026-11-09"
    assert cfg.entry_at == "close"
    assert cfg.initial_capital == pytest.approx(100_000.0)
    assert cfg.k == pytest.approx(5.0)
    assert cfg.reset_k == pytest.approx(3.0)
    assert cfg.sigma_window == 42
    assert cfg.atr_window == 14
    assert cfg.limit_offset_sigma == pytest.approx(0.5)
    assert cfg.rotation_days == 14
    assert cfg.slippage_bps == pytest.approx(0.0)


def test_backtest_cli_rejects_symbol_outside_stop_loss_universe(monkeypatch, capsys):
    def should_not_run(*args, **kwargs):
        raise AssertionError("workflow should not run for out-of-universe symbol")

    monkeypatch.setattr(
        backtest_cli, "run_buy_with_stop_loss_workflow", should_not_run
    )
    with pytest.raises(SystemExit) as exc:
        backtest_cli.main(
            ["--mode", "buy-with-stop-loss", "--symbol", "AAPL", "--no-report"]
        )
    assert exc.value.code == 1
    assert "not in shared universe" in capsys.readouterr().out
