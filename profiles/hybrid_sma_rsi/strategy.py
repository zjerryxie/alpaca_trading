"""Hybrid strategy: SMA trend filter + RSI timing.

Rules (long-only, cash when flat):
- Buy when fast SMA > slow SMA (uptrend) AND RSI crosses up through rsi_buy
  (pullback recovery).
- Sell when fast SMA < slow SMA (trend break) OR RSI crosses down through
  rsi_sell from overbought territory.

Signals are generated at bar close; execution is handled by the backtest engine
at next bar open.
"""

from __future__ import annotations

import pandas as pd

from strategies.base_strategy import BaseStrategy


def compute_rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0.0, pd.NA)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    return rsi.fillna(100.0)


class HybridSMARSI(BaseStrategy):
    def __init__(
        self,
        fast_window: int = 10,
        slow_window: int = 63,
        rsi_period: int = 14,
        rsi_buy: float = 40.0,
        rsi_sell: float = 70.0,
    ) -> None:
        if fast_window >= slow_window:
            raise ValueError("fast_window must be strictly smaller than slow_window.")
        if rsi_period <= 1:
            raise ValueError("rsi_period must be > 1.")
        if not (0.0 < rsi_buy < rsi_sell < 100.0):
            raise ValueError("Require 0 < rsi_buy < rsi_sell < 100.")
        super().__init__(name=f"HYBRID_SMA_{fast_window}_{slow_window}_RSI_{rsi_period}")
        self.fast_window = fast_window
        self.slow_window = slow_window
        self.rsi_period = rsi_period
        self.rsi_buy = rsi_buy
        self.rsi_sell = rsi_sell

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        min_bars = max(self.slow_window, self.rsi_period) + 2
        if len(df) < min_bars:
            raise ValueError(f"Need at least {min_bars} bars for hybrid SMA+RSI.")

        data = df.copy()
        data["sma_fast"] = data["close"].rolling(window=self.fast_window).mean()
        data["sma_slow"] = data["close"].rolling(window=self.slow_window).mean()
        data["rsi"] = compute_rsi(data["close"].astype(float), self.rsi_period)
        data["prev_rsi"] = data["rsi"].shift(1)

        trend_up = data["sma_fast"] > data["sma_slow"]
        trend_down = data["sma_fast"] < data["sma_slow"]
        rsi_buy_cross = (data["prev_rsi"] < self.rsi_buy) & (data["rsi"] >= self.rsi_buy)
        rsi_sell_cross = (data["prev_rsi"] >= self.rsi_sell) & (data["rsi"] < self.rsi_sell)

        signal = pd.Series(0, index=data.index, dtype=int)
        in_position = False
        for i in range(len(data)):
            if pd.isna(data["sma_slow"].iat[i]) or pd.isna(data["prev_rsi"].iat[i]):
                continue
            if not in_position:
                if bool(trend_up.iat[i] and rsi_buy_cross.iat[i]):
                    signal.iat[i] = 1
                    in_position = True
            else:
                if bool(trend_down.iat[i] or rsi_sell_cross.iat[i]):
                    signal.iat[i] = -1
                    in_position = False

        data["signal"] = signal
        # target position for carry/evidence: 1 when in position after bar close
        pos = 0
        target = []
        for s in signal.astype(int):
            if s == 1:
                pos = 1
            elif s == -1:
                pos = 0
            target.append(pos)
        data["target_pos"] = target
        return data
