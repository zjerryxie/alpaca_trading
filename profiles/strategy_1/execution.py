"""Paper execution adapter for strategy_1 (SMA crossover, long/cash).

This module turns a frozen SMA signal into capped limit orders through
``AlpacaBroker``. It never uses market orders and never bypasses broker safety
gates (paper-first, dollar caps, journal, idempotent client IDs).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import pandas as pd
from alpaca.trading.enums import OrderSide

from data.downloader import AlpacaDataDownloader
from execution.alpaca_broker import AlpacaBroker, OrderResult
from execution.order_journal import OrderJournal
from profiles.strategy_1.backtest import normalize_index
from profiles.strategy_1.config import Strategy1Config
from strategies.ma_crossover import MovingAverageCrossover


@dataclass(frozen=True)
class PaperDecision:
    symbol: str
    action: str  # submitted_buy, submitted_sell, hold, skipped
    reason: str
    target_pos: int
    latest_close: float
    order_result: OrderResult | None = None


def build_client_order_id(prefix: str, symbol: str, side: str, bar_ts: pd.Timestamp) -> str:
    ts = pd.Timestamp(bar_ts)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    else:
        ts = ts.tz_convert("UTC")
    clean_prefix = (prefix or "alpaca")[:10]
    clean_sym = symbol.strip().upper().replace(".", "")[:8]
    side_tag = "b" if side.lower() == "buy" else "s"
    return f"{clean_prefix}-s1-{clean_sym}-{side_tag}-{ts.strftime('%Y%m%d')}"[:48]


def latest_target(cfg: Strategy1Config, bars: pd.DataFrame) -> tuple[int, float, pd.Timestamp]:
    strategy = MovingAverageCrossover(fast_window=cfg.fast_window, slow_window=cfg.slow_window)
    signals = strategy.generate_signals(bars)
    last = signals.iloc[-1]
    return int(last["target_pos"]), float(last["close"]), pd.Timestamp(signals.index[-1])


class Strategy1PaperExecutor:
    def __init__(
        self,
        cfg: Strategy1Config | None = None,
        broker: AlpacaBroker | None = None,
        settings_obj: Any = None,
    ) -> None:
        self.cfg = cfg or Strategy1Config()
        self.cfg.validate()
        if settings_obj is None:
            from config import settings as default_settings

            settings_obj = default_settings
        self.settings = settings_obj
        self.broker = broker or AlpacaBroker(journal=OrderJournal(str(self.cfg.journal_path)))

    def run(self, *, order_dollars: float | None = None, use_cache: bool = False) -> PaperDecision:
        symbol = self.cfg.symbol.strip().upper()
        if use_cache:
            from profiles.strategy_1.backtest import load_window_data, slice_window

            data = load_window_data(self.cfg, [symbol], use_cache=True, save_parquet=False)
            bars = data.get(symbol)
            if bars is None or bars.empty:
                raise RuntimeError(f"No cached {symbol} bars available for paper execution.")
            bars = slice_window(bars, *self.cfg.window_bounds())
        else:
            # Always refresh latest bars before making a paper decision.
            downloader = AlpacaDataDownloader()
            end_dt = datetime.now(timezone.utc) - timedelta(minutes=16)
            start_dt = end_dt - timedelta(days=max(self.cfg.slow_window * 3, 120))
            fetched = downloader.fetch_bars([symbol], start=start_dt, end=end_dt, timeframe="1Day", save_parquet=False)
            if symbol not in fetched:
                raise RuntimeError(f"Unable to fetch latest bars for {symbol}.")
            bars = normalize_index(fetched[symbol])
        if len(bars) < self.cfg.slow_window + 1:
            raise ValueError(
                f"Need at least {self.cfg.slow_window + 1} bars for SMA({self.cfg.slow_window})."
            )

        target_pos, latest_close, bar_ts = latest_target(self.cfg, bars)
        dollars = float(self.cfg.max_order_dollar_value if order_dollars is None else order_dollars)
        if dollars <= 0:
            raise ValueError("order_dollars must be positive.")

        positions = self.broker.get_all_positions_map()
        pos = positions.get(symbol)
        held_qty = float(pos["qty"]) if pos and float(pos.get("qty", 0.0)) > 0 else 0.0

        if target_pos == 1 and held_qty <= 0:
            cid = build_client_order_id(self.settings.client_order_id_prefix, symbol, "buy", bar_ts)
            existing = self.broker._lookup_by_client_order_id(cid)
            if existing is not None:
                result = self.broker._to_result(existing, idempotent_replay=True)
                return PaperDecision(
                    symbol, "skipped", f"Idempotent replay {cid}.", target_pos, latest_close, result
                )
            price = self.broker.get_latest_price(symbol)
            # Size from requested dollars, but never exceed configured/global caps.
            max_dollars = min(dollars, self.settings.max_order_dollar_value)
            qty = max(1, int(max_dollars // max(price, 0.01)))
            result = self.broker.submit_limit_order(
                symbol=symbol,
                qty=qty,
                side=OrderSide.BUY,
                client_order_id=cid,
            )
            return PaperDecision(
                symbol, "submitted_buy", f"Submitted BUY {qty} {symbol}.", target_pos, latest_close, result
            )

        if target_pos == 0 and held_qty > 0:
            cid = build_client_order_id(self.settings.client_order_id_prefix, symbol, "sell", bar_ts)
            existing = self.broker._lookup_by_client_order_id(cid)
            if existing is not None:
                result = self.broker._to_result(existing, idempotent_replay=True)
                return PaperDecision(
                    symbol, "skipped", f"Idempotent replay {cid}.", target_pos, latest_close, result
                )
            result = self.broker.submit_limit_order(
                symbol=symbol,
                qty=held_qty,
                side=OrderSide.SELL,
                client_order_id=cid,
            )
            return PaperDecision(
                symbol,
                "submitted_sell",
                f"Submitted SELL {held_qty} {symbol}.",
                target_pos,
                latest_close,
                result,
            )

        if target_pos == 1:
            return PaperDecision(
                symbol, "hold", "Target is LONG and position already held.", target_pos, latest_close
            )
        return PaperDecision(
            symbol, "hold", "Target is CASH and no position to sell.", target_pos, latest_close
        )
