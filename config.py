"""Alpaca configuration and safety gates.

Paper trading is the default. Live trading is allowed only when both
``ALPACA_PAPER=false`` and the explicit ``ALPACA_ALLOW_LIVE`` phrase are set.
No credentials belong in this file.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

try:
    from dotenv import load_dotenv
except ImportError:  # tests and a bare install can run without it
    def load_dotenv(*_args, **_kwargs):
        return False

try:
    load_dotenv()
except PermissionError:
    pass

LIVE_PHRASE = "I_UNDERSTAND_LIVE_TRADING"


@dataclass(frozen=True)
class TradingConfig:
    api_key: str = os.getenv("ALPACA_API_KEY", "")
    secret_key: str = os.getenv("ALPACA_SECRET_KEY", "")
    paper: bool = os.getenv("ALPACA_PAPER", "true").lower() == "true"
    allow_live: str = os.getenv("ALPACA_ALLOW_LIVE", "")
    max_order_dollar_value: float = float(os.getenv("MAX_ORDER_DOLLAR_VALUE", "5000.0"))
    max_position_dollar_value: float = float(os.getenv("MAX_POSITION_DOLLAR_VALUE", "15000.0"))

    # Execution safety
    limit_offset_bps: float = float(os.getenv("LIMIT_OFFSET_BPS", "5.0"))
    client_order_id_prefix: str = os.getenv("CLIENT_ORDER_ID_PREFIX", "alpaca")
    journal_path: str = os.getenv("ORDER_JOURNAL_PATH", "logs/orders.jsonl")

    # Portfolio / evidence defaults
    benchmark_symbol: str = os.getenv("BENCHMARK_SYMBOL", "SPY")
    cash_buffer_weight: float = float(os.getenv("CASH_BUFFER_WEIGHT", "0.05"))
    oos_split_ratio: float = float(os.getenv("OOS_SPLIT_RATIO", "0.3"))

    def is_live_allowed(self) -> bool:
        """Return True only when live trading was explicitly unlocked."""
        return (not self.paper) and self.allow_live == LIVE_PHRASE

    def validate(self) -> None:
        if not self.api_key or not self.secret_key:
            raise ValueError("Missing ALPACA_API_KEY or ALPACA_SECRET_KEY in .env")
        if self.max_order_dollar_value <= 0 or self.max_position_dollar_value <= 0:
            raise ValueError("Dollar caps must be positive.")
        if self.limit_offset_bps < 0:
            raise ValueError("limit_offset_bps must be non-negative.")
        if not 0.0 <= self.cash_buffer_weight < 1.0:
            raise ValueError("cash_buffer_weight must be in [0, 1).")
        if not 0.0 < self.oos_split_ratio < 1.0:
            raise ValueError("oos_split_ratio must be in (0, 1).")
        if not self.journal_path.strip():
            raise ValueError("journal_path must not be empty.")
        if not self.paper and self.allow_live != LIVE_PHRASE:
            raise RuntimeError(
                "Live trading is locked: set ALPACA_PAPER=false and "
                f"ALPACA_ALLOW_LIVE={LIVE_PHRASE} deliberately."
            )


settings = TradingConfig()
