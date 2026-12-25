import pandas as pd

from core.strategies.ma_crossover import MovingAverageCrossover


def test_sma_crossover_signals_are_directional():
    close = [10, 11, 12, 13, 14, 15, 14, 13, 12, 11, 10]
    df = pd.DataFrame({"open": close, "close": close})
    out = MovingAverageCrossover(fast_window=2, slow_window=4).generate_signals(df)
    assert "target_pos" in out and "signal" in out
    assert set(out["signal"].unique()).issubset({-1, 0, 1})
    assert out["signal"].abs().sum() >= 1
