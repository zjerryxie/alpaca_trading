"""Buy-with-stop-loss backtest: volatility-scaled trailing stop-limit.

Backward-looking simulation of a long position protected by the
``research/ideas/volatility-trailing-stop-limit.md`` stop-limit design:

* ``daily_reset=False`` (default): accumulated-peak trail,
  ``stop_t = max(stop_{t-1}, peak_t * (1 - k * sigma_t))``, with
  ``sigma`` the 42-day close-to-close log-return stdev from completed bars.
  An optional 14-trading-day rotation re-anchors the trail to the prior close.
* ``daily_reset=True``: fresh daily stop,
  ``stop_t = ref_t * (1 - k * ATR_pct_t)``, ``ATR(14) / prior close``.
* Limit price is ``stop * (1 - limit_offset_sigma * sigma_t)``.

Daily OHLC bars cannot confirm intraday sequencing, so fills use a
conservative daily-bar model: trigger when ``low <= stop``; a gap-down open
between stop and limit fills at the open; an intraday trigger fills at the
limit only if ``low <= limit``; otherwise the limit rests until a later bar
trades through it. Triggered-but-unfilled is reported, never hidden.

Nothing in this module submits orders. Historical bars can be fetched from the
Alpaca market data API through ``core.data.AlpacaDataDownloader`` or injected
for offline tests.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np
import pandas as pd

from core.data import DATA_DIR, AlpacaDataDownloader

DEFAULT_SYMBOL = "MU"
DEFAULT_BENCHMARK = "SPY"
DEFAULT_SIGMA_WINDOW = 42
DEFAULT_ATR_WINDOW = 14
DEFAULT_K = 5.0
DEFAULT_RESET_K = 3.0
DEFAULT_LIMIT_OFFSET_SIGMA = 0.5
DEFAULT_ROTATION_DAYS = 14
DEFAULT_FETCH_WARMUP_DAYS = 365


@dataclass(frozen=True)
class BuyWithStopLossConfig:
    """Configuration for one buy-with-stop-loss exploratory backtest."""

    symbol: str = DEFAULT_SYMBOL
    benchmark_symbol: str = DEFAULT_BENCHMARK
    start_date: str = "2026-07-29"
    end_date: str = "2026-11-09"
    entry_at: str = "close"  # "close" (buy at first session close) or "open"
    initial_capital: float = 100_000.0
    k: float = DEFAULT_K
    reset_k: float = DEFAULT_RESET_K
    sigma_window: int = DEFAULT_SIGMA_WINDOW
    atr_window: int = DEFAULT_ATR_WINDOW
    limit_offset_sigma: float = DEFAULT_LIMIT_OFFSET_SIGMA
    rotation_days: int = DEFAULT_ROTATION_DAYS
    slippage_bps: float = 0.0

    def validate(self) -> None:
        if not self.symbol.strip():
            raise ValueError("symbol must not be empty.")
        if self.entry_at not in ("open", "close"):
            raise ValueError("entry_at must be 'open' or 'close'.")
        if self.initial_capital <= 0:
            raise ValueError("initial_capital must be positive.")
        if self.k <= 0 or self.reset_k <= 0:
            raise ValueError("k and reset_k must be positive.")
        if self.sigma_window < 2:
            raise ValueError("sigma_window must be at least 2.")
        if self.atr_window < 1:
            raise ValueError("atr_window must be positive.")
        if self.limit_offset_sigma < 0:
            raise ValueError("limit_offset_sigma must be non-negative.")
        if self.rotation_days < 1:
            raise ValueError("rotation_days must be positive.")
        if self.slippage_bps < 0:
            raise ValueError("slippage_bps must be non-negative.")
        start = pd.Timestamp(self.start_date)
        end = pd.Timestamp(self.end_date)
        if start > end:
            raise ValueError("start_date must be on or before end_date.")


@dataclass
class BuyHoldReport:
    symbol: str
    entry_date: str
    entry_price: float
    exit_date: str
    exit_price: float
    shares: float
    final_equity: float
    total_return_pct: float
    max_drawdown_pct: float
    mdd_peak_date: str
    mdd_trough_date: str


@dataclass
class StopLossReport:
    scenario: str
    symbol: str
    daily_reset: bool
    k: float
    rotation_days: int | None
    entry_date: str
    entry_at: str
    entry_price: float
    entry_fill_price: float
    shares: float
    initial_capital: float
    sessions: int
    final_equity: float
    total_return_pct: float
    sharpe_ratio: float
    max_drawdown_pct: float
    mdd_peak_date: str
    mdd_trough_date: str
    buy_hold_final_equity: float
    buy_hold_return_pct: float
    excess_return_pct: float
    triggered: bool
    trigger_date: str | None
    exit_date: str | None
    exit_price: float | None
    exit_fill_price: float | None
    exit_reason: str | None
    triggered_not_filled: bool
    stop_at_trigger: float | None
    limit_at_trigger: float | None
    sigma_at_trigger: float | None
    peak_price: float
    peak_date: str | None
    giveback_to_stop_pct: float | None
    giveback_to_exit_pct: float | None
    final_stop: float | None
    final_limit: float | None


@dataclass
class StoplossVariant:
    scenario: str
    label: str
    daily_reset: bool
    k: float
    rotation_days: int | None
    report: StopLossReport
    trace: list[dict[str, Any]]


def normalize_daily_bars(df: pd.DataFrame) -> pd.DataFrame:
    """Return ET-date, sorted, de-duplicated daily OHLC bars."""
    required = ("open", "high", "low", "close")
    missing = [col for col in required if col not in df.columns]
    if missing:
        raise ValueError(f"Daily bars missing columns: {missing}")
    if df.empty:
        raise ValueError("Daily bars frame is empty.")
    out = df.copy()
    idx = pd.DatetimeIndex(out.index)
    if idx.tz is not None:
        idx = idx.tz_convert("America/New_York")
    out.index = idx.normalize().tz_localize(None)
    out.index.name = "date"
    out = out[~out.index.duplicated(keep="last")].sort_index()
    for col in required:
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out = out.dropna(subset=list(required))
    out = out[(out[list(required)] > 0).all(axis=1)]
    if out.empty:
        raise ValueError("Daily bars frame has no valid OHLC rows after cleaning.")
    return out[list(required) + [c for c in out.columns if c not in required]]


def compute_indicators(
    bars: pd.DataFrame,
    *,
    sigma_window: int = DEFAULT_SIGMA_WINDOW,
    atr_window: int = DEFAULT_ATR_WINDOW,
) -> pd.DataFrame:
    """Attach lagged completed-bar volatility indicators.

    Every indicator used on session ``t`` is shifted by one bar, so a decision
    pre-open on ``t`` never uses bar ``t``'s close/high/low.
    """
    out = normalize_daily_bars(bars)
    close = out["close"].astype(float)
    high = out["high"].astype(float)
    low = out["low"].astype(float)
    out["log_return"] = np.log(close / close.shift(1))
    out["sigma"] = (
        out["log_return"].rolling(sigma_window, min_periods=sigma_window).std(ddof=1).shift(1)
    )
    prev_close = close.shift(1)
    true_range = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    atr = pd.Series(index=out.index, dtype=float)
    if len(out) > atr_window:
        atr.iloc[atr_window] = true_range.iloc[1 : atr_window + 1].mean()
        for i in range(atr_window + 1, len(out)):
            atr.iloc[i] = (
                atr.iloc[i - 1] * (atr_window - 1) + true_range.iloc[i]
            ) / atr_window
    out["atr"] = atr.shift(1)
    out["atr_pct"] = out["atr"] / close.shift(1)
    return out


def _max_drawdown(
    equity: dict[pd.Timestamp, float], initial_capital: float, first_date: pd.Timestamp
) -> tuple[float, str, str]:
    peak_value = float(initial_capital)
    peak_date = first_date
    max_dd = 0.0
    mdd_peak = first_date
    mdd_trough = first_date
    for day, value in equity.items():
        value = float(value)
        if value > peak_value:
            peak_value = value
            peak_date = day
        drawdown = value / peak_value - 1.0
        if drawdown < max_dd:
            max_dd = drawdown
            mdd_peak = peak_date
            mdd_trough = day
    return max_dd * 100.0, mdd_peak.date().isoformat(), mdd_trough.date().isoformat()


def _sharpe(equity_series: pd.Series) -> float:
    daily = equity_series.pct_change().dropna()
    if len(daily) == 0 or daily.std() == 0:
        return 0.0
    return float((daily.mean() / daily.std()) * np.sqrt(252))


def _buy_and_hold(
    bars: pd.DataFrame,
    days: list[pd.Timestamp],
    entry_price: float,
    initial_capital: float,
    entry_at: str,
    slippage_rate: float,
) -> tuple[BuyHoldReport, float]:
    entry_day = days[0]
    entry_fill = entry_price * (1.0 + slippage_rate)
    shares = initial_capital / entry_fill
    equity = {day: shares * float(bars.at[day, "close"]) for day in days}
    # Apply the same exit cost assumption when the position is liquidated.
    final_equity = shares * float(bars.at[days[-1], "close"]) * (1.0 - slippage_rate)
    mdd, mdd_peak, mdd_trough = _max_drawdown(equity, initial_capital, entry_day)
    report = BuyHoldReport(
        symbol=str(bars.attrs.get("symbol", "")),
        entry_date=entry_day.date().isoformat(),
        entry_price=round(entry_price, 4),
        exit_date=days[-1].date().isoformat(),
        exit_price=round(float(bars.at[days[-1], "close"]), 4),
        shares=round(shares, 6),
        final_equity=round(final_equity, 2),
        total_return_pct=round((final_equity / initial_capital - 1.0) * 100.0, 2),
        max_drawdown_pct=round(mdd, 2),
        mdd_peak_date=mdd_peak,
        mdd_trough_date=mdd_trough,
    )
    return report, final_equity


def simulate_stop_loss(
    bars: pd.DataFrame,
    cfg: BuyWithStopLossConfig,
    *,
    scenario: str = "no_rotation",
    daily_reset: bool = False,
    k: float | None = None,
    rotation_days: int | None = None,
    indicators: pd.DataFrame | None = None,
) -> StoplossVariant:
    """Simulate one stop-loss variant over ``cfg.start_date..cfg.end_date``."""
    cfg.validate()
    data = indicators if indicators is not None else compute_indicators(
        bars, sigma_window=cfg.sigma_window, atr_window=cfg.atr_window
    )
    start = pd.Timestamp(cfg.start_date).normalize()
    end = pd.Timestamp(cfg.end_date).normalize()
    days = list(data.index[(data.index >= start) & (data.index <= end)])
    if not days:
        raise ValueError(
            f"No bars between {cfg.start_date} and {cfg.end_date} for {cfg.symbol}."
        )
    entry_day = days[0]
    entry_price = float(data.at[entry_day, cfg.entry_at])
    effective_k = float(cfg.k if k is None else k)
    slippage_rate = cfg.slippage_bps / 10_000.0
    entry_fill = entry_price * (1.0 + slippage_rate)
    shares = cfg.initial_capital / entry_fill

    peak_start_idx = 0 if cfg.entry_at == "open" else 1
    peak = entry_price
    stop: float | None = None
    limit: float | None = None
    resting_limit: float | None = None
    holding = True
    triggered = False
    trigger_date: pd.Timestamp | None = None
    exit_date: pd.Timestamp | None = None
    exit_raw: float | None = None
    exit_reason: str | None = None
    stop_at_trigger: float | None = None
    limit_at_trigger: float | None = None
    sigma_at_trigger: float | None = None
    peak_at_trigger: float | None = None
    win_start = 0
    equity: dict[pd.Timestamp, float] = {}
    trace: list[dict[str, Any]] = []

    for i, day in enumerate(days):
        row = data.loc[day]
        open_, high, low, close = (
            float(row["open"]),
            float(row["high"]),
            float(row["low"]),
            float(row["close"]),
        )
        if holding and resting_limit is None:
            sigma_col = "atr_pct" if daily_reset else "sigma"
            sigma = float(row[sigma_col]) if pd.notna(row[sigma_col]) else float("nan")
            if np.isnan(sigma):
                raise ValueError(
                    f"Insufficient warmup for {sigma_col} on {day.date()} "
                    f"(symbol {cfg.symbol}); fetch more history before {cfg.start_date}."
                )
            if daily_reset:
                ref = entry_price if i == 0 else float(data.at[days[i - 1], "close"])
                stop = ref * (1.0 - effective_k * sigma)
            else:
                if i == 0:
                    peak = entry_price
                    stop = peak * (1.0 - effective_k * sigma)
                elif rotation_days is not None and i - win_start >= rotation_days:
                    win_start = i
                    peak = float(data.at[days[i - 1], "close"])
                    stop = peak * (1.0 - effective_k * sigma)
                else:
                    if i > max(peak_start_idx, win_start):
                        prior_high = float(
                            data.loc[days[max(peak_start_idx, win_start) : i], "high"].max()
                        )
                        peak = max(peak, prior_high)
                    stop = max(float(stop), peak * (1.0 - effective_k * sigma))
            limit = stop * (1.0 - cfg.limit_offset_sigma * sigma)
            trace.append(
                {
                    "date": day.date().isoformat(),
                    "stop": round(stop, 4),
                    "limit": round(limit, 4),
                    "sigma": round(sigma, 6),
                    "peak": round(peak, 4),
                }
            )
            if i == 0 and cfg.entry_at == "close":
                # Bought at today's close: no pre-close stop trigger today.
                equity[day] = shares * close
                continue

        if holding:
            if resting_limit is None:
                if low <= stop:
                    if not triggered:
                        triggered = True
                        trigger_date = day
                        stop_at_trigger = stop
                        limit_at_trigger = limit
                        sigma_at_trigger = sigma
                        peak_at_trigger = peak
                    if open_ <= stop:
                        if open_ <= limit:
                            if high >= limit:
                                exit_raw = limit
                                exit_date = day
                                exit_reason = "gap open below limit, rebounded to limit"
                            else:
                                resting_limit = limit
                        else:
                            exit_raw = open_
                            exit_date = day
                            exit_reason = "gap through stop, filled at open"
                    else:
                        if low <= limit:
                            exit_raw = limit
                            exit_date = day
                            exit_reason = "intraday trigger, filled at limit"
                        else:
                            resting_limit = limit
            else:
                resting = resting_limit
                if open_ >= resting:
                    exit_raw = open_
                    exit_date = day
                    exit_reason = "resting limit filled at open"
                elif high >= resting:
                    exit_raw = resting
                    exit_date = day
                    exit_reason = "resting limit filled intraday"
            if exit_raw is not None:
                exit_fill = exit_raw * (1.0 - slippage_rate)
                equity[day] = shares * exit_fill
                holding = False
            else:
                equity[day] = shares * close
        else:
            exit_fill = float(exit_raw) * (1.0 - slippage_rate)
            equity[day] = shares * exit_fill

    equity_series = pd.Series(equity)
    final_equity = float(equity_series.iloc[-1])
    if exit_raw is not None:
        final_equity = shares * exit_raw * (1.0 - slippage_rate)
    mdd, mdd_peak, mdd_trough = _max_drawdown(equity, cfg.initial_capital, entry_day)
    bh_report, _ = _buy_and_hold(
        data, days, entry_price, cfg.initial_capital, cfg.entry_at, slippage_rate
    )

    # Peak high-water mark used for stop (or observed high for daily-reset mode).
    if daily_reset:
        held_days = days[peak_start_idx:]
        if triggered and trigger_date is not None:
            held_days = [d for d in held_days if d <= trigger_date]
        if held_days:
            high_series = data.loc[held_days, "high"].astype(float)
            if not high_series.empty:
                peak_price = float(high_series.max()) if not np.isnan(high_series.max()) else entry_price
                peak_date = high_series.idxmax().date().isoformat()
            else:
                peak_price, peak_date = entry_price, entry_day.date().isoformat()
        else:
            peak_price, peak_date = entry_price, entry_day.date().isoformat()
    else:
        peak_price = float(peak_at_trigger if peak_at_trigger is not None else peak)
        held_days = days[peak_start_idx:]
        if triggered and trigger_date is not None:
            held_days = [d for d in held_days if d <= trigger_date]
        if held_days:
            high_series = data.loc[held_days, "high"].astype(float)
            peak_date = high_series.idxmax().date().isoformat() if not high_series.empty else None
        else:
            peak_date = entry_day.date().isoformat()

    if exit_raw is not None:
        giveback_to_exit = (exit_raw / peak_price - 1.0) * 100.0 if peak_price else None
    else:
        giveback_to_exit = None
    giveback_to_stop = (
        (stop_at_trigger / peak_price - 1.0) * 100.0
        if stop_at_trigger is not None and peak_price
        else None
    )

    report = StopLossReport(
        scenario=scenario,
        symbol=cfg.symbol,
        daily_reset=daily_reset,
        k=effective_k,
        rotation_days=rotation_days,
        entry_date=entry_day.date().isoformat(),
        entry_at=cfg.entry_at,
        entry_price=round(entry_price, 4),
        entry_fill_price=round(entry_fill, 4),
        shares=round(shares, 6),
        initial_capital=round(cfg.initial_capital, 2),
        sessions=len(days),
        final_equity=round(final_equity, 2),
        total_return_pct=round((final_equity / cfg.initial_capital - 1.0) * 100.0, 2),
        sharpe_ratio=round(_sharpe(equity_series), 2),
        max_drawdown_pct=round(mdd, 2),
        mdd_peak_date=mdd_peak,
        mdd_trough_date=mdd_trough,
        buy_hold_final_equity=bh_report.final_equity,
        buy_hold_return_pct=bh_report.total_return_pct,
        excess_return_pct=round(
            (final_equity / cfg.initial_capital - 1.0) * 100.0 - bh_report.total_return_pct,
            2,
        ),
        triggered=triggered,
        trigger_date=trigger_date.date().isoformat() if trigger_date is not None else None,
        exit_date=exit_date.date().isoformat() if exit_date is not None else None,
        exit_price=round(exit_raw, 4) if exit_raw is not None else None,
        exit_fill_price=(
            round(exit_raw * (1.0 - slippage_rate), 4) if exit_raw is not None else None
        ),
        exit_reason=exit_reason if exit_raw is not None else (
            "triggered but limit not filled" if triggered else None
        ),
        triggered_not_filled=bool(triggered and exit_raw is None),
        stop_at_trigger=round(stop_at_trigger, 4) if stop_at_trigger is not None else None,
        limit_at_trigger=round(limit_at_trigger, 4) if limit_at_trigger is not None else None,
        sigma_at_trigger=round(sigma_at_trigger, 6) if sigma_at_trigger is not None else None,
        peak_price=round(peak_price, 4),
        peak_date=peak_date,
        giveback_to_stop_pct=round(giveback_to_stop, 2) if giveback_to_stop is not None else None,
        giveback_to_exit_pct=round(giveback_to_exit, 2) if giveback_to_exit is not None else None,
        final_stop=round(float(stop), 4) if stop is not None else None,
        final_limit=round(float(limit), 4) if limit is not None else None,
    )
    return StoplossVariant(
        scenario=scenario,
        label=scenario.replace("_", " "),
        daily_reset=daily_reset,
        k=effective_k,
        rotation_days=rotation_days,
        report=report,
        trace=trace,
    )


def fetch_alpaca_bars(
    symbols: list[str],
    start_date: str,
    end_date: str,
    *,
    timeframe: str = "1Day",
    warmup_days: int = DEFAULT_FETCH_WARMUP_DAYS,
    save_parquet: bool = True,
) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    """Pull bars from the Alpaca market data API (IEX feed) via core.data."""
    clean = sorted({s.strip().upper() for s in symbols if s and s.strip()})
    if not clean:
        raise ValueError("At least one symbol is required.")
    start = pd.Timestamp(start_date).tz_localize("UTC") - timedelta(days=warmup_days)
    end = pd.Timestamp(end_date).tz_localize("UTC") + timedelta(days=1)
    retrieved_at = datetime.now(timezone.utc)
    downloader = AlpacaDataDownloader()
    frames = downloader.fetch_bars(
        clean,
        start=start.to_pydatetime(),
        end=end.to_pydatetime(),
        timeframe=timeframe,
        save_parquet=save_parquet,
    )
    metadata = {
        "provider": "Alpaca",
        "feed": "IEX",
        "adjustment": "SPLIT",
        "timeframe": timeframe,
        "symbols": clean,
        "requested_start_utc": start.isoformat(),
        "requested_end_utc": end.isoformat(),
        "retrieved_at_utc": retrieved_at.isoformat(),
        "rows": {sym: int(len(frame)) for sym, frame in frames.items()},
        "storage": (
            "local Parquet cache data/{SYMBOL}_1Day.parquet"
            if save_parquet
            else "in-memory only"
        ),
        "client": "core.data.AlpacaDataDownloader",
    }
    return frames, metadata


def load_cached_bars(
    symbols: list[str], *, timeframe: str = "1Day"
) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    """Read local Parquet cache frames without calling the API."""
    clean = sorted({s.strip().upper() for s in symbols if s and s.strip()})
    frames: dict[str, pd.DataFrame] = {}
    missing: list[str] = []
    for sym in clean:
        path = DATA_DIR / f"{sym}_{timeframe}.parquet"
        if not path.exists():
            missing.append(str(path))
            continue
        frames[sym] = pd.read_parquet(path)
    if missing:
        raise RuntimeError(f"Missing cached bars: {', '.join(missing)}")
    metadata = {
        "provider": "local Parquet cache",
        "feed": "IEX (as cached)",
        "adjustment": "SPLIT (as cached)",
        "timeframe": timeframe,
        "symbols": clean,
        "rows": {sym: int(len(frame)) for sym, frame in frames.items()},
        "storage": "data/{SYMBOL}_1Day.parquet",
        "cache_hit": True,
    }
    return frames, metadata


def run_buy_with_stop_loss(
    cfg: BuyWithStopLossConfig,
    *,
    data: dict[str, pd.DataFrame] | None = None,
    use_cache: bool = False,
    fetch_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run the default, 14-day rotation and daily-reset variants plus B&H."""
    cfg.validate()
    symbol = cfg.symbol.strip().upper()
    benchmark = cfg.benchmark_symbol.strip().upper()
    if data is None:
        metadata: dict[str, Any] = {}
        frames = None
        if use_cache:
            try:
                frames, metadata = load_cached_bars([symbol, benchmark])
            except RuntimeError:
                frames = None
        if frames is None:
            frames, metadata = fetch_alpaca_bars([symbol, benchmark], cfg.start_date, cfg.end_date)
    else:
        frames = {str(k).strip().upper(): v for k, v in data.items()}
        metadata = fetch_metadata or {"provider": "injected test data", "symbols": sorted(frames)}
    if symbol not in frames:
        raise ValueError(f"Missing bars for symbol {symbol}.")
    indicators = compute_indicators(
        frames[symbol], sigma_window=cfg.sigma_window, atr_window=cfg.atr_window
    )

    variants = [
        simulate_stop_loss(
            frames[symbol],
            cfg,
            scenario="no_rotation",
            daily_reset=False,
            k=cfg.k,
            rotation_days=None,
            indicators=indicators,
        ),
        simulate_stop_loss(
            frames[symbol],
            cfg,
            scenario="rotation_14d",
            daily_reset=False,
            k=cfg.k,
            rotation_days=cfg.rotation_days,
            indicators=indicators,
        ),
        simulate_stop_loss(
            frames[symbol],
            cfg,
            scenario="daily_reset",
            daily_reset=True,
            k=cfg.reset_k,
            rotation_days=None,
            indicators=indicators,
        ),
    ]

    start = pd.Timestamp(cfg.start_date).normalize()
    end = pd.Timestamp(cfg.end_date).normalize()
    days = list(indicators.index[(indicators.index >= start) & (indicators.index <= end)])
    if not days:
        raise ValueError(f"No bars between {cfg.start_date} and {cfg.end_date} for {symbol}.")
    entry_price = float(indicators.at[days[0], cfg.entry_at])
    slippage_rate = cfg.slippage_bps / 10_000.0
    bh_report, _ = _buy_and_hold(
        indicators, days, entry_price, cfg.initial_capital, cfg.entry_at, slippage_rate
    )
    bh_report.symbol = symbol

    benchmark_summary: dict[str, Any] | None = None
    if benchmark in frames and benchmark != symbol:
        try:
            bench_ind = compute_indicators(
                frames[benchmark], sigma_window=cfg.sigma_window, atr_window=cfg.atr_window
            )
            bench_days = list(bench_ind.index[(bench_ind.index >= start) & (bench_ind.index <= end)])
            if bench_days:
                bench_entry = float(bench_ind.at[bench_days[0], cfg.entry_at])
                bench_report, _ = _buy_and_hold(
                    bench_ind,
                    bench_days,
                    bench_entry,
                    cfg.initial_capital,
                    cfg.entry_at,
                    slippage_rate,
                )
                benchmark_summary = asdict(bench_report)
                benchmark_summary["symbol"] = benchmark
        except ValueError:
            benchmark_summary = None

    return {
        "mode": "buy-with-stop-loss",
        "pipeline_id": "buy_with_stop_loss",
        "evidence_status": "exploratory_not_gate2",
        "config": {**asdict(cfg), "symbol": symbol, "benchmark_symbol": benchmark},
        "data_source": metadata,
        "buy_and_hold": {**asdict(bh_report), "symbol": symbol},
        "benchmark": benchmark_summary,
        "variants": {
            variant.scenario: {
                "scenario": variant.scenario,
                "label": variant.label,
                "daily_reset": variant.daily_reset,
                "k": variant.k,
                "rotation_days": variant.rotation_days,
                "report": asdict(variant.report),
            }
            for variant in variants
        },
        "traces": {variant.scenario: variant.trace for variant in variants},
    }


def _pct(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value:+.2f}%"


def format_buy_with_stop_loss_report(result: dict[str, Any], cfg: BuyWithStopLossConfig) -> str:
    """Render a concise Markdown body for the CLI/report artifact."""
    source = result.get("data_source", {})
    lines = [
        f"=== Buy-with-stop-loss Backtest — {cfg.symbol} "
        f"({cfg.start_date} → {cfg.end_date}, entry at {cfg.entry_at}) ===",
        f"  Data source: {source.get('provider', 'unknown')} "
        f"| feed: {source.get('feed', 'unknown')} "
        f"| adjustment: {source.get('adjustment', 'unknown')} "
        f"| timeframe: {source.get('timeframe', '1Day')}",
    ]
    if source.get("requested_start_utc"):
        lines.append(
            f"  API request: {source.get('requested_start_utc')} → "
            f"{source.get('requested_end_utc')} | retrieved: "
            f"{source.get('retrieved_at_utc')} | rows: {source.get('rows')}"
        )
    lines.append(
        f"  Capital: ${cfg.initial_capital:,.2f} | slippage: {cfg.slippage_bps:g} bps | "
        f"sigma window: {cfg.sigma_window}d | ATR window: {cfg.atr_window}d | "
        f"limit offset: {cfg.limit_offset_sigma:g}σ"
    )
    lines.append("")
    lines.append("Scenarios:")
    bh = result["buy_and_hold"]
    lines.append(
        f"  Buy & hold ({cfg.symbol}, exit {bh['exit_date']} close ${bh['exit_price']:,.2f}): "
        f"final ${bh['final_equity']:,.2f} ({_pct(bh['total_return_pct'])}), "
        f"maxDD {bh['max_drawdown_pct']:.2f}% "
        f"({bh['mdd_peak_date']} → {bh['mdd_trough_date']})"
    )
    labels = {
        "no_rotation": f"No rotation (daily_reset=False, {cfg.k:g}σ, accumulated peak)",
        "rotation_14d": f"{cfg.rotation_days}-day rotation (daily_reset=False, {cfg.k:g}σ)",
        "daily_reset": f"Daily reset (daily_reset=True, {cfg.reset_k:g}×ATR{cfg.atr_window})",
    }
    for key in ("no_rotation", "rotation_14d", "daily_reset"):
        report = result["variants"][key]["report"]
        label = labels[key]
        if report["triggered"] and report["exit_date"]:
            state = (
                f"triggered {report['trigger_date']} | exit {report['exit_date']} "
                f"@ ${report['exit_fill_price']:,.2f} ({report['exit_reason']})"
            )
        elif report["triggered"]:
            state = (
                f"triggered {report['trigger_date']} | LIMIT NOT FILLED "
                f"({report['exit_reason']})"
            )
        else:
            state = "not triggered (marked at end close)"
        lines.append(
            f"  {label}: final ${report['final_equity']:,.2f} "
            f"({_pct(report['total_return_pct'])}), maxDD "
            f"{report['max_drawdown_pct']:.2f}% "
            f"({report['mdd_peak_date']} → {report['mdd_trough_date']}) | {state}"
        )
        if report["peak_price"]:
            if report["triggered"]:
                detail = (
                    f"stop at trigger ${report['stop_at_trigger']}; "
                    f"limit ${report['limit_at_trigger']}; "
                    f"give-back to stop {_pct(report['giveback_to_stop_pct'])}, "
                    f"to exit {_pct(report['giveback_to_exit_pct'])}"
                )
            else:
                final_stop = (
                    f"${report['final_stop']:,.2f}"
                    if report["final_stop"] is not None
                    else "—"
                )
                final_limit = (
                    f"${report['final_limit']:,.2f}"
                    if report["final_limit"] is not None
                    else "—"
                )
                detail = f"final stop {final_stop}; final limit {final_limit}"
            lines.append(
                f"      peak ${report['peak_price']:,.2f} ({report['peak_date']}); {detail}"
            )
    benchmark = result.get("benchmark")
    if benchmark:
        lines.append(
            f"  {benchmark['symbol']} buy & hold: ${benchmark['final_equity']:,.2f} "
            f"({_pct(benchmark['total_return_pct'])}), maxDD "
            f"{benchmark['max_drawdown_pct']:.2f}%"
        )
    lines.append("")
    lines.append(
        "Note: exploratory daily-bar simulation (not Gate-2 evidence). "
        "A stop-limit can trigger without filling; see triggered-not-filled status."
    )
    return "\n".join(lines)
