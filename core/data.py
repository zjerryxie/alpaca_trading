"""Alpaca historical bars with a local Parquet cache.

The free IEX feed is used by default. The end timestamp is held back by 16
minutes so a subscription does not request a not-yet-published bar.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

import pandas as pd
from alpaca.common.exceptions import APIError
from alpaca.data.enums import Adjustment, DataFeed
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame, TimeFrameUnit

from core.config import settings

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"


def normalize_index(df: pd.DataFrame) -> pd.DataFrame:
    """Return a UTC, sorted copy of a bar frame."""
    out = df.copy()
    idx = pd.DatetimeIndex(out.index)
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    else:
        idx = idx.tz_convert("UTC")
    out.index = idx
    return out.sort_index()


def slice_window(df: pd.DataFrame, start: datetime, end: datetime) -> pd.DataFrame:
    """Keep only bars inside the inclusive UTC window."""
    out = normalize_index(df)
    mask = (out.index >= pd.Timestamp(start)) & (out.index <= pd.Timestamp(end))
    return out.loc[mask].copy()


def parse_timeframe(value: str) -> TimeFrame:
    mapping = {
        "1Min": TimeFrame.Minute,
        "5Min": TimeFrame(5, TimeFrameUnit.Minute),
        "15Min": TimeFrame(15, TimeFrameUnit.Minute),
        "1Hour": TimeFrame.Hour,
        "1Day": TimeFrame.Day,
    }
    if value not in mapping:
        raise ValueError(f"Unsupported timeframe {value!r}")
    return mapping[value]


class AlpacaDataDownloader:
    def __init__(self) -> None:
        settings.validate()
        self.client = StockHistoricalDataClient(
            api_key=settings.api_key,
            secret_key=settings.secret_key,
        )

    def fetch_bars(
        self,
        symbols: Iterable[str],
        start: datetime,
        end: datetime | None = None,
        timeframe: str = "1Day",
        save_parquet: bool = True,
    ) -> dict[str, pd.DataFrame]:
        clean = sorted({s.strip().upper() for s in symbols if s and s.strip()})
        if not clean:
            raise ValueError("At least one symbol is required.")
        safe_end = end or (datetime.now(timezone.utc) - timedelta(minutes=16))
        request = StockBarsRequest(
            symbol_or_symbols=clean,
            timeframe=parse_timeframe(timeframe),
            start=start,
            end=safe_end,
            feed=DataFeed.IEX,
            adjustment=Adjustment.SPLIT,
        )
        try:
            barset = self.client.get_stock_bars(request)
        except APIError as exc:
            raise RuntimeError(f"Alpaca market-data error: {exc}") from exc
        raw = barset.df
        if raw.empty:
            return {}
        results: dict[str, pd.DataFrame] = {}
        for symbol in clean:
            if symbol not in raw.index.get_level_values(0):
                continue
            frame = raw.loc[symbol].copy().sort_index()
            frame.index.name = "timestamp"
            results[symbol] = frame
            if save_parquet:
                DATA_DIR.mkdir(parents=True, exist_ok=True)
                frame.to_parquet(DATA_DIR / f"{symbol}_{timeframe}.parquet", engine="pyarrow")
        return results
