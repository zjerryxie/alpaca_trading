"""Shared universe scope tests across paper, backtest and research blocks."""

from __future__ import annotations

import argparse
from types import SimpleNamespace

import pytest

import backtest.cli as backtest_cli
import paper_trading.cli as paper_cli
from core.reporting import RunOutput
from core.universes import (
    DEFAULT_UNIVERSE,
    UniverseError,
    available_universes,
    ensure_symbol_in_universe,
    load_universe,
    load_universe_symbols,
    resolve_symbols,
)
import research.strategies.adaptive_trading.cli as adaptive_cli
import research.strategies.hybrid_sma_rsi.cli as hybrid_cli
import research.strategies.mtf_rsi_pullback.cli as mtf_cli
from research.strategies.mtf_rsi_pullback.config import MTFRSIPullbackConfig


def test_shared_etf_universe_is_available_in_core():
    assert DEFAULT_UNIVERSE == "ETF_universe"
    assert DEFAULT_UNIVERSE in available_universes()
    universe = load_universe()
    symbols = load_universe_symbols()
    assert universe.name == "ETF_universe"
    assert len(symbols) == 32
    assert len(universe.constituents) == 32
    assert symbols == tuple(dict.fromkeys(symbols))
    assert {"XLK", "TECL", "QQQ", "SPY"}.issubset(symbols)


def test_shared_stock_universe_is_available_for_stop_loss_scope():
    assert "Stock_universe" in available_universes()
    universe = load_universe("Stock_universe")
    assert universe.name == "Stock_universe"
    assert "MU" in universe.symbols
    assert ensure_symbol_in_universe("mu", "Stock_universe") == "MU"
    with pytest.raises(UniverseError, match="not in shared universe"):
        ensure_symbol_in_universe("XLK", "Stock_universe")


def test_universe_loader_validates_names_and_files():
    with pytest.raises(UniverseError, match="Invalid universe name"):
        load_universe("../ETF_universe")
    with pytest.raises(UniverseError, match="Unknown universe"):
        load_universe("does_not_exist")


def test_resolve_symbols_uses_shared_universe_or_explicit_scope():
    assert resolve_symbols() == load_universe_symbols()
    assert resolve_symbols(universe="ETF_universe") == load_universe_symbols()
    assert resolve_symbols(symbols=["xlk", "XLK", "spy"]) == ("XLK", "SPY")
    assert resolve_symbols(default=("aapl", "msft")) == ("AAPL", "MSFT")
    with pytest.raises(UniverseError, match="either --universe or --symbols"):
        resolve_symbols(universe="ETF_universe", symbols=["XLK"])


def test_ensure_symbol_in_universe_fails_closed():
    assert ensure_symbol_in_universe("xlk", "ETF_universe") == "XLK"
    with pytest.raises(UniverseError, match="not in shared universe"):
        ensure_symbol_in_universe("MSFT", "ETF_universe")  # not an ETF_universe member
    with pytest.raises(UniverseError, match="must not be empty"):
        ensure_symbol_in_universe("", "ETF_universe")


def test_paper_cli_loads_symbol_scope_from_shared_universe(monkeypatch, tmp_path):
    fake_settings = SimpleNamespace(
        benchmark_symbol="SPY",
        oos_split_ratio=0.3,
        validate=lambda: None,
    )
    monkeypatch.setattr(paper_cli, "settings", fake_settings)
    captured = []

    def fake_run_sma_paper(symbols, fast, slow, order_dollars, compare_ibkr=None):
        captured.append(list(symbols))
        return RunOutput("Paper", "ok", {"mode": "sma"})

    monkeypatch.setattr(paper_cli, "run_sma_paper", fake_run_sma_paper)
    paper_cli.main(
        [
            "--strategy",
            "sma",
            "--universe",
            "ETF_universe",
            "--report-dir",
            str(tmp_path),
        ]
    )
    assert captured == [list(load_universe_symbols())]
    metadata = list((tmp_path / "paper_trading").glob("*.json"))
    assert len(metadata) == 1
    assert '"universe": "ETF_universe"' in metadata[0].read_text()


def test_paper_cli_defaults_to_shared_universe(monkeypatch, tmp_path):
    fake_settings = SimpleNamespace(
        benchmark_symbol="SPY",
        oos_split_ratio=0.3,
        validate=lambda: None,
    )
    monkeypatch.setattr(paper_cli, "settings", fake_settings)
    captured = []

    def fake_run_sma_paper(symbols, fast, slow, order_dollars, compare_ibkr=None):
        captured.append(list(symbols))
        return RunOutput("Paper", "ok", {"mode": "sma"})

    monkeypatch.setattr(paper_cli, "run_sma_paper", fake_run_sma_paper)
    paper_cli.main(["--strategy", "sma", "--report-dir", str(tmp_path)])
    assert captured == [list(load_universe_symbols())]
    metadata = list((tmp_path / "paper_trading").glob("*.json"))
    assert len(metadata) == 1
    assert '"universe": "ETF_universe"' in metadata[0].read_text()


