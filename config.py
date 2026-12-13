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

load_dotenv()

LIVE_PHRASE = "I_UNDERSTAND_LIVE_TRADING"


@dataclass(frozen=True)
class TradingConfig:
    api_key: str = os.getenv("ALPACA_API_KEY", "")
    secret_key: str = os.getenv("ALPACA_SECRET_KEY", "")
    paper: bool = os.getenv("ALPACA_PAPER", "true").lower() == "true"
    allow_live: str = os.getenv("ALPACA_ALLOW_LIVE", "")
    max_order_dollar_value: float = float(os.getenv("MAX_ORDER_DOLLAR_VALUE", "5000.0"))
    max_position_dollar_value: float = float(os.getenv("MAX_POSITION_DOLLAR_VALUE", "15000.0"))

    def validate(self) -> None:
        if not self.api_key or not self.secret_key:
            raise ValueError("Missing ALPACA_API_KEY or ALPACA_SECRET_KEY in .env")
        if self.max_order_dollar_value <= 0 or self.max_position_dollar_value <= 0:
            raise ValueError("Dollar caps must be positive.")
        if not self.paper and self.allow_live != LIVE_PHRASE:
            raise RuntimeError(
                "Live trading is locked: set ALPACA_PAPER=false and "
                f"ALPACA_ALLOW_LIVE={LIVE_PHRASE} deliberately."
            )


settings = TradingConfig()
