"""Compare Alpaca paper fills against IBKR paper fills via CSV import.

Per the project rules this is import-and-diff only: it never talks to IBKR or
contains Gateway code. Export IBKR paper fills to CSV, point ``load_fills_csv`` at
it, and diff the volume-weighted average prices (VWAPs) against the Alpaca
journal / fills. This gives a like-for-like execution-quality check between the
two paper venues.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd


@dataclass
class Fill:
    symbol: str
    side: str  # "buy" or "sell"
    qty: float
    price: float
    timestamp: str | None = None
    source: str = ""


def fills_from_journal(rows: list[dict]) -> list[Fill]:
    """Extract ``Fill`` objects from order-journal rows (only filled portions)."""
    fills: list[Fill] = []
    for row in rows:
        filled_qty = float(row.get("filled_qty") or 0.0)
        price = row.get("filled_avg_price")
        if filled_qty <= 0 or price is None:
            continue
        fills.append(
            Fill(
                symbol=str(row["symbol"]).upper(),
                side=str(row["side"]).lower(),
                qty=filled_qty,
                price=float(price),
                timestamp=row.get("updated_at"),
                source="alpaca",
            )
        )
    return fills


def load_fills_csv(
    path: str | Path,
    symbol_col: str = "symbol",
    side_col: str = "side",
    qty_col: str = "qty",
    price_col: str = "price",
    time_col: str = "time",
    source: str = "ibkr",
) -> list[Fill]:
    """Load an IBKR (or any broker) fills CSV into ``Fill`` objects."""
    df = pd.read_csv(path)
    required = {symbol_col, side_col, qty_col, price_col}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Fills CSV missing required columns: {sorted(missing)}")

    fills: list[Fill] = []
    has_time = time_col in df.columns
    for _, row in df.iterrows():
        fills.append(
            Fill(
                symbol=str(row[symbol_col]).upper(),
                side=str(row[side_col]).lower(),
                qty=float(row[qty_col]),
                price=float(row[price_col]),
                timestamp=str(row[time_col]) if has_time else None,
                source=source,
            )
        )
    return fills


def _vwap(fills: list[Fill]) -> float | None:
    total_qty = sum(f.qty for f in fills)
    if total_qty <= 0:
        return None
    return sum(f.qty * f.price for f in fills) / total_qty


def compare_fills(alpaca: list[Fill], ibkr: list[Fill]) -> dict:
    """Return per-symbol and overall VWAP/qty differences (Alpaca vs IBKR)."""
    symbols = sorted({f.symbol for f in alpaca} | {f.symbol for f in ibkr})
    per_symbol: dict[str, dict] = {}
    for sym in symbols:
        a = [f for f in alpaca if f.symbol == sym]
        b = [f for f in ibkr if f.symbol == sym]
        a_vwap, b_vwap = _vwap(a), _vwap(b)
        diff_bps = None
        if a_vwap is not None and b_vwap and b_vwap > 0:
            diff_bps = (a_vwap - b_vwap) / b_vwap * 10_000.0
        per_symbol[sym] = {
            "alpaca_qty": round(sum(f.qty for f in a), 4),
            "ibkr_qty": round(sum(f.qty for f in b), 4),
            "alpaca_vwap": round(a_vwap, 4) if a_vwap is not None else None,
            "ibkr_vwap": round(b_vwap, 4) if b_vwap is not None else None,
            "vwap_diff_bps": round(diff_bps, 2) if diff_bps is not None else None,
        }

    a_all, b_all = _vwap(alpaca), _vwap(ibkr)
    overall_bps = None
    if a_all is not None and b_all and b_all > 0:
        overall_bps = (a_all - b_all) / b_all * 10_000.0

    return {
        "symbols": per_symbol,
        "overall": {
            "alpaca_vwap": round(a_all, 4) if a_all is not None else None,
            "ibkr_vwap": round(b_all, 4) if b_all is not None else None,
            "vwap_diff_bps": round(overall_bps, 2) if overall_bps is not None else None,
        },
    }


def slippage_vs_reference(
    fills: list[Fill], reference_prices: dict[str, float]
) -> dict:
    """Signed slippage vs a reference (arrival) price; positive = cost to trader."""
    per_fill: list[dict] = []
    for f in fills:
        ref = reference_prices.get(f.symbol)
        if not ref or ref <= 0:
            continue
        raw = (f.price - ref) / ref * 10_000.0
        signed = raw if f.side == "buy" else -raw
        per_fill.append(
            {
                "symbol": f.symbol,
                "side": f.side,
                "qty": f.qty,
                "price": f.price,
                "slippage_bps": round(signed, 2),
            }
        )
    mean = (
        sum(p["slippage_bps"] for p in per_fill) / len(per_fill) if per_fill else None
    )
    return {
        "fills": per_fill,
        "mean_slippage_bps": round(mean, 2) if mean is not None else None,
    }