def test_backtest_cli_defaults_to_shared_universe(monkeypatch):
    captured = []

    def fake_run_portfolio(
        symbols, lookback, top_n, benchmark, rebalance_every, use_bil
    ):
        captured.append(list(symbols))
        return RunOutput("Portfolio", "ok", {"mode": "portfolio"})

    monkeypatch.setattr(backtest_cli, "run_portfolio", fake_run_portfolio)
    backtest_cli.main(["--mode", "portfolio", "--no-report"])
    assert captured == [list(load_universe_symbols())]


def test_paper_cli_strategy1_defaults_symbol_validation_to_shared_universe(
    monkeypatch,
):
    fake_settings = SimpleNamespace(
        benchmark_symbol="SPY",
        oos_split_ratio=0.3,
        validate=lambda: None,
    )
    monkeypatch.setattr(paper_cli, "settings", fake_settings)

    def should_not_run(*args, **kwargs):
        raise AssertionError("paper executor should not run for out-of-universe symbol")

    monkeypatch.setattr(paper_cli, "run_strategy1_paper", should_not_run)
    with pytest.raises(SystemExit):
        paper_cli.main(
            ["--strategy", "strategy_1", "--symbol", "AAPL", "--no-report"]
        )


def test_paper_cli_strategy1_rejects_symbol_outside_shared_universe(monkeypatch, tmp_path):
    fake_settings = SimpleNamespace(
        benchmark_symbol="SPY",
        oos_split_ratio=0.3,
        validate=lambda: None,
    )
    monkeypatch.setattr(paper_cli, "settings", fake_settings)

    def should_not_run(*args, **kwargs):
        raise AssertionError("paper executor should not run for out-of-universe symbol")

    monkeypatch.setattr(paper_cli, "run_strategy1_paper", should_not_run)
    with pytest.raises(SystemExit):
        paper_cli.main(
            [
                "--strategy",
                "strategy_1",
                "--universe",
                "ETF_universe",
                "--symbol",
                "AAPL",
                "--no-report",
            ]
        )


def test_backtest_cli_loads_symbol_scope_from_shared_universe(monkeypatch, tmp_path):
    captured = []

    def fake_run_portfolio(
        symbols, lookback, top_n, benchmark, rebalance_every, use_bil
    ):
        captured.append(list(symbols))
        return RunOutput("Portfolio", "ok", {"mode": "portfolio"})

    monkeypatch.setattr(backtest_cli, "run_portfolio", fake_run_portfolio)
    backtest_cli.main(
        ["--mode", "portfolio", "--universe", "ETF_universe", "--no-report"]
    )
    assert captured == [list(load_universe_symbols())]


def test_research_mtf_default_universe_is_shared_etf_universe():
    cfg = MTFRSIPullbackConfig()
    assert cfg.symbols == load_universe_symbols()


def test_research_mtf_builds_config_from_shared_universe():
    assert "ETF_universe" in mtf_cli._shared_universe_choices()
    args = argparse.Namespace(
        universe="ETF_universe",
        symbols=None,
        feed="sip",
        adjustment="all",
        rsi_entry=35.0,
        rsi_exit=68.0,
        atr_stop=2.0,
        max_positions=5,
        oos_ratio=0.30,
        benchmark="SPY",
    )
    cfg = mtf_cli._build_config(args)
    assert cfg.symbols == load_universe_symbols()
    args.symbols = ["aapl", "msft"]
    cfg = mtf_cli._build_config(args)
    assert cfg.symbols == ("AAPL", "MSFT")


@pytest.mark.parametrize("module", [adaptive_cli, hybrid_cli])
def test_research_single_symbol_clis_default_to_shared_universe(
    module, monkeypatch, capsys
):
    monkeypatch.setattr("sys.argv", ["prog", "--symbol", "AAPL"])
    with pytest.raises(SystemExit) as exc:
        module.main()
    assert exc.value.code == 2
    assert "not in shared universe" in capsys.readouterr().err


@pytest.mark.parametrize("module", [adaptive_cli, hybrid_cli])
def test_research_single_symbol_clis_validate_against_shared_universe(
    module, monkeypatch, capsys
):
    monkeypatch.setattr(
        "sys.argv",
        ["prog", "--universe", "ETF_universe", "--symbol", "AAPL"],
    )
    with pytest.raises(SystemExit) as exc:
        module.main()
    assert exc.value.code == 2
    assert "not in shared universe" in capsys.readouterr().err
