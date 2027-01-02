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


def test_decision_0016_records_registry_cleanup_and_tecl_tqqq_registration():
    decision = ROOT / "docs" / "decisions" / "0016-cleanup-and-register-tecl-tqqq-two-tranche.md"
    assert decision.is_file()
    decision_text = " ".join(_read(decision).split())
    for marker in (
        "Clear the existing registered pipeline records and registered strategy-family entries",
        "two_tranche_adjustable_stop",
        "TECL",
        "TQQQ",
        "Tranche A",
        "Tranche B",
        "trailing stop",
        "strategy_1",
        "adaptive_trading",
        "hybrid_sma_rsi",
        "mtf_rsi_pullback",
        "buy_with_stop_loss",
        "trend_momentum",
        "machine_learning",
        "No broker, order, execution, data-download or MySQL behavior changed",
    ):
        assert marker in decision_text, marker
    assert "0016-cleanup-and-register-tecl-tqqq-two-tranche.md" in _read(
        ROOT / "docs" / "index.md"
    )


def test_decision_0017_records_expected_shortfall_and_fixed_drawdown():
    decision = ROOT / "docs" / "decisions" / "0017-expected-shortfall-risk-limit-and-fixed-drawdown.md"
    assert decision.is_file()
    decision_text = " ".join(_read(decision).split())
    for marker in (
        "99% one-day historical expected shortfall",
        "CVaR / conditional VaR",
        "504 trading days",
        "fixed at Gate 1",
        "TECL $50,000",
        "TQQQ $50,000",
        "20% of allocated sleeve capital",
        "$10,000 per",
        "daily_var",
        "measure",
        "expected_shortfall",
        "capital_sleeves",
        "max_drawdown",
        "No broker, order, execution, data-download or MySQL behavior changed",
    ):
        assert marker in decision_text, marker
    assert "0017-expected-shortfall-risk-limit-and-fixed-drawdown.md" in _read(
        ROOT / "docs" / "index.md"
    )


def test_decision_0019_records_vwma_breakdown_family_and_monitor():
    decision = ROOT / "docs" / "decisions" / "0019-register-vwma-volume-breakdown-family-and-pipeline.md"
    assert decision.is_file()
    decision_text = " ".join(_read(decision).split())
    for marker in (
        "vwma_volume_breakdown",
        "strategy family **#3**",
        "read-only exit-alert overlay",
        "time-of-day-normalized volume",
        "closing-auction/15:45 ET bar excluded",
        "Tier 1 `HOLD`",
        "Tier 2 `WATCH_TIGHTEN_STOP`",
        "Tier 3 `EXIT_ALERT`",
        "No entry rule is invented",
        "Strategy #1 `two_tranche_adjustable_stop`",
        "No broker, order, execution, data-download or MySQL behavior",
    ):
        assert marker in decision_text, marker
    assert "0019-register-vwma-volume-breakdown-family-and-pipeline.md" in _read(
        ROOT / "docs" / "index.md"
    )


def test_decision_0020_records_session_vwap_and_expma_update():
    decision = ROOT / "docs" / "decisions" / "0020-update-vwma-monitor-with-session-vwap-and-expma.md"
    assert decision.is_file()
    decision_text = " ".join(_read(decision).split())
    for marker in (
        "Session VWAP",
        "typical price `(high + low + close) / 3`",
        "09:30 ET",
        "EXPMA / EMA(5, 10, 20)",
        "Tier 0 default: `HOLD`",
        "Tier 1 early warning",
        "Tier 2 confirmed breakdown",
        "WATCH_TIGHTEN_STOP",
        "EXIT_ALERT",
        "VWMA10 - VWMA5 >= 0.25% * close",
        "time-of-day volume ratio `>= 1.3x`",
        "Strategy #1 `two_tranche_adjustable_stop` is unchanged",
        "No broker, order, execution, data-download or MySQL behavior changed",
    ):
        assert marker in decision_text, marker
    assert "0020-update-vwma-monitor-with-session-vwap-and-expma.md" in _read(
        ROOT / "docs" / "index.md"
    )


def test_decision_0021_records_kdj_filter_update():
    decision = ROOT / "docs" / "decisions" / "0021-add-kdj-filter-to-vwma-monitor.md"
    assert decision.is_file()
    decision_text = " ".join(_read(decision).split())
    for marker in (
        "KDJ(9,3,3)",
        "alpha = 1/3",
        "TIER_1_WATCH_TIGHTEN_STOP",
        "TIER_1_OVERBOUGHT_TRIM_ALERT",
        "OVERSOLD_HOLD_WATCH_BOUNCE",
        "TIER_2_CONFIRMED_EXIT_ALERT",
        "J > 80",
        "J < 0",
        "K < 20",
        "KDJ death cross",
        "Strategy #1 `two_tranche_adjustable_stop` is unchanged",
        "No broker, order, execution, data-download or MySQL behavior changed",
    ):
        assert marker in decision_text, marker
    assert "0021-add-kdj-filter-to-vwma-monitor.md" in _read(
        ROOT / "docs" / "index.md"
    )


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
        "Stage 5 — Live Production Monitoring",
    ):
        assert stage in gates
    assert gates.index("Stage 1 — Research") < gates.index("Stage 2 — Historical Backtest")
    assert gates.index("Stage 2 — Historical Backtest") < gates.index("Stage 3 — Forward Paper Trading")
    assert gates.index("Stage 3 — Forward Paper Trading") < gates.index("Stage 4 — Live Small-Capital Incubation")
    assert gates.index("Stage 4 — Live Small-Capital Incubation") < gates.index("Stage 5 — Live Production Monitoring")
    assert "research → backtest → paper → live → live_production" in gates


def test_governance_requires_measurement_and_gate_at_each_stage():
    gates = _read(GOVERNANCE / "validation-gates.md")
    for gate in ("Gate 1", "Gate 2", "Gate 3", "Gate 4", "Gate 5"):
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


def test_governance_requires_trial_accounting_leverage_stress_and_kill_switch():
    gates = " ".join(_read(GOVERNANCE / "validation-gates.md").split())
    policy = " ".join(_read(GOVERNANCE / "README.md").split())
    pipelines = " ".join(_read(GOVERNANCE / "pipelines.md").split())
    for marker in (
        "Multiple-testing and trial accounting",
        "Deflated Sharpe",
        "pre_registered_trials",
        "actual_trials",
        "Leveraged, inverse and high-volatility instruments",
        "2020_covid_crash",
        "2022_bear",
        "overnight gap",
        "ex-distribution",
        "volatility decay",
        "kill switch",
        "scale down → Gate 4 small-capital incubation → Gate 3 paper",
        "alpha-decay trigger",
        "Slippage Drift",
        "continuing production-monitoring gate",
    ):
        assert marker in gates, marker
    for marker in (
        "live_production",
        "Gate 5",
        "2020 COVID crash",
        "2022 bear stress",
        "multiple-testing",
        "kill switch",
        "scale down → Gate 4 incubation → Gate 3 paper",
    ):
        assert marker in policy, marker
    for marker in (
        "live_production",
        "instrument_risk_profile",
        "trial_accounting",
        "live_monitoring",
        "2020_covid_crash",
        "2022_bear",
        "auto_rebalance",
    ):
        assert marker in pipelines, marker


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


def test_quantitative_researcher_checklist_is_quant_only_and_linked():
    checklist_path = GOVERNANCE / "quant-researcher-checklist.md"
    assert checklist_path.is_file()
    checklist = _read(checklist_path)
    checklist_flat = " ".join(checklist.split())
    for stage in (
        "Stage 1 — Factor identification and data hygiene",
        "Stage 2 — Single-factor efficacy",
        "Stage 3 — Factor selection",
        "Stage 4 — Portfolio simulation",
        "Stage 5 — Performance attribution",
    ):
        assert stage in checklist
    for marker in (
        "quantitative researcher / strategist work only",
        "not** the macro/discretionary",
        "Mean Rank IC",
        "ICIR",
        "Newey–West",
        "collinearity",
        "quantile",
        "Marginal contribution to risk",
        "Alpaca paper",
        "not automatic pass/fail gates",
        "calibration_fit",
        "validation_selection",
        "out_of_sample_final",
        "not_applicable",
        "IBKR",
    ):
        assert marker in checklist_flat
    assert not any(
        banned in checklist
        for banned in (
            "ALPACA_ALLOW_LIVE=I_UNDERSTAND_LIVE_TRADING \"",
        )
    )

    for rel in (
        "governance/README.md",
        "governance/validation-gates.md",
        "governance/strategy-universe.md",
        "research/README.md",
        "AGENTS.md",
        "README.md",
        "docs/index.md",
        "docs/strategies.md",
        "docs/backtest-evidence.md",
        "docs/runbook.md",
    ):
        text = _read(ROOT / rel)
        assert "quant-researcher-checklist.md" in text, rel

    decision = ROOT / "docs" / "decisions" / "0013-quant-researcher-checklist.md"
    assert decision.is_file()
    assert "Quantitative researcher checklist" in _read(decision) or "Quantitative Researcher Checklist" in _read(decision)
    assert "0013-quant-researcher-checklist.md" in _read(ROOT / "docs" / "index.md")
    agents_flat = " ".join(_read(ROOT / "AGENTS.md").split()).lower()
    assert "not macro/discretionary" in agents_flat


def test_governance_explains_financial_vs_nonfinancial_validation_and_industry_gate_difference():
    gates = " ".join(_read(GOVERNANCE / "validation-gates.md").split())
    data_policy = " ".join(_read(GOVERNANCE / "data-policy.md").split())
    policy = " ".join(_read(GOVERNANCE / "README.md").split())
    root_readme = " ".join(_read(ROOT / "README.md").split())
    evidence = " ".join(_read(ROOT / "docs" / "backtest-evidence.md").split())
    data_guide = " ".join(_read(ROOT / "docs" / "data.md").split())
    agents = " ".join(_read(ROOT / "AGENTS.md").split())

    for marker in (
        "Why financial validation differs from non-financial data and industry backtest gates",
        "image data or social-media text data",
        "non-stationary realized path",
        "serially dependent",
        "adaptive",
        "low signal-to-noise",
        "Random splits leak",
        "Chronological splits with purge/embargo",
        "generic industry backtest gates",
        "single-use OOS",
        "alpha decay",
        "not a permanent certificate",
    ):
        assert marker in gates, marker
    for marker in (
        "non-financial data such as",
        "image data or social-media text data",
        "non-stationary",
        "serially dependent",
        "random split leaks",
        "chronological splits",
        "single-use frozen OOS",
        "industry backtest gates",
    ):
        assert marker in data_policy, marker
    for marker in (
        "non-stationary",
        "image or social-media text datasets",
        "Random splits leak",
        "chronological splits with purge/embargo",
        "generic industry backtests",
        "multiple-testing",
        "single-use OOS",
    ):
        assert marker in policy, marker
    for marker in (
        "non-stationary",
        "image/text",
        "random splits",
        "chronological splits with purge/embargo",
        "multiple-testing",
    ):
        assert marker in root_readme, marker
    for marker in (
        "Why our backtest gates differ from generic industry backtests",
        "image data or social-media text data",
        "non-stationary",
        "random shuffle",
        "multiple-testing",
        "single-use OOS",
        "not a permanent certificate",
    ):
        assert marker in evidence, marker
    assert "non-stationary" in data_guide
    assert "random splits leak" in data_guide
    assert "non-stationary, serially" in agents
    assert "generic industry backtest" in agents


def test_decision_0015_records_financial_vs_nonfinancial_validation_rationale():
    decision = ROOT / "docs" / "decisions" / "0015-financial-validation-vs-nonfinancial-and-industry-backtests.md"
    assert decision.is_file()
    decision_text = " ".join(_read(decision).split())
    for marker in (
        "image data or social-media text data",
        "non-stationary",
        "serially dependent",
        "adaptive",
        "Random train/validation/test splits",
        "chronological splits",
        "purge/embargo",
        "generic industry backtest",
        "single-use OOS",
        "multiple-testing",
        "alpha decays",
        "No broker, execution, data-download or MySQL behavior changed",
    ):
        assert marker in decision_text, marker
    assert "0015-financial-validation-vs-nonfinancial-and-industry-backtests.md" in _read(
        ROOT / "docs" / "index.md"
    )


def test_decision_0014_records_gate5_leverage_and_trial_accounting():
    decision = ROOT / "docs" / "decisions" / "0014-gate-5-production-monitoring-leverage-and-trial-accounting.md"
    assert decision.is_file()
    decision_text = _read(decision)
    for marker in (
        "Gate 5",
        "live_production",
        "instrument_risk_profile",
        "trial_accounting",
        "live_monitoring",
        "auto_rebalance",
        "schema version 3 to **version",
    ):
        assert marker in decision_text
    assert "0014-gate-5-production-monitoring-leverage-and-trial-accounting.md" in _read(ROOT / "docs" / "index.md")


def test_agents_md_tailored_to_layout_environment_and_style():
    agents = _read(ROOT / "AGENTS.md")
    for marker in (
        "## Layout",
        "## Environment and commands",
        "## Coding style conventions",
        ".venv/",
        "requirements.txt",
        "pyproject.toml",
        "no poetry/uv lockfiles",
        "python -m pytest -q",
        "python -m governance.data_policy validate",
        "from __future__ import annotations",
        "snake_case",
        "PascalCase",
        "No formatter or linter",
        "tests/test_*.py",
    ):
        assert marker in agents
