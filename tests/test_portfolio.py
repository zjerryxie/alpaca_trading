"""Portfolio contract, rebalancer and portfolio backtest tests."""

import pandas as pd
import pytest

from backtest.portfolio_engine import PortfolioBacktestEngine
from strategies.base_strategy import validate_weights
from strategies.portfolio import (
    EqualWeightStrategy,
    MomentumPortfolioStrategy,
    PortfolioRebalancer,
)


def frame(closes):
    idx = pd.bdate_range("2024-01-01", periods=len(closes))
    return pd.DataFrame({"open": closes, "close": closes}, index=idx)


def test_equal_weight_sums_minus_cash_buffer():
    data = {"AAA": frame([1, 2, 3]), "BBB": frame([4, 5, 6])}
    weights = EqualWeightStrategy(cash_buffer_weight=0.1).target_weights(data)
    assert weights["AAA"] == pytest.approx(0.45)
    assert weights["BBB"] == pytest.approx(0.45)
    assert sum(weights.values()) == pytest.approx(0.9)


def test_momentum_selects_top_winners_only():
    data = {"WIN": frame([10, 11, 12, 13]), "LOSE": frame([10, 9, 8, 7])}
    weights = MomentumPortfolioStrategy(lookback=2, top_n=1).target_weights(data)
    assert set(weights) == {"WIN"}
    assert weights["WIN"] == pytest.approx(0.95)


def test_validate_weights_rejects_negative_and_over_allocated():
    with pytest.raises(ValueError):
        validate_weights({"AAA": -0.1})
    with pytest.raises(ValueError):
        validate_weights({"AAA": 0.7, "BBB": 0.7})


def test_rebalancer_sweeps_residual_into_bil():
    rb = PortfolioRebalancer(cash_buffer_weight=0.0, use_bil=True, bil_symbol="BIL")
    eff = rb.effective_targets({"AAA": 0.6})
    assert eff["AAA"] == pytest.approx(0.6)
    assert eff["BIL"] == pytest.approx(0.4)


def test_rebalancer_buys_toward_target_with_whole_shares():
    rb = PortfolioRebalancer(min_trade_dollars=1.0)
    orders = rb.compute_orders({"AAA": 0.5}, nav=1000, current_positions={}, prices={"AAA": 100})
    assert len(orders) == 1
    assert orders[0].side == "buy"
    assert orders[0].qty == 5


def test_rebalancer_full_exit_of_untargeted_position():
    rb = PortfolioRebalancer()
    orders = rb.compute_orders(
        {}, nav=1000, current_positions={"OLD": {"qty": 3, "market_value": 300}}, prices={"OLD": 100}
    )
    assert len(orders) == 1
    assert orders[0].side == "sell"
    assert orders[0].qty == 3


def test_rebalancer_splits_to_respect_order_cap():
    rb = PortfolioRebalancer()
    orders = rb.compute_orders(
        {"AAA": 0.5}, nav=10000, current_positions={}, prices={"AAA": 100}, max_order_dollars=1000
    )
    assert sum(o.qty for o in orders) == 50
    assert len(orders) == 5


def test_rebalancer_skips_trades_below_minimum():
    rb = PortfolioRebalancer(min_trade_dollars=1000.0)
    orders = rb.compute_orders({"AAA": 0.5}, nav=100, current_positions={}, prices={"AAA": 100})
    assert orders == []


def test_portfolio_engine_runs_and_rebalances():
    data = {
        "AAA": frame([10, 10, 11, 11, 12, 12, 13]),
        "BBB": frame([10, 10, 10, 10, 10, 10, 10]),
    }
    strategy = EqualWeightStrategy(cash_buffer_weight=0.0)
    engine = PortfolioBacktestEngine(initial_capital=1000, slippage_bps=0, rebalance_every=2)
    report = engine.run(data, strategy)
    assert report.n_rebalances >= 1
    assert report.final_equity > 0
    assert report.strategy == "EqualWeight"
