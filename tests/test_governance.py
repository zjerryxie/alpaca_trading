"""Top-level governance policy and stage-gate contract tests."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOVERNANCE = ROOT / "governance"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_governance_docs_exist_in_top_level_folder():
    assert (GOVERNANCE / "README.md").is_file()
    assert (GOVERNANCE / "validation-gates.md").is_file()


def test_governance_defines_strict_stage_order():
    policy = _read(GOVERNANCE / "README.md")
    gates = _read(GOVERNANCE / "validation-gates.md")
    assert "research → backtest → paper → live" in policy
    assert "run the stages strictly in sequence" in gates
    assert "Never start a" in gates
    for stage in (
        "Stage 1 — Research",
        "Stage 2 — Historical Backtest",
        "Stage 3 — Forward Paper Trading",
        "Stage 4 — Live Small-Capital Incubation",
    ):
        assert stage in gates
    assert gates.index("Stage 1 — Research") < gates.index("Stage 2 — Historical Backtest")
    assert gates.index("Stage 2 — Historical Backtest") < gates.index("Stage 3 — Forward Paper Trading")
    assert gates.index("Stage 3 — Forward Paper Trading") < gates.index("Stage 4 — Live Small-Capital Incubation")


def test_governance_requires_measurement_and_gate_at_each_stage():
    gates = _read(GOVERNANCE / "validation-gates.md")
    for gate in ("Gate 1", "Gate 2", "Gate 3", "Gate 4"):
        assert gate in gates
    for marker in (
        "Sharpe Ratio",
        "Max Drawdown (MDD)",
        "Profit Factor",
        "Execution Parity",
        "System Uptime",
        "> 1.5",
        "< 15%–20%",
        "> 90%",
        "99.9%",
        "4–8 weeks",
        "100+ trades",
        "4+ weeks",
        "> 1.3",
    ):
        assert marker in gates


def test_governance_preserves_safety_invariants():
    policy = _read(GOVERNANCE / "README.md")
    gates = _read(GOVERNANCE / "validation-gates.md")
    assert "ALPACA_PAPER=false" in policy
    assert "ALPACA_ALLOW_LIVE=I_UNDERSTAND_LIVE_TRADING" in policy
    assert "No market orders" in policy
    assert "fail" in policy and "closed" in policy
    assert "Research is staging only" in policy
    assert "explicit governance/decision record" in gates
    assert "No market orders" in gates


def test_governance_is_linked_from_entry_docs():
    readme = _read(ROOT / "README.md")
    agents = _read(ROOT / "AGENTS.md")
    index = _read(ROOT / "docs" / "index.md")
    architecture = _read(ROOT / "docs" / "architecture.md")
    runbook = _read(ROOT / "docs" / "runbook.md")
    assert "governance/README.md" in readme
    assert "governance/validation-gates.md" in readme
    assert "governance/" in agents
    assert "research → backtest → paper → live" in agents
    assert "governance/README.md" in index
    assert "governance/validation-gates.md" in index
    assert "governance/" in architecture
    assert "governance/validation-gates.md" in runbook
    assert "research → backtest → paper → live" in runbook
