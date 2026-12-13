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