"""Report artifacts and block CLI tests (no network)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from types import SimpleNamespace

import pytest

import backtest.cli as backtest_cli
import paper_trading.cli as paper_cli
from core.reporting import RunOutput, write_report
from core.strategy_1_config import Strategy1Config
from paper_trading.runner import run_strategy1_paper


def test_write_report_creates_markdown_and_json_sidecar(tmp_path):
    when = datetime(2026, 12, 25, 12, 34, 56, tzinfo=timezone.utc)
    output = RunOutput(
        title="Backtest — Demo",
        body="Return: +1.23%",
        payload={"mode": "demo", "return_pct": 1.23},
    )
    artifact = write_report(
        "backtest", "demo strategy", output, report_dir=tmp_path, generated_at=when
    )

    assert artifact.markdown_path.parent == tmp_path / "backtest"
    assert artifact.markdown_path.name == "20261225T123456000000Z_demo-strategy.md"
    assert artifact.json_path == artifact.markdown_path.with_suffix(".json")
    assert artifact.markdown_path.exists()
    assert artifact.json_path.exists()

    markdown = artifact.markdown_path.read_text()
    assert "# Backtest — Demo" in markdown
    assert "Return: +1.23%" in markdown
    assert "`backtest`" in markdown

    payload = json.loads(artifact.json_path.read_text())
    assert payload["kind"] == "backtest"
    assert payload["name"] == "demo strategy"
    assert payload["generated_at"] == "2026-12-25T12:34:56+00:00"
    assert payload["payload"] == {"mode": "demo", "return_pct": 1.23}


def test_backtest_cli_writes_report_and_no_report_suppresses_it(tmp_path, monkeypatch, capsys):
    output = RunOutput(
        title="Backtest — SMA",
        body="SMA body",
        payload={"mode": "sma", "symbols": ["AAPL"]},
    )
    calls = []

    def fake_run_sma(symbols, fast, slow, benchmark):
        calls.append((symbols, fast, slow, benchmark))
        return output

    monkeypatch.setattr(backtest_cli, "run_sma_backtest", fake_run_sma)

    backtest_cli.main(
        ["--mode", "sma", "--symbols", "aapl", "--report-dir", str(tmp_path)]
    )
    assert calls == [(["AAPL"], 20, 50, "SPY")]
    md_files = list((tmp_path / "backtest").glob("*.md"))
    json_files = list((tmp_path / "backtest").glob("*.json"))
    assert len(md_files) == 1
    assert len(json_files) == 1
    assert "SMA body" in md_files[0].read_text()
    assert "Report written:" in capsys.readouterr().out

    no_report_dir = tmp_path / "suppressed"
    backtest_cli.main(
        [
            "--mode",
            "sma",
            "--symbols",
            "aapl",
            "--report-dir",
            str(no_report_dir),
            "--no-report",
        ]
    )
    assert not no_report_dir.exists()


def test_backtest_cli_maps_strategy1_modes_and_use_cache(tmp_path, monkeypatch):
    captured = []

    def fake_workflow(cfg, mode, *, use_cache=False):
        captured.append((cfg, mode, use_cache))
        return RunOutput("Validation", "ok", {"mode": mode})

    monkeypatch.setattr(backtest_cli, "run_strategy1_workflow", fake_workflow)

    backtest_cli.main(
        [
            "--mode",
            "strategy1-validate",
            "--symbol",
            "xlk",
            "--folds",
            "3",
            "--use-cache",
            "--report-dir",
            str(tmp_path),
        ]
    )
    cfg, mode, use_cache = captured[0]
    assert isinstance(cfg, Strategy1Config)
    assert cfg.symbol == "XLK"
    assert cfg.walk_forward_folds == 3
    assert mode == "validate"
    assert use_cache is True
    assert list((tmp_path / "backtest").glob("*.md"))


def test_paper_cli_writes_report_and_validates_credentials(tmp_path, monkeypatch):
    validated = []
    fake_settings = SimpleNamespace(
        benchmark_symbol="SPY",
        oos_split_ratio=0.3,
        validate=lambda: validated.append(True),
    )
    monkeypatch.setattr(paper_cli, "settings", fake_settings)
    captured = []

    def fake_run_strategy1_paper(cfg, *, order_dollars=None, use_cache=False):
        captured.append((cfg, order_dollars, use_cache))
        return RunOutput(
            title="Paper Trading — strategy_1 XLK",
            body="Paper body",
            payload={"mode": "strategy_1", "symbol": cfg.symbol},
        )

    monkeypatch.setattr(paper_cli, "run_strategy1_paper", fake_run_strategy1_paper)

    paper_cli.main(
        [
            "--strategy",
            "strategy_1",
            "--symbol",
            "XLK",
            "--dollars",
            "250",
            "--use-cache",
            "--report-dir",
            str(tmp_path),
        ]
    )
    assert validated == [True]
    cfg, dollars, use_cache = captured[0]
    assert cfg.symbol == "XLK"
    assert cfg.max_order_dollar_value == 250
    assert dollars == 250
    assert use_cache is True
    reports = list((tmp_path / "paper_trading").glob("*.md"))
    sidecars = list((tmp_path / "paper_trading").glob("*.json"))
    assert len(reports) == 1
    assert len(sidecars) == 1
    assert "Paper body" in reports[0].read_text()
    assert '"kind": "paper_trading"' in sidecars[0].read_text()


def test_paper_strategy1_runner_reconciles_after_execution():
    calls = {}

    class FakeBroker:
        def __init__(self):
            self.reconcile_count = 0

        def reconcile(self):
            self.reconcile_count += 1
            return {"updated": [{"client_order_id": "abc"}], "partial_fills": []}

    class FakeExecutor:
        def __init__(self):
            self.broker = FakeBroker()

        def run(self, *, order_dollars=None, use_cache=False):
            calls["order_dollars"] = order_dollars
            calls["use_cache"] = use_cache
            return SimpleNamespace(
                symbol="XLK",
                action="hold",
                reason="Target is LONG and position already held.",
                target_pos=1,
                latest_close=123.45,
                order_result=None,
            )

    executor = FakeExecutor()
    cfg = Strategy1Config(symbol="XLK")
    output = run_strategy1_paper(
        cfg, order_dollars=500, use_cache=True, executor=executor
    )

    assert calls == {"order_dollars": 500, "use_cache": True}
    assert executor.broker.reconcile_count == 1
    assert output.payload["reconciliation"]["updated"][0]["client_order_id"] == "abc"
    assert "reconciliation: updated=1" in output.body


@pytest.mark.parametrize(
    "cli_mode,expected_workflow_mode",
    [
        ("strategy1", "backtest"),
        ("strategy1-evidence", "evidence"),
        ("strategy1-validate", "validate"),
        ("strategy1-research", "research"),
    ],
)
def test_backtest_cli_maps_every_strategy1_mode(
    cli_mode, expected_workflow_mode, tmp_path, monkeypatch
):
    captured = []

    def fake_workflow(cfg, mode, *, use_cache=False):
        captured.append((mode, use_cache))
        return RunOutput("Strategy 1", "ok", {"mode": mode})

    monkeypatch.setattr(backtest_cli, "run_strategy1_workflow", fake_workflow)
    backtest_cli.main(
        ["--mode", cli_mode, "--symbol", "XLK", "--use-cache", "--report-dir", str(tmp_path)]
    )
    assert captured == [(expected_workflow_mode, True)]


def test_paper_cli_sma_mode_defaults_and_report(tmp_path, monkeypatch):
    fake_settings = SimpleNamespace(
        benchmark_symbol="SPY",
        oos_split_ratio=0.3,
        validate=lambda: None,
    )
    monkeypatch.setattr(paper_cli, "settings", fake_settings)
    captured = []

    def fake_run_sma_paper(symbols, fast, slow, order_dollars, compare_ibkr=None):
        captured.append((symbols, fast, slow, order_dollars, compare_ibkr))
        return RunOutput("Paper Trading — SMA", "SMA paper body", {"mode": "sma"})

    monkeypatch.setattr(paper_cli, "run_sma_paper", fake_run_sma_paper)
    paper_cli.main(
        [
            "--strategy",
            "sma",
            "--symbols",
            "aapl",
            "msft",
            "--dollars",
            "500",
            "--compare-ibkr",
            "fills.csv",
            "--report-dir",
            str(tmp_path),
        ]
    )
    assert captured == [(["AAPL", "MSFT"], 20, 50, 500.0, "fills.csv")]
    assert list((tmp_path / "paper_trading").glob("*.md"))
