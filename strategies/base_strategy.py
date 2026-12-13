from abc import ABC, abstractmethod
import pandas as pd


class BaseStrategy(ABC):
    """Abstract base class for all trading strategies."""

    def __init__(self, name: str) -> None:
        self.name = name

    @abstractmethod
    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Compute indicators and add a 'signal' column to a copy of df:
          1  = Buy / Enter Long
         -1  = Sell / Exit Long
          0  = Hold / No Action
        """
        raise NotImplementedError


# --------------------------------------------------------------------------- #
# Portfolio contract (shared with myInvestment)
# --------------------------------------------------------------------------- #
# ``TargetWeights`` is the portable unit of intent between a strategy and any
# broker adapter. It is deliberately broker-agnostic so a validated idea can be
# ported to myInvestment/IBKR without rewriting the strategy.
TargetWeights = dict[str, float]


class PortfolioStrategy(ABC):
    """Broker-agnostic portfolio contract shared with myInvestment.

    Implementations return target portfolio weights per symbol. Weights should
    be non-negative and sum to at most 1.0; any remainder is held as cash (or a
    cash-equivalent such as BIL) by the portfolio layer.
    """

    def __init__(self, name: str) -> None:
        self.name = name

    @abstractmethod
    def target_weights(self, data: dict[str, pd.DataFrame]) -> TargetWeights:
        """Return ``{symbol: weight}`` given per-symbol OHLCV frames."""
        raise NotImplementedError


def validate_weights(weights: TargetWeights, *, tol: float = 1e-6) -> None:
    """Raise if weights are negative or gross-exposure exceeds 1.0 (long-only)."""
    for symbol, weight in weights.items():
        if weight < 0:
            raise ValueError(f"Negative target weight for {symbol}: {weight}")
    total = sum(weights.values())
    if total > 1.0 + tol:
        raise ValueError(f"Target weights sum to {total:.6f} > 1.0 (long-only).")
