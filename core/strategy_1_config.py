"""Configuration for strategy_1: TECL single-ETF SMA crossover.

Windows are expressed in daily trading bars, not calendar days:
- 2 weeks  ~= 10 daily bars (5 trading days/week)
- 3 months ~= 63 daily bars (21 trading days/month)

Backtest window defaults to 2018-01-01 through 2026-12-18 inclusive so that
walk-forward OOS has multiple market regimes to evaluate.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

TRADING_DAYS_PER_WEEK = 5
TRADING_DAYS_PER_MONTH = 21
FAST_WINDOW_2_WEEKS = 2 * TRADING_DAYS_PER_WEEK
SLOW_WINDOW_3_MONTHS = 3 * TRADING_DAYS_PER_MONTH


def parse_utc_date(value: str) -> datetime:
    """Parse a YYYY-MM-DD date as UTC midnight."""
    return datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=timezone.utc)


@dataclass(frozen=True)
class Strategy1Config:
    """Frozen defaults for the strategy_1 research workflow.

    Research may propose parameters, but validation/execution must use the
    frozen ``fast_window``/``slow_window`` recorded here.
    """

    symbol: str = "TECL"
    benchmark_symbol: str = "SPY"
    fast_window: int = FAST_WINDOW_2_WEEKS
    slow_window: int = SLOW_WINDOW_3_MONTHS
    start_date: str = "2018-01-01"
    end_date: str = "2026-12-18"
    initial_capital: float = 10_000.0
    slippage_bps: float = 5.0
    oos_ratio: float = 0.30
    walk_forward_folds: int = 5
    max_order_dollar_value: float = 1_000.0
    data_dir: Path = REPO_ROOT / "data" / "strategy_1"
    journal_path: Path = REPO_ROOT / "logs" / "strategy_1" / "orders.jsonl"

    def window_bounds(self) -> tuple[datetime, datetime]:
        """Return UTC start/end datetimes; end is inclusive through end-of-day."""
        start = parse_utc_date(self.start_date)
        end = parse_utc_date(self.end_date) + timedelta(days=1) - timedelta(seconds=1)
        return start, end

    def validate(self) -> None:
        clean_symbol = self.symbol.strip().upper()
        clean_benchmark = self.benchmark_symbol.strip().upper()
        if not clean_symbol or not clean_benchmark:
            raise ValueError("symbol and benchmark_symbol must not be empty.")
        if self.fast_window <= 0 or self.slow_window <= 0:
            raise ValueError("SMA windows must be positive.")
        if self.fast_window >= self.slow_window:
            raise ValueError(
                f"fast_window ({self.fast_window}) must be strictly smaller than "
                f"slow_window ({self.slow_window})."
            )
        start, end = self.window_bounds()
        if start >= end:
            raise ValueError("start_date must be before end_date.")
        if self.initial_capital <= 0:
            raise ValueError("initial_capital must be positive.")
        if self.slippage_bps < 0:
            raise ValueError("slippage_bps must be non-negative.")
        if not 0.0 < self.oos_ratio < 1.0:
            raise ValueError("oos_ratio must be in (0, 1).")
        if self.walk_forward_folds < 1:
            raise ValueError("walk_forward_folds must be at least 1.")
        if self.max_order_dollar_value <= 0:
            raise ValueError("max_order_dollar_value must be positive.")


DEFAULT_CONFIG = Strategy1Config()
