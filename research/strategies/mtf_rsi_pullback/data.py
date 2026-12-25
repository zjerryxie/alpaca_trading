"""SIP market-data fetcher, Parquet cache, and 4-hour bar alignment utilities.

Uses Alpaca's Algo Trader Plus consolidated SIP feed (``DataFeed.SIP``) and
split+dividend adjustments (``Adjustment.ALL``) by default, storing cached
Parquet files inside ``research/strategies/mtf_rsi_pullback/data/``.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable
from zoneinfo import ZoneInfo

import pandas as pd
from alpaca.common.exceptions import APIError
from alpaca.data.enums import Adjustment, DataFeed
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame, TimeFrameUnit

from research.strategies.mtf_rsi_pullback.config import MTFRSIPullbackConfig

NY_TZ = ZoneInfo("America/New_York")


def parse_timeframe(value: str) -> TimeFrame:
    mapping = {
        "1Min": TimeFrame.Minute,
        "5Min": TimeFrame(5, TimeFrameUnit.Minute),
        "15Min": TimeFrame(15, TimeFrameUnit.Minute),
        "1Hour": TimeFrame.Hour,
        "4Hour": TimeFrame(4, TimeFrameUnit.Hour),
        "1Day": TimeFrame.Day,
    }
    if value not in mapping:
        raise ValueError(f"Unsupported timeframe {value!r}")
    return mapping[value]


def parse_feed(value: str) -> DataFeed:
    mapping = {
        "sip": DataFeed.SIP,
        "iex": DataFeed.IEX,
        "delayed_sip": DataFeed.DELAYED_SIP,
    }
    key = value.strip().lower()
    if key not in mapping:
        raise ValueError(f"Unsupported data feed {value!r}")
    return mapping[key]


def parse_adjustment(value: str) -> Adjustment:
    mapping = {
        "all": Adjustment.ALL,
        "split": Adjustment.SPLIT,
        "dividend": Adjustment.DIVIDEND,
        "raw": Adjustment.RAW,
    }
    key = value.strip().lower()
    if key not in mapping:
        raise ValueError(f"Unsupported adjustment {value!r}")
    return mapping[key]


def _ensure_utc_index(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    idx = pd.DatetimeIndex(out.index)
    if idx.tz is None:
        idx = idx.tz_localize(timezone.utc)
    else:
        idx = idx.tz_convert(timezone.utc)
    out.index = idx
    return out.sort_index()


def trim_incomplete_bars(
    df: pd.DataFrame,
    bar_duration: timedelta,
    now: datetime | None = None,
) -> tuple[pd.DataFrame, bool]:
    """Drop the final bar if its window has not closed yet at ``now``.

    Alpaca timestamps represent the bar *start* time. A 4-hour bar stamped
    ``13:00Z`` covers ``[13:00Z, 17:00Z)``, so it is incomplete until ``17:00Z``.
    Returns ``(frame, dropped_last)``.
    """
    if df.empty:
        return df.copy(), False
    clean = _ensure_utc_index(df)
    ref_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    last_start = clean.index[-1].to_pydatetime()
    if ref_now < last_start + bar_duration:
        return clean.iloc[:-1].copy(), True
    return clean, False


def inspect_4h_alignment(
    df: pd.DataFrame,
    now: datetime | None = None,
) -> dict[str, object]:
    """Inspect 4-hour bar timestamp boundaries (UTC & US/Eastern)."""
    if df.empty:
        return {
            "bars": 0,
            "utc_hours": [],
            "et_hours": [],
            "latest_bar_start_utc": None,
            "latest_bar_close_utc": None,
            "latest_bar_closed": False,
        }
    clean = _ensure_utc_index(df)
    ref_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    idx_utc = clean.index
    idx_et = idx_utc.tz_convert(NY_TZ)
    last_start = idx_utc[-1].to_pydatetime()
    last_close = last_start + timedelta(hours=4)
    return {
        "bars": len(clean),
        "utc_hours": sorted({int(ts.hour) for ts in idx_utc}),
        "et_hours": sorted({int(ts.hour) for ts in idx_et}),
        "latest_bar_start_utc": last_start.isoformat(),
        "latest_bar_start_et": last_start.astimezone(NY_TZ).isoformat(),
        "latest_bar_close_utc": last_close.isoformat(),
        "latest_bar_close_et": last_close.astimezone(NY_TZ).isoformat(),
        "latest_bar_closed": ref_now >= last_close,
    }


def _cache_path(data_dir: Path, symbol: str, timeframe: str, feed: str, adjustment: str) -> Path:
    safe_sym = symbol.replace("/", "_")
    return data_dir / f"{safe_sym}_{timeframe}_{feed.lower()}_{adjustment.lower()}.parquet"


class SIPDataClient:
    """Historical SIP bar downloader with isolated Parquet cache."""

    def __init__(
        self,
        cfg: MTFRSIPullbackConfig | None = None,
        data_client: StockHistoricalDataClient | None = None,
    ) -> None:
        self.cfg = cfg or MTFRSIPullbackConfig()
        self.cfg.validate()
        if data_client is not None:
            self.client = data_client
        else:
            from core.config import settings  # lazy import keeps unit tests free of .env lookup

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
        feed: str | None = None,
        adjustment: str | None = None,
        save_parquet: bool = True,
        chunk_size: int = 50,
    ) -> dict[str, pd.DataFrame]:
        clean = sorted({s.strip().upper() for s in symbols if s and s.strip()})
        if not clean:
            raise ValueError("At least one symbol is required.")
        use_feed = (feed or self.cfg.feed).lower()
        use_adj = (adjustment or self.cfg.adjustment).lower()
        tf = parse_timeframe(timeframe)
        feed_enum = parse_feed(use_feed)
        adj_enum = parse_adjustment(use_adj)

        # SIP subscribers have real-time data up to now; IEX/free users may still pass end.
        safe_end = end or datetime.now(timezone.utc)
        if use_feed == "iex" and end is None:
            safe_end = datetime.now(timezone.utc) - timedelta(minutes=16)

        if save_parquet:
            self.cfg.data_dir.mkdir(parents=True, exist_ok=True)

        results: dict[str, pd.DataFrame] = {}
        for idx in range(0, len(clean), chunk_size):
            batch = clean[idx : idx + chunk_size]
            request = StockBarsRequest(
                symbol_or_symbols=batch,
                timeframe=tf,
                start=start,
                end=safe_end,
                feed=feed_enum,
                adjustment=adj_enum,
            )
            try:
                barset = self.client.get_stock_bars(request)
            except APIError as exc:
                raise RuntimeError(f"Alpaca market-data error ({use_feed}, {timeframe}): {exc}") from exc

            raw = barset.df
            if raw.empty:
                continue
            available = set(raw.index.get_level_values(0))
            for symbol in batch:
                if symbol not in available:
                    continue
                frame = _ensure_utc_index(raw.loc[symbol])
                frame.index.name = "timestamp"
                results[symbol] = frame
                if save_parquet:
                    path = _cache_path(self.cfg.data_dir, symbol, timeframe, use_feed, use_adj)
                    frame.to_parquet(path, engine="pyarrow")
        return results

    def load_or_fetch_bars(
        self,
        symbols: Iterable[str],
        timeframe: str,
        lookback_days: int,
        use_cache: bool = True,
        save_parquet: bool = True,
    ) -> dict[str, pd.DataFrame]:
        clean = sorted({s.strip().upper() for s in symbols if s and s.strip()})
        out: dict[str, pd.DataFrame] = {}
        missing: list[str] = []
        if use_cache:
            for sym in clean:
                path = _cache_path(self.cfg.data_dir, sym, timeframe, self.cfg.feed, self.cfg.adjustment)
                if path.exists():
                    out[sym] = _ensure_utc_index(pd.read_parquet(path))
                else:
                    missing.append(sym)
        else:
            missing = clean

        if missing:
            now = datetime.now(timezone.utc)
            start = now - timedelta(days=lookback_days)
            fetched = self.fetch_bars(
                missing,
                start=start,
                end=now,
                timeframe=timeframe,
                save_parquet=save_parquet,
            )
            out.update(fetched)
        return out

    def fetch_mtf_bundle(
        self,
        symbols: Iterable[str] | None = None,
        use_cache: bool = False,
        save_parquet: bool = True,
        now: datetime | None = None,
    ) -> tuple[dict[str, pd.DataFrame], dict[str, pd.DataFrame], dict[str, bool]]:
        """Fetch Daily and 4-Hour bars and optionally trim any incomplete latest 4H bar."""
        syms = list(symbols) if symbols is not None else list(self.cfg.symbols)
        daily = self.load_or_fetch_bars(
            syms,
            timeframe="1Day",
            lookback_days=self.cfg.daily_lookback_days,
            use_cache=use_cache,
            save_parquet=save_parquet,
        )
        four_hr_raw = self.load_or_fetch_bars(
            syms,
            timeframe="4Hour",
            lookback_days=self.cfg.four_hr_lookback_days,
            use_cache=use_cache,
            save_parquet=save_parquet,
        )
        four_hr: dict[str, pd.DataFrame] = {}
        trimmed_flags: dict[str, bool] = {}
        for sym, df in four_hr_raw.items():
            if self.cfg.drop_incomplete_bar:
                cleaned, dropped = trim_incomplete_bars(df, timedelta(hours=4), now=now)
                four_hr[sym] = cleaned
                trimmed_flags[sym] = dropped
            else:
                four_hr[sym] = _ensure_utc_index(df)
                trimmed_flags[sym] = False
        return daily, four_hr, trimmed_flags
