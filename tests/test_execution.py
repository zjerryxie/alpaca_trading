"""Execution adapter + order journal tests (no network: broker clients are faked)."""

import uuid
from types import SimpleNamespace

import pytest
from alpaca.trading.enums import OrderSide, OrderStatus
from alpaca.trading.requests import LimitOrderRequest

import paper_trading.execution.broker as broker_mod
from paper_trading.execution.broker import AlpacaBroker, marketable_limit_price
from paper_trading.execution.journal import JournalEntry, OrderJournal

LIVE_PHRASE = "I_UNDERSTAND_LIVE_TRADING"


class FakeSettings:
    def __init__(self, paper=True, allow_live="", journal_path="unused"):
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

    def validate(self):
        return None

    def is_live_allowed(self):
        return (not self.paper) and self.allow_live == LIVE_PHRASE


def make_order(
    client_order_id="cid-1",
    side=OrderSide.BUY,
    symbol="AAPL",
    qty="10",
    limit_price="100.0",
    status=OrderStatus.NEW,
    filled_qty="0",
    filled_avg_price=None,
):
    return SimpleNamespace(
        id=uuid.uuid4(),
        client_order_id=client_order_id,
        symbol=symbol,
        side=side,
        qty=qty,
        limit_price=limit_price,
        status=status,
        filled_qty=filled_qty,
        filled_avg_price=filled_avg_price,
    )


class FakeTradingClient:
    def __init__(self, order=None, orders=None):
        self._order = order
        self._orders = orders or []
        self.submitted = []
        self.canceled = []
        self.replaced = []

    def submit_order(self, order_data):
        self.submitted.append(order_data)
        return make_order(
            client_order_id=order_data.client_order_id,
            side=order_data.side,
            symbol=order_data.symbol,
            qty=str(order_data.qty),
            limit_price=str(order_data.limit_price),
        )

    def get_order_by_client_id(self, client_order_id):
        if self._order is not None and self._order.client_order_id == client_order_id:
            return self._order
        return None

    def cancel_order_by_id(self, order_id):
        self.canceled.append(order_id)

    def replace_order_by_id(self, order_id, order_data=None):
        self.replaced.append((order_id, order_data))
        limit = getattr(order_data, "limit_price", "100.0")
        return make_order(client_order_id="cid-1", limit_price=str(limit))

    def get_orders(self, filter=None):  # noqa: A002 - mirrors SDK signature
        return list(self._orders)


@pytest.fixture
def broker(tmp_path, monkeypatch):
    fake = FakeSettings(journal_path=str(tmp_path / "orders.jsonl"))
    monkeypatch.setattr(broker_mod, "settings", fake)
    monkeypatch.setattr(broker_mod, "TradingClient", lambda **kw: FakeTradingClient(order=make_order()))
    monkeypatch.setattr(broker_mod, "StockHistoricalDataClient", lambda **kw: object())
    b = AlpacaBroker(journal=OrderJournal(fake.journal_path))
    b.get_current_position_value = lambda symbol: 0.0
    return b


def test_marketable_limit_price_directions_and_rounding():
    assert marketable_limit_price(100, OrderSide.BUY, 5) == 100.05
    assert marketable_limit_price(100, OrderSide.SELL, 5) == 99.95
    assert marketable_limit_price(100, OrderSide.BUY, 0) == 100.0
    with pytest.raises(ValueError):
        marketable_limit_price(0, OrderSide.BUY, 5)
    with pytest.raises(ValueError):
        marketable_limit_price(100, OrderSide.BUY, -1)


def test_submit_limit_order_sends_limit_and_journals(broker):
    result = broker.submit_limit_order("aapl", 10, OrderSide.BUY, limit_price=100.0)
    sent = broker.trading_client.submitted[0]
    assert isinstance(sent, LimitOrderRequest)
    assert sent.limit_price == 100.0
    assert result.status == "new"
    rows = broker.journal.load()
    assert rows[-1]["symbol"] == "AAPL"
    assert rows[-1]["client_order_id"] == result.client_order_id


def test_per_order_cap_fails_closed(broker):
    with pytest.raises(ValueError):
        broker.submit_limit_order("AAPL", 10, OrderSide.BUY, limit_price=1000.0)  # 10k > 5k
    assert broker.trading_client.submitted == []
    assert broker.journal.load() == []


def test_position_cap_fails_closed(broker):
    broker.get_current_position_value = lambda symbol: 12000.0
    with pytest.raises(ValueError):
        broker.submit_limit_order("AAPL", 50, OrderSide.BUY, limit_price=100.0)  # 5k + 12k > 15k
    assert broker.trading_client.submitted == []


def test_idempotent_replay_does_not_resubmit(broker):
    existing = make_order(client_order_id="dup-1")
    broker.trading_client = FakeTradingClient(order=existing)
    result = broker.submit_limit_order(
        "AAPL", 5, OrderSide.BUY, limit_price=100.0, client_order_id="dup-1"
    )
    assert result.idempotent_replay is True
    assert broker.trading_client.submitted == []


def test_reconcile_flags_partial_fills(broker):
    cid = "partial-1"
    broker.journal.record(
        JournalEntry(
            client_order_id=cid, symbol="AAPL", side="buy", qty=10, limit_price=100.0,
            time_in_force="day",
        )
    )
    filled = make_order(
        client_order_id=cid, qty="10", status=OrderStatus.PARTIALLY_FILLED,
        filled_qty="4", filled_avg_price="99.5",
    )
    broker.trading_client = FakeTradingClient(orders=[filled])
    result = broker.reconcile()
    assert len(result["partial_fills"]) == 1
    assert result["partial_fills"][0]["filled_qty"] == 4.0


def test_cancel_updates_journal(broker):
    existing = make_order(client_order_id="c1")
    broker.trading_client = FakeTradingClient(order=existing)
    broker.journal.record(
        JournalEntry(
            client_order_id="c1", symbol="AAPL", side="buy", qty=1, limit_price=100.0,
            time_in_force="day",
        )
    )
    broker.cancel_order("c1")
    assert broker.trading_client.canceled == [existing.id]
    assert broker.journal.get("c1")["status"] == "canceled"


def test_replace_updates_journal(broker):
    existing = make_order(client_order_id="r1")
    broker.trading_client = FakeTradingClient(order=existing)
    broker.journal.record(
        JournalEntry(
            client_order_id="r1", symbol="AAPL", side="buy", qty=1, limit_price=100.0,
            time_in_force="day",
        )
    )
    result = broker.replace_order("r1", limit_price=99.0)
    assert result.limit_price == 99.0
    assert broker.journal.get("r1")["note"] == "replaced"


def test_adapter_gate_blocks_live(broker, monkeypatch):
    monkeypatch.setattr(broker_mod.settings, "paper", False)
    monkeypatch.setattr(broker_mod.settings, "allow_live", "")
    with pytest.raises(RuntimeError):
        broker._assert_paper_gate()


def test_order_journal_is_append_only(tmp_path):
    journal = OrderJournal(tmp_path / "j.jsonl")
    journal.record(
        JournalEntry(
            client_order_id="x", symbol="AAPL", side="buy", qty=1, limit_price=10.0,
            time_in_force="day",
        )
    )
    journal.append_update("x", status="filled", filled_qty=1.0)
    assert len(journal.load()) == 2
    assert journal.get("x")["status"] == "filled"

