"""Adaptive strategy: regime dispatcher + mean-reversion/trend layers.

Layer 1 (dispatcher):
- TRENDING when abs(SMA_slow slope over lookback) >= threshold.
- MEAN_REVERSION otherwise.
- UNKNOWN while the slow SMA / slope is still warming up (stay in cash).

Layer 2A (mean reversion): target stock weight around a base allocation.
- price < mean - k*std => overweight (buy low)
- price > mean + k*std => underweight (sell high)
- middle => base weight

Layer 2B (trending): SMA trend + RSI timing (long-only).
- enter long when fast SMA > slow SMA and RSI crosses up through buy level
- exit to cash when fast SMA < slow SMA or RSI crosses down through sell level

Outputs a target_weight (0..1) per bar; backtest applies it at next bar open.
"""

from __future__ import annotations

import pandas as pd

from research.strategies.hybrid_sma_rsi.strategy import compute_rsi


def compute_regime(df: pd.DataFrame, fast: int, slow: int, slope_lookback: int, slope_threshold: float) -> pd.Series:
    close = df["close"].astype(float)
    sma_fast = close.rolling(fast).mean()
    sma_slow = close.rolling(slow).mean()
    slope = (sma_slow / sma_slow.shift(slope_lookback) - 1.0).abs()
    # trending when slow SMA has meaningful slope; flat/noisy => mean reversion.
    # Until both SMA points exist the slope is undefined; label it "unknown" so
    # the dispatcher does not silently trade as if it were a range regime.
    labels = []
    for value in slope:
        if pd.isna(value):
            labels.append("unknown")
        elif value >= slope_threshold:
            labels.append("trending")
        else:
            labels.append("mean_reversion")
    return pd.Series(labels, index=df.index)


def generate_target_weights(
    df: pd.DataFrame,
    *,
    regime_fast_window: int = 20,
    regime_slow_window: int = 63,
    regime_slope_lookback: int = 10,
    regime_slope_threshold: float = 0.01,
    mean_window: int = 20,
    band_std_mult: float = 2.0,
    base_stock_pct: float = 0.50,
    tilt_pct: float = 0.30,
    trend_fast_window: int = 10,
    trend_slow_window: int = 63,
    rsi_period: int = 14,
    rsi_buy: float = 40.0,
    rsi_sell: float = 70.0,
) -> pd.DataFrame:
    min_bars = max(regime_slow_window + regime_slope_lookback, mean_window, trend_slow_window, rsi_period) + 2
    if len(df) < min_bars:
        raise ValueError(f"Need at least {min_bars} bars for adaptive strategy.")

    data = df.copy()
    close = data["close"].astype(float)

    # regime
    data["regime"] = compute_regime(data, regime_fast_window, regime_slow_window, regime_slope_lookback, regime_slope_threshold)

    # mean reversion bands
    data["mean"] = close.rolling(mean_window).mean()
    data["std"] = close.rolling(mean_window).std(ddof=0)
    data["upper_band"] = data["mean"] + band_std_mult * data["std"]
    data["lower_band"] = data["mean"] - band_std_mult * data["std"]

    # trend indicators
    data["trend_fast"] = close.rolling(trend_fast_window).mean()
    data["trend_slow"] = close.rolling(trend_slow_window).mean()
    data["rsi"] = compute_rsi(close, rsi_period)
    data["prev_rsi"] = data["rsi"].shift(1)

    trend_up = data["trend_fast"] > data["trend_slow"]
    trend_down = data["trend_fast"] < data["trend_slow"]
    rsi_buy_cross = (data["prev_rsi"] < rsi_buy) & (data["rsi"] >= rsi_buy)
    rsi_sell_cross = (data["prev_rsi"] >= rsi_sell) & (data["rsi"] < rsi_sell)

    target_weights: list[float] = []
    trend_in_position = False
    last_weight = 0.0

    for i in range(len(data)):
        # warmup guard
        if pd.isna(data["mean"].iat[i]) or pd.isna(data["trend_slow"].iat[i]) or pd.isna(data["prev_rsi"].iat[i]):
            target_weights.append(last_weight)
            continue

        regime = data["regime"].iat[i]
        price = float(close.iat[i])

        if regime == "unknown":
            # dispatcher warmup: hold the prior target (initially cash)
            target_weights.append(last_weight)
            continue

        if regime == "mean_reversion":
            # reset trend state when leaving trend regime
            trend_in_position = False
            if price < float(data["lower_band"].iat[i]):
                w = min(1.0, base_stock_pct + tilt_pct)
            elif price > float(data["upper_band"].iat[i]):
                w = max(0.0, base_stock_pct - tilt_pct)
            else:
                w = base_stock_pct
            target_weights.append(float(w))
            last_weight = float(w)
        else:
            # trending: SMA+RSI
            if not trend_in_position:
                if bool(trend_up.iat[i] and rsi_buy_cross.iat[i]):
                    trend_in_position = True
            else:
                if bool(trend_down.iat[i] or rsi_sell_cross.iat[i]):
                    trend_in_position = False
            w = 1.0 if trend_in_position else 0.0
            target_weights.append(w)
            last_weight = w

    data["target_weight"] = target_weights
    return data
