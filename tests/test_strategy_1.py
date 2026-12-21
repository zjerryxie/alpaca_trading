"""Tests for the strategy_1 TECL crossover backtest workflow (no network)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from backtest.evidence import DEFAULT_BPS_LEVELS
from profiles.strategy_1.backtest import (
    WalkForwardFold,
    run_strategy_1,
    run_strategy_1_evidence,
    run_strategy_1_research,
    run_strategy_1_walk_forward,
    slice_window,
)
from profiles.strategy_1.execution import build_client_order_id, latest_target
from profiles.strategy_1.config import (
    FAST_WINDOW_2_WEEKS,
    SLOW_WINDOW_3_MONTHS,
    Strategy1Config,
)


def _frame() -> pd.DataFrame:
    idx = pd.bdate_range("2025-11-03", periods=180, tz="UTC")
    close = np.array(
        [100.0 + i * 0.4 for i in range(60)]
        + [124.0 - i * 0.5 for i in range(60)]
        + [94.0 + i * 0.7 for i in range(60)]
    )
    return pd.DataFrame(
        {
            "open": close - 0.1,
            "high": close + 1.0,
            "low": close - 1.0,
            "close": close,
            "volume": 1_000_000,
        },
        index=idx,
    )


def _carry_frame() -> pd.DataFrame:
    idx = pd.bdate_range("2025-11-03", periods=150, tz="UTC")
    close = np.array(
        [100.0 + i * 0.5 for i in range(100)]
        + [150.0 - i * 0.8 for i in range(50)]
    )
    return pd.DataFrame(
        {
            "open": close - 0.1,
            "high": close + 1.0,
            "low": close - 1.0,
            "close": close,
            "volume": 1_000_000,
        },
        index=idx,
    )


def test_windows_map_two_weeks_and_three_months_to_trading_bars():
    assert FAST_WINDOW_2_WEEKS == 10
    assert SLOW_WINDOW_3_MONTHS == 63
    cfg = Strategy1Config()
    assert cfg.fast_window == 10
    assert cfg.slow_window == 63
    assert cfg.symbol == "TECL"
    assert cfg.start_date == "2018-01-01"
    assert cfg.end_date == "2026-12-18"
    assert cfg.oos_ratio == 0.30
    assert cfg.walk_forward_folds == 5


def test_config_rejects_invalid_windows_and_dates():
    with pytest.raises(ValueError, match="strictly smaller"):
        Strategy1Config(fast_window=63, slow_window=63).validate()
    with pytest.raises(ValueError, match="before"):
        Strategy1Config(start_date="2026-12-18", end_date="2026-01-01").validate()
    with pytest.raises(ValueError, match="oos_ratio"):
        Strategy1Config(oos_ratio=1.0).validate()
    with pytest.raises(ValueError, match="walk_forward_folds"):
        Strategy1Config(walk_forward_folds=0).validate()


def test_slice_window_is_inclusive_and_utc():
    cfg = Strategy1Config()
    start, end = cfg.window_bounds()
    sliced = slice_window(_frame(), start, end)
    assert not sliced.empty
    assert sliced.index.min() >= pd.Timestamp(start)
    assert sliced.index.max() <= pd.Timestamp(end)
    assert str(sliced.index.tz) == "UTC"


def test_strategy_1_runs_with_injected_data_and_no_alpaca_keys():
    cfg = Strategy1Config()
    frame = _frame()
    report = run_strategy_1(cfg, data={"TECL": frame, "SPY": frame})

    assert report.symbol == "TECL"
    assert report.strategy == "SMA_10_63"
    assert report.benchmark_symbol == "SPY"
    assert report.total_trades > 0
    assert report.initial_capital == 10_000.0


def test_evidence_retains_warmup_and_runs_oos_sweep():
    frame = _frame()
    cfg = Strategy1Config(
        start_date=str(frame.index[0].date()),
        end_date=str(frame.index[-1].date()),
    )
    result = run_strategy_1_evidence(cfg, data={"TECL": frame, "SPY": frame})

    assert result["in_sample_bars"] + result["out_of_sample_bars"] == len(frame)
    assert result["split_date"] == frame.index[result["in_sample_bars"]]
    assert result["in_sample"].strategy == "SMA_10_63"
    assert result["out_of_sample"].strategy == "SMA_10_63"
    assert result["out_of_sample"].initial_capital == 10_000.0
    assert len(result["slippage_sweep"]) == len(DEFAULT_BPS_LEVELS)
    assert [bps for bps, _ in result["slippage_sweep"]] == list(DEFAULT_BPS_LEVELS)


def test_evidence_carries_long_position_into_oos():
    frame = _carry_frame()
    cfg = Strategy1Config(
        start_date=str(frame.index[0].date()),
        end_date=str(frame.index[-1].date()),
        oos_ratio=1 / 3,
    )
    result = run_strategy_1_evidence(cfg, data={"TECL": frame, "SPY": frame})

    assert result["initial_target_pos"] == 1
    assert result["out_of_sample"].total_trades >= 2


def test_walk_forward_splits_oos_tail_and_compares_buy_and_hold():
    frame = _carry_frame()
    cfg = Strategy1Config(
        start_date=str(frame.index[0].date()),
        end_date=str(frame.index[-1].date()),
        oos_ratio=1 / 3,
        walk_forward_folds=5,
    )
    result = run_strategy_1_walk_forward(cfg, data={"TECL": frame, "SPY": frame})

    folds: list[WalkForwardFold] = result["folds"]
    assert len(folds) == 5
    assert all(isinstance(fold, WalkForwardFold) for fold in folds)
    assert sum(fold.oos_bars for fold in folds) == 50
    assert [fold.fold for fold in folds] == [1, 2, 3, 4, 5]
    assert folds[0].oos_start > frame.index[99]
    assert result["split_dates"] == [fold.oos_start for fold in folds]
    assert folds[0].initial_target_pos == 1
    assert all(fold.strategy.initial_capital == 10_000.0 for fold in folds)
    assert all(fold.buy_hold.strategy == "BUY_HOLD_TECL" for fold in folds)
    assert result["summary"]["folds"] == 5
    assert result["summary"]["total_oos_bars"] == 50
    assert [bps for bps, _ in result["slippage_sweep"]] == list(DEFAULT_BPS_LEVELS)


def test_walk_forward_rejects_too_few_oos_bars():
    frame = _carry_frame()
    cfg = Strategy1Config(
        start_date=str(frame.index[0].date()),
        end_date=str(frame.index[-1].date()),
        oos_ratio=0.01,
        walk_forward_folds=5,
    )
    with pytest.raises(ValueError, match="OOS bars for 5 walk-forward folds"):
        run_strategy_1_walk_forward(cfg, data={"TECL": frame, "SPY": frame})


def test_research_ranks_is_candidates_without_touching_oos():
    frame = _frame()
    cfg = Strategy1Config(
        start_date=str(frame.index[0].date()),
        end_date=str(frame.index[-1].date()),
        oos_ratio=0.30,
    )
    result = run_strategy_1_research(
        cfg,
        data={"TECL": frame, "SPY": frame},
        fast_grid=(5, 10),
        slow_grid=(40, 63),
        top_n=5,
    )

    assert result["candidates_tested"] == 4
    assert len(result["ranked"]) == 4
    assert result["split_date"] == frame.index[result["in_sample_bars"]]
    assert result["in_sample_bars"] + result["out_of_sample_bars"] == len(frame)
    assert result["frozen"] is not None
    assert result["frozen"].fast_window == 10
    assert result["frozen"].slow_window == 63
    # Best candidate is chosen by IS Sharpe only.
    sharpes = [c.score for c in result["ranked"]]
    assert sharpes == sorted(sharpes, reverse=True)


def test_paper_helpers_are_deterministic_and_use_frozen_windows():
    cfg = Strategy1Config(fast_window=10, slow_window=63)
    frame = _frame()
    target, close, ts = latest_target(cfg, frame)
    assert target in {0, 1}
    assert close > 0
    assert ts == frame.index[-1]

    cid1 = build_client_order_id("alpaca", "XLK", "buy", frame.index[-1])
    cid2 = build_client_order_id("alpaca", "XLK", "buy", frame.index[-1])
    assert cid1 == cid2
    assert len(cid1) <= 48
    assert "xlk" in cid1.lower()
    assert "b" in cid1.lower()
