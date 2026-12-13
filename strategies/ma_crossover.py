import pandas as pd
from strategies.base_strategy import BaseStrategy


class MovingAverageCrossover(BaseStrategy):
    """Trend-following Simple Moving Average (SMA) crossover strategy."""

    def __init__(self, fast_window: int = 20, slow_window: int = 50) -> None:
        if fast_window >= slow_window:
            raise ValueError("fast_window must be strictly smaller than slow_window.")
        super().__init__(name=f"SMA_{fast_window}_{slow_window}")
        self.fast_window = fast_window
        self.slow_window = slow_window

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        if len(df) < self.slow_window + 1:
            raise ValueError(
                f"Need at least {self.slow_window + 1} bars to compute SMA({self.slow_window})."
            )

        data = df.copy()
        data["sma_fast"] = data["close"].rolling(window=self.fast_window).mean()
        data["sma_slow"] = data["close"].rolling(window=self.slow_window).mean()

        # Position state: 1 when fast SMA > slow SMA, else 0
        data["target_pos"] = (data["sma_fast"] > data["sma_slow"]).astype(int)

        # Signal triggers only on the bar where target_pos changes (1 = buy, -1 = sell)
        data["signal"] = data["target_pos"].diff().fillna(0).astype(int)
        return data