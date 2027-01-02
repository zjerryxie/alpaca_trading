"""Read-only Session VWAP + VWMA/EXPMA/KDJ breakdown monitor.

This is a research-only monitor for TECL/TQQQ. It prints a tiered decision
(``HOLD``, ``TIER_1_WATCH_TIGHTEN_STOP``, ``TIER_1_OVERBOUGHT_TRIM_ALERT``,
``OVERSOLD_HOLD_WATCH_BOUNCE`` or ``TIER_2_CONFIRMED_EXIT_ALERT``) and never
places, modifies or cancels orders. By default it fetches completed bars through
the approved ``core.data`` Alpaca IEX downloader and holds back the newest 16
minutes; a local Parquet file can be supplied with ``--parquet`` for offline
tests.

Usage:
    python -m research.vwma_monitor --symbol TECL --symbol TQQQ
    python -m research.vwma_monitor --symbol TECL --parquet data/TECL_15Min.parquet
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from research.strategies.vwma_volume_breakdown import (
    VWMABreakdownParams,
    VWMAVolumeBreakdownStrategy,
)


def load_bars(
    symbol: str,
    *,
    timeframe: str = "15Min",
    history_days: int = 60,
    parquet_path: Path | None = None,
) -> pd.DataFrame:
    """Load recent read-only bars from a local Parquet file or Alpaca IEX."""

    if parquet_path is not None:
        frame = pd.read_parquet(parquet_path)
        if not isinstance(frame.index, pd.DatetimeIndex):
            frame.index = pd.to_datetime(frame.index)
        return frame
    if history_days < 1:
        raise ValueError("history_days must be positive.")
    from core.data import AlpacaDataDownloader

    downloader = AlpacaDataDownloader()
    end = datetime.now(timezone.utc) - timedelta(minutes=16)
    start = end - timedelta(days=history_days)
    frames = downloader.fetch_bars(
        [symbol],
        start=start,
        end=end,
        timeframe=timeframe,
        save_parquet=False,
    )
    if symbol.upper() not in frames:
        raise ValueError(f"No bars returned for {symbol.upper()}.")
    return frames[symbol.upper()]


def format_decision(decision: dict[str, Any]) -> str:
    """Format a monitor decision as concise human-readable text."""

    symbol = decision.get("symbol") or "UNKNOWN"
    status = decision.get("status")
    timestamp = decision.get("timestamp")
    if status != "ok":
        return (
            f"{symbol} {timestamp}: {status.upper()} "
            "(no evaluated non-MOC bar available; no action)"
        )
    ratio = decision.get("volume_ratio_tod")
    ratio_text = f"{ratio:.2f}x" if ratio is not None else "n/a"
    gap_pct = decision.get("vwma_gap_pct")
    gap_text = f"{gap_pct * 100.0:.3f}%" if gap_pct is not None else "n/a"

    def _number(key: str, digits: int = 4) -> str:
        value = decision.get(key)
        return f"{value:.{digits}f}" if value is not None else "n/a"

    high = " (high conviction)" if decision.get("high_conviction") else ""
    moc_note = (
        f" [latest raw bar {decision.get('latest_bar_timestamp')} was MOC-excluded]"
        if decision.get("latest_bar_was_moc")
        else ""
    )
    return (
        f"{symbol} {timestamp}: tier={decision.get('tier')} "
        f"{decision.get('tier_label')} action={decision.get('action')}{high} | "
        f"close={_number('close')} "
        f"session_vwap={_number('session_vwap')} "
        f"EXPMA5={_number('expma_fast')} "
        f"EXPMA10={_number('expma_slow')} "
        f"VWMA5={_number('vwma_fast')} "
        f"VWMA10={_number('vwma_slow')} "
        f"VWMA20={_number('vwma_trend')} "
        f"K={_number('kdj_k', 2)} D={_number('kdj_d', 2)} J={_number('kdj_j', 2)} "
        f"down-gap={gap_text} vol_ratio_tod={ratio_text}{moc_note}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only Session VWAP + VWMA/EXPMA/KDJ breakdown monitor."
    )
    parser.add_argument(
        "--symbol",
        action="append",
        dest="symbols",
        help="Symbol to evaluate (repeatable; default TECL and TQQQ).",
    )
    parser.add_argument("--timeframe", default="15Min")
    parser.add_argument(
        "--history-days",
        type=int,
        default=60,
        help="Calendar days to fetch when not using --parquet (default 60).",
    )
    parser.add_argument(
        "--parquet",
        type=Path,
        default=None,
        help="Read bars from a local Parquet file instead of Alpaca.",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    args = parser.parse_args(argv)

    symbols = [symbol.upper() for symbol in (args.symbols or ["TECL", "TQQQ"])]
    if args.parquet is not None and len(symbols) != 1:
        parser.error("--parquet requires exactly one --symbol")

    decisions: list[dict[str, Any]] = []
    exit_code = 0
    for symbol in symbols:
        try:
            bars = load_bars(
                symbol,
                timeframe=args.timeframe,
                history_days=args.history_days,
                parquet_path=args.parquet,
            )
            monitor = VWMAVolumeBreakdownStrategy(
                VWMABreakdownParams(symbol=symbol)
            )
            decision = monitor.latest_decision(bars)
        except Exception as exc:  # pragma: no cover - CLI error branch
            decisions.append(
                {
                    "symbol": symbol,
                    "status": "error",
                    "error": str(exc),
                }
            )
            exit_code = 1
            continue
        decisions.append(decision)
        if decision["status"] != "ok":
            exit_code = 1

    if args.json:
        print(json.dumps(decisions, indent=2, default=str))
    else:
        for decision in decisions:
            if decision.get("status") == "error":
                print(f"{decision.get('symbol')}: ERROR {decision.get('error')}")
            else:
                print(format_decision(decision))
    return exit_code


if __name__ == "__main__":  # pragma: no cover - manual CLI entry
    raise SystemExit(main())
