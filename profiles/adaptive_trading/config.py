"""Configuration for adaptive (regime-switching) strategy.

Defaults are research starting points. Freeze before OOS/paper evidence.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROFILE_DIR = Path(__file__).resolve().parent


def parse_utc_date(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=timezone.utc)


@dataclass(frozen=True)
class AdaptiveConfig:
    symbol: str = "XLK"
    benchmark_symbol: str = "SPY"

    # Dispatcher (regime)
    regime_fast_window: int = 20
    regime_slow_window: int = 63
    regime_slope_lookback: int = 10
    regime_slope_threshold: float = 0.01  # 1% slope over lookback => trending

    # Mean reversion layer
    mean_window: int = 20
    band_std_mult: float = 2.0
    base_stock_pct: float = 0.50
    tilt_pct: float = 0.30  # buy low => 80%, sell high => 20%

    # Trend layer (SMA + RSI)
    trend_fast_window: int = 10
    trend_slow_window: int = 63
    rsi_period: int = 14
    rsi_buy: float = 40.0
    rsi_sell: float = 70.0

    # Backtest
    start_date: str = "2026-01-01"
    end_date: str = "2026-12-18"
    initial_capital: float = 10_000.0
    slippage_bps: float = 5.0
    oos_ratio: float = 0.30
    data_dir: Path = PROFILE_DIR / "data"

    def window_bounds(self) -> tuple[datetime, datetime]:
        start = parse_utc_date(self.start_date)
        end = parse_utc_date(self.end_date) + timedelta(days=1) - timedelta(seconds=1)
        return start, end

    def validate(self) -> None:
        if not self.symbol.strip() or not self.benchmark_symbol.strip():
            raise ValueError("symbol and benchmark_symbol must not be empty.")
        for name, val in {
            "regime_fast_window": self.regime_fast_window,
            "regime_slow_window": self.regime_slow_window,
            "regime_slope_lookback": self.regime_slope_lookback,
            "mean_window": self.mean_window,
            "trend_fast_window": self.trend_fast_window,
            "trend_slow_window": self.trend_slow_window,
            "rsi_period": self.rsi_period,
        }.items():
            if val <= 1:
                raise ValueError(f"{name} must be > 1.")
        if self.regime_fast_window >= self.regime_slow_window:
            raise ValueError("regime_fast_window must be < regime_slow_window.")
        if self.trend_fast_window >= self.trend_slow_window:
            raise ValueError("trend_fast_window must be < trend_slow_window.")
        if self.regime_slope_threshold < 0:
            raise ValueError("regime_slope_threshold must be non-negative.")
        if self.band_std_mult <= 0:
            raise ValueError("band_std_mult must be positive.")
        for name, val in {"base_stock_pct": self.base_stock_pct, "tilt_pct": self.tilt_pct}.items():
            if not 0.0 <= val <= 1.0:
                raise ValueError(f"{name} must be between 0 and 1.")
        if not (0.0 <= self.base_stock_pct - self.tilt_pct <= 1.0):
            raise ValueError("base_stock_pct - tilt_pct must be between 0 and 1.")
        if not (0.0 <= self.base_stock_pct + self.tilt_pct <= 1.0):
            raise ValueError("base_stock_pct + tilt_pct must be between 0 and 1.")
        if not (0.0 < self.rsi_buy < self.rsi_sell < 100.0):
            raise ValueError("Require 0 < rsi_buy < rsi_sell < 100.")
        start, end = self.window_bounds()
        if start >= end:
            raise ValueError("start_date must be before end_date.")
        if self.initial_capital <= 0:
            raise ValueError("initial_capital must be positive.")
        if self.slippage_bps < 0:
            raise ValueError("slippage_bps must be non-negative.")
        if not 0.0 < self.oos_ratio < 1.0:
            raise ValueError("oos_ratio must be in (0, 1).")
