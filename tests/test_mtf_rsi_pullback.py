"""Tests for the isolated MTF Daily Trend + 4-Hour RSI Pullback profile (no network)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from alpaca.data.enums import Adjustment, DataFeed
from alpaca.trading.enums import OrderClass, OrderSide, OrderStatus
from alpaca.trading.requests import LimitOrderRequest

import paper_trading.execution.broker as broker_mod
from paper_trading.execution.broker import AlpacaBroker
from paper_trading.execution.journal import OrderJournal
from research.strategies.mtf_rsi_pullback.backtest import MTFBacktestEngine, run_mtf_evidence
from research.strategies.mtf_rsi_pullback.config import MTFRSIPullbackConfig
from research.strategies.mtf_rsi_pullback.data import (
    SIPDataClient,
    inspect_4h_alignment,
    trim_incomplete_bars,
)
from research.strategies.mtf_rsi_pullback.execution import MTFBracketExecutor, build_client_order_id
from research.strategies.mtf_rsi_pullback.strategy import (
    MTFRSIPullbackStrategy,
    compute_atr,
    compute_rsi,
)

LIVE_PHRASE = "I_UNDERSTAND_LIVE_TRADING"


class FakeSettings:
    def __init__(self, journal_path: str, paper: bool = True, allow_live: str = "") -> None:
        self.api_key = "k"
        self.secret_key = "s"
        self.paper = paper
        self.allow_live = allow_live
        self.max_order_dollar_value = 5000.0
        self.max_position_dollar_value = 15000.0
        self.limit_offset_bps = 5.0
        self.client_order_id_prefix = "test"
        self.journal_path = journal_path
        self.benchmark_symbol = "SPY"
        self.cash_buffer_weight = 0.05
        self.oos_split_ratio = 0.3

    def validate(self) -> None:
        return None

    def is_live_allowed(self) -> bool:
        return (not self.paper) and self.allow_live == LIVE_PHRASE


def _make_daily_uptrend(n_days: int = 280, start: str = "2024-11-01") -> pd.DataFrame:
    idx = pd.bdate_range(start, periods=n_days, tz="America/New_York").tz_convert("UTC")
    close = np.linspace(100.0, 150.0, n_days)
    return pd.DataFrame(
        {
            "open": close - 0.5,
            "high": close + 1.0,
            "low": close - 1.0,
            "close": close,
            "volume": 1_000_000,
        },
        index=idx,
    )


def _make_4h_pullback_and_bounce(start: str = "2025-10-01") -> pd.DataFrame:
    # Build deterministic 4H series: steady -> sharp pullback (RSI < 35) -> bounce (RSI >= 35) -> rally (RSI >= 68).
    closes = (
        [140.0] * 18
        + [138.0, 135.0, 132.0, 129.0, 126.0, 124.0]  # sharp drop pushes RSI < 35
        + [127.0, 130.0, 134.0, 138.0, 142.0, 146.0, 150.0, 154.0, 158.0, 162.0]  # bounce & rally
    )
    idx = pd.date_range(start, periods=len(closes), freq="4h", tz="UTC")
    closes_arr = np.array(closes, dtype=float)
    return pd.DataFrame(
        {
            "open": closes_arr - 0.4,
            "high": closes_arr + 1.2,
            "low": closes_arr - 1.2,
            "close": closes_arr,
            "volume": 250_000,
        },
        index=idx,
    )


def test_config_validation_rejects_invalid_thresholds():
    cfg = MTFRSIPullbackConfig(rsi_entry_threshold=70.0, rsi_exit_threshold=65.0)
    with pytest.raises(ValueError):
        cfg.validate()

    cfg_bad_ma = MTFRSIPullbackConfig(daily_ema_window=200, daily_sma_window=100)
    with pytest.raises(ValueError):
        cfg_bad_ma.validate()


def test_rsi_and_atr_indicators():
    up = pd.Series([100.0 + i for i in range(25)])
    rsi = compute_rsi(up, period=14)
    assert rsi.iloc[-1] == pytest.approx(100.0)

    df = _make_4h_pullback_and_bounce()
    atr = compute_atr(df, period=14)
    assert atr.iloc[-1] > 0


def test_trim_incomplete_4h_bar_and_alignment_inspection():
    idx = pd.DatetimeIndex(
        [
            datetime(2026, 1, 5, 13, 0, tzinfo=timezone.utc),
            datetime(2026, 1, 5, 17, 0, tzinfo=timezone.utc),
        ]
    )
    df = pd.DataFrame({"open": [100, 101], "high": [102, 103], "low": [99, 100], "close": [101, 102]}, index=idx)

    # At 19:00 UTC, the 17:00 UTC bar (covers 17:00-21:00 UTC) is still forming.
    trimmed, dropped = trim_incomplete_bars(df, timedelta(hours=4), now=datetime(2026, 1, 5, 19, 0, tzinfo=timezone.utc))
    assert dropped is True
    assert len(trimmed) == 1

    # At 21:05 UTC, the 17:00 UTC bar has closed.
    kept, dropped2 = trim_incomplete_bars(df, timedelta(hours=4), now=datetime(2026, 1, 5, 21, 5, tzinfo=timezone.utc))
    assert dropped2 is False
    assert len(kept) == 2

    info = inspect_4h_alignment(df, now=datetime(2026, 1, 5, 21, 5, tzinfo=timezone.utc))
    assert info["latest_bar_closed"] is True
    assert info["utc_hours"] == [13, 17]


def test_sip_data_client_uses_sip_and_adjustment_all(tmp_path):
    captured = {}

    class FakeHistoricalClient:
        def get_stock_bars(self, req):
            captured["request"] = req
            idx = pd.MultiIndex.from_tuples(
                [("SPY", datetime(2026, 1, 5, 13, 0, tzinfo=timezone.utc))],
                names=["symbol", "timestamp"],
            )
            df = pd.DataFrame(
                {"open": [500.0], "high": [502.0], "low": [499.0], "close": [501.0], "volume": [1000]},
                index=idx,
            )
            return SimpleNamespace(df=df)

    cfg = MTFRSIPullbackConfig(symbols=("SPY",), data_dir=tmp_path)
    client = SIPDataClient(cfg=cfg, data_client=FakeHistoricalClient())
    out = client.fetch_bars(["SPY"], start=datetime(2026, 1, 1, tzinfo=timezone.utc), timeframe="4Hour")

    req = captured["request"]
    assert req.feed == DataFeed.SIP
    assert req.adjustment == Adjustment.ALL
    assert "SPY" in out
    assert (tmp_path / "SPY_4Hour_sip_all.parquet").exists()


def test_strategy_detects_uptrend_pullback_bounce_and_overbought_exit():
    daily = _make_daily_uptrend()
    h4 = _make_4h_pullback_and_bounce()
    cfg = MTFRSIPullbackConfig(symbols=("SPY",), rsi_entry_threshold=35.0, rsi_exit_threshold=68.0)
    strat = MTFRSIPullbackStrategy(cfg)
    evaluated = strat.evaluate_symbol(daily, h4)

    assert evaluated["trend_ok"].iloc[-1]
    assert (evaluated["signal"] == 1).sum() >= 1
    assert (evaluated["signal"] == -1).sum() >= 1

    # Verify stop-loss is 2.0x ATR below close on entry bar.
    entry_row = evaluated[evaluated["signal"] == 1].iloc[0]
    expected_stop = round(float(entry_row["close"]) - 2.0 * float(entry_row["atr_14"]), 2)
    assert entry_row["stop_loss_price"] == pytest.approx(expected_stop, abs=0.02)


def test_backtest_and_evidence_respect_next_bar_open_and_position_cap(tmp_path):
    daily_a = _make_daily_uptrend()
    h4_a = _make_4h_pullback_and_bounce()
    daily = {"AAA": daily_a, "BBB": daily_a.copy(), "CCC": daily_a.copy()}
    h4 = {"AAA": h4_a, "BBB": h4_a.copy(), "CCC": h4_a.copy()}

    cfg = MTFRSIPullbackConfig(
        symbols=("AAA", "BBB", "CCC"),
        max_concurrent_positions=2,
        data_dir=tmp_path,
        journal_path=tmp_path / "orders.jsonl",
    )
    engine = MTFBacktestEngine(cfg, initial_capital=10_000.0, slippage_bps=5.0)
    rep = engine.run_portfolio(daily, h4, benchmark_df=daily_a, benchmark_symbol="SPY")
    assert rep.total_trades >= 1
    assert rep.max_concurrent_positions == 2

    ev = run_mtf_evidence(daily, h4, cfg=cfg, initial_capital=10_000.0, bps_levels=(0.0, 25.0), benchmark_df=daily_a)
    assert len(ev["slippage_sweep"]) == 2
    assert ev["slippage_sweep"][0][1].final_equity >= ev["slippage_sweep"][-1][1].final_equity


class _FakeTradingClient:
    def __init__(self, market_open: bool = True, positions=None, open_orders=None, existing_order=None):
        self._market_open = market_open
        self._positions = positions or []
        self._open_orders = open_orders or []
        self._existing_order = existing_order
        self.submitted = []
        self.canceled = []

    def get_clock(self):
        return SimpleNamespace(is_open=self._market_open)

    def get_all_positions(self):
        return list(self._positions)

    def get_open_position(self, symbol):
        for p in self._positions:
            if p.symbol == symbol:
                return p

        class _NotFoundError(broker_mod.APIError):
            status_code = 404

        raise _NotFoundError("not found")

    def get_orders(self, filter=None):  # noqa: A002
        return list(self._open_orders)

    def get_order_by_client_id(self, cid):
        if self._existing_order is not None and self._existing_order.client_order_id == cid:
            return self._existing_order
        return None

    def submit_order(self, order_data):
        self.submitted.append(order_data)
        return SimpleNamespace(
            id=uuid.uuid4(),
            client_order_id=order_data.client_order_id,
            symbol=order_data.symbol,
            side=order_data.side,
            qty=str(order_data.qty),
            limit_price=str(order_data.limit_price),
            status=OrderStatus.NEW,
            filled_qty="0",
            filled_avg_price=None,
        )

    def cancel_order_by_id(self, order_id):
        self.canceled.append(order_id)


def _make_executor(tmp_path, monkeypatch, market_open=True, positions=None, max_positions=5):
    fake_settings = FakeSettings(journal_path=str(tmp_path / "orders.jsonl"))
    monkeypatch.setattr(broker_mod, "settings", fake_settings)
    fake_tc = _FakeTradingClient(market_open=market_open, positions=positions)
    fake_dc = SimpleNamespace(
        get_stock_latest_trade=lambda req: {
            s: SimpleNamespace(price=100.0) for s in ([req.symbol_or_symbols] if isinstance(req.symbol_or_symbols, str) else req.symbol_or_symbols)
        }
    )
    monkeypatch.setattr(broker_mod, "TradingClient", lambda **kw: fake_tc)
    monkeypatch.setattr(broker_mod, "StockHistoricalDataClient", lambda **kw: fake_dc)

    broker = AlpacaBroker(journal=OrderJournal(fake_settings.journal_path))
    cfg = MTFRSIPullbackConfig(
        symbols=("AAPL", "MSFT"),
        max_concurrent_positions=max_positions,
        data_dir=tmp_path,
        journal_path=tmp_path / "orders.jsonl",
    )
    return MTFBracketExecutor(cfg=cfg, broker=broker, settings_obj=fake_settings), fake_tc


def test_executor_submits_limit_bracket_and_journals(tmp_path, monkeypatch):
    executor, fake_tc = _make_executor(tmp_path, monkeypatch, market_open=True)
    sig = MTFRSIPullbackStrategy(executor.cfg).latest_signal(
        "AAPL", _make_daily_uptrend(), _make_4h_pullback_and_bounce()
    )
    buy_sig = SimpleNamespace(**{**sig.__dict__, "signal": 1, "atr_14": 2.0})
    decision = executor.submit_limit_bracket_buy(buy_sig, order_dollars=1000.0)

    assert decision.action == "submitted_bracket"
    sent = fake_tc.submitted[0]
    assert isinstance(sent, LimitOrderRequest)
    assert sent.order_class == OrderClass.BRACKET
    assert sent.stop_loss.stop_price == pytest.approx(sent.limit_price - 4.0, abs=0.02)
    assert sent.take_profit.limit_price == pytest.approx(sent.limit_price + 8.0, abs=0.02)
    assert len(executor.broker.journal.load()) == 2


def test_executor_defers_bracket_when_market_closed(tmp_path, monkeypatch):
    executor, fake_tc = _make_executor(tmp_path, monkeypatch, market_open=False)
    sig = MTFRSIPullbackStrategy(executor.cfg).latest_signal(
        "AAPL", _make_daily_uptrend(), _make_4h_pullback_and_bounce()
    )
    buy_sig = SimpleNamespace(**{**sig.__dict__, "signal": 1, "atr_14": 2.0})
    decision = executor.submit_limit_bracket_buy(buy_sig, order_dollars=1000.0)

    assert decision.action == "deferred"
    assert fake_tc.submitted == []


def test_executor_enforces_max_concurrent_positions_and_order_cap(tmp_path, monkeypatch):
    pos = [SimpleNamespace(symbol="MSFT", qty="10", market_value="1000")]
    executor, fake_tc = _make_executor(tmp_path, monkeypatch, market_open=True, positions=pos, max_positions=1)
    sig = MTFRSIPullbackStrategy(executor.cfg).latest_signal(
        "AAPL", _make_daily_uptrend(), _make_4h_pullback_and_bounce()
    )
    buy_sig = SimpleNamespace(**{**sig.__dict__, "signal": 1, "atr_14": 2.0})

    capped = executor.submit_limit_bracket_buy(buy_sig, order_dollars=1000.0)
    assert capped.action == "skipped"
    assert fake_tc.submitted == []

    # Now test dollar cap fail-closed when slot is free.
    executor2, fake_tc2 = _make_executor(tmp_path / "sub", monkeypatch, market_open=True, positions=[], max_positions=5)
    with pytest.raises(ValueError, match="MAX_ORDER_DOLLAR_VALUE"):
        executor2.submit_limit_bracket_buy(buy_sig, order_dollars=10_000.0)
    assert fake_tc2.submitted == []


def test_client_order_id_is_deterministic_and_within_limit():
    ts = pd.Timestamp("2026-12-13 17:00:00+00:00")
    cid1 = build_client_order_id("alpaca", "BRK.B", "buy", ts)
    cid2 = build_client_order_id("alpaca", "BRK.B", "buy", ts)
    assert cid1 == cid2
    assert len(cid1) <= 48


def test_executor_rsi_exit_cancels_open_legs_and_sells_limit(tmp_path, monkeypatch):
    pos = [SimpleNamespace(symbol="AAPL", qty="10", market_value="1000")]
    open_legs = [SimpleNamespace(id=uuid.uuid4(), symbol="AAPL", side=OrderSide.SELL)]
    executor, fake_tc = _make_executor(tmp_path, monkeypatch, market_open=True, positions=pos)
    fake_tc._open_orders = open_legs

    sig = MTFRSIPullbackStrategy(executor.cfg).latest_signal(
        "AAPL", _make_daily_uptrend(), _make_4h_pullback_and_bounce()
    )
    sell_sig = SimpleNamespace(**{**sig.__dict__, "signal": -1})
    decision = executor.submit_rsi_exit(sell_sig)

    assert decision.action == "submitted_exit"
    assert fake_tc.canceled == [open_legs[0].id]
    sent = fake_tc.submitted[0]
    assert isinstance(sent, LimitOrderRequest)
    assert sent.side == OrderSide.SELL
