"""Frozen configuration for the Multi-Timeframe Daily Trend + 4H RSI Pullback profile.

No credentials or client identifiers belong here. API keys and account-level
caps continue to come from root ``config.py`` (``.env``).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from core.universes import DEFAULT_UNIVERSE as SHARED_DEFAULT_UNIVERSE
from core.universes import load_universe_symbols

PROFILE_DIR = Path(__file__).resolve().parent

# Legacy research scope (50 liquid US ETFs/large-cap equities) retained as an
# explicit ``--universe legacy`` override. The default is the shared universe.
LEGACY_DEFAULT_UNIVERSE: tuple[str, ...] = (
    # Broad & Sector ETFs
    "SPY", "QQQ", "IWM", "DIA",
    "XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC",
    "SMH", "SOXX", "TLT", "GLD",
    # Mega-cap & Liquid Large-Cap US Equities
    "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA", "AVGO", "BRK.B", "LLY",
    "JPM", "V", "MA", "UNH", "XOM", "CVX", "COST", "HD", "PG", "JNJ",
    "MRK", "ABBV", "CRM", "ORCL", "ADBE", "AMD", "NFLX", "PEP", "KO", "WMT",
    "CAT",
)

STARTER_UNIVERSE: tuple[str, ...] = (
    "SPY", "QQQ", "IWM", "XLK", "XLF", "XLE", "AAPL", "MSFT", "NVDA",
)

DEFAULT_UNIVERSE: tuple[str, ...] = load_universe_symbols(SHARED_DEFAULT_UNIVERSE)


@dataclass(frozen=True)
class MTFRSIPullbackConfig:
    """Parameters for the Daily Trend + 4-Hour RSI Pullback strategy profile."""

    symbols: tuple[str, ...] = DEFAULT_UNIVERSE
    feed: str = "sip"
    adjustment: str = "all"

    # Lookbacks (calendar days)
    daily_lookback_days: int = 365
    four_hr_lookback_days: int = 60

    # Daily trend filter
    daily_sma_window: int = 200
    daily_ema_window: int = 50

    # 4-Hour entry/exit & ATR risk
    rsi_period: int = 14
    rsi_entry_threshold: float = 35.0
    rsi_exit_threshold: float = 68.0
    atr_period: int = 14
    atr_stop_multiplier: float = 2.0
    atr_take_profit_multiplier: float | None = 4.0
    trailing_atr_multiplier: float | None = None
    take_profit_pct: float | None = None

    # Portfolio exposure & bar-alignment guards
    max_concurrent_positions: int = 5
    cash_buffer_weight: float = 0.10
    drop_incomplete_bar: bool = True
    regular_hours_only_brackets: bool = True

    # Evidence / backtest defaults
    benchmark_symbol: str = "SPY"
    oos_split_ratio: float = 0.30
    slippage_bps: float = 5.0

    # Isolated profile storage
    data_dir: Path = PROFILE_DIR / "data"
    journal_path: Path = PROFILE_DIR / "logs" / "orders.jsonl"

    def validate(self) -> None:
        if not self.symbols:
            raise ValueError("symbols must not be empty.")
        if self.feed.lower() not in {"sip", "iex", "delayed_sip"}:
            raise ValueError(f"Unsupported data feed {self.feed!r}; expected 'sip', 'iex', or 'delayed_sip'.")
        if self.adjustment.lower() not in {"all", "split", "dividend", "raw"}:
            raise ValueError(f"Unsupported adjustment {self.adjustment!r}.")
        if self.daily_ema_window <= 0 or self.daily_sma_window <= 0:
            raise ValueError("Daily moving average windows must be positive.")
        if self.daily_ema_window >= self.daily_sma_window:
            raise ValueError("daily_ema_window must be strictly smaller than daily_sma_window.")
        if self.rsi_period <= 1 or self.atr_period <= 1:
            raise ValueError("rsi_period and atr_period must be > 1.")
        if not 0.0 < self.rsi_entry_threshold < self.rsi_exit_threshold < 100.0:
            raise ValueError("Require 0 < rsi_entry_threshold < rsi_exit_threshold < 100.")
        if self.atr_stop_multiplier <= 0:
            raise ValueError("atr_stop_multiplier must be positive.")
        if self.atr_take_profit_multiplier is not None and self.atr_take_profit_multiplier <= 0:
            raise ValueError("atr_take_profit_multiplier must be positive when set.")
        if self.trailing_atr_multiplier is not None and self.trailing_atr_multiplier <= 0:
            raise ValueError("trailing_atr_multiplier must be positive when set.")
        if self.take_profit_pct is not None and self.take_profit_pct <= 0:
            raise ValueError("take_profit_pct must be positive when set.")
        if self.max_concurrent_positions <= 0:
            raise ValueError("max_concurrent_positions must be positive.")
        if not 0.0 <= self.cash_buffer_weight < 1.0:
            raise ValueError("cash_buffer_weight must be in [0, 1).")
        if not 0.0 < self.oos_split_ratio < 1.0:
            raise ValueError("oos_split_ratio must be in (0, 1).")
        if self.slippage_bps < 0:
            raise ValueError("slippage_bps must be non-negative.")
