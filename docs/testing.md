# Testing

Status: canonical  
Last reviewed: 2026-12-26  
Source files: `pyproject.toml`, `tests/`

## Run

```bash
pytest
```

`pyproject.toml` sets `testpaths = ["tests"]` and `pythonpath = ["."]`, so both
`pytest` and `python -m pytest` work. Tests use fake Alpaca clients and temporary
paths; they should not make network calls or require live credentials.

## Coverage map

| File | What it verifies |
|---|---|
| `test_config.py` | Paper default, live phrase requirement, missing credentials |
| `test_reporting.py` | Markdown + JSON report artifacts, backtest/paper CLI report writing and `--no-report` |
| `test_universes.py` | Shared `core/universes` loader, default `ETF_universe` scope resolution and paper/backtest/research integration |
| `test_governance.py` | Top-level governance policy, stage order, gate metrics and doc links |
| `test_pipeline_registry.py` | Registry schema v4, registration defaults (70/10/20, ±5pp, `ETF_universe`), five-stage ordering including `live_production`/Gate 5, allocation-policy/tolerance validation, approved risk-limit requirements, instrument risk profile, trial accounting/multiple-testing, live monitoring/kill switch, risk-event delivery/review fields, OOS freeze rule and registry CLI |
| `test_strategy.py` | SMA crossover directionality |
| `test_backtest.py` | Signal at close fills at next open; flat without signals |
| `test_evidence.py` | OOS split, slippage sweep, benchmark/excess/beta, fill comparison |
| `test_portfolio.py` | Weights, momentum selection, validation, BIL sweep, order splitting |
| `test_execution.py` | Limit submission, caps, replay, partial fills, journal, adapter gate |
| `test_mtf_rsi_pullback.py` | MTF config, RSI/ATR, bar alignment, SIP request, strategy, backtest, bracket execution |
| `test_strategy_1.py` | Frozen config, next-bar evidence, walk-forward OOS, IS-only research, strategy_1 paper helpers |
| `test_buy_with_stop_loss.py` | Stop-loss config validation, indicator lag/warmup, trailing ratchet, gap/limit/triggered-not-filled fills, 14-day rotation, daily-reset variant, report and CLI dispatch |

## Safety invariants proven in tests

- Live without the exact phrase is refused.
- Empty credentials are refused.
- Marketable limit pricing rounds correctly and rejects invalid inputs.
- Per-order and per-position caps raise before submission.
- Reusing a client order ID replays instead of resubmitting.
- Partial fills are detected by reconciliation.
- Cancel/replace writes journal updates.
- The journal is append-only.
- The adapter gate blocks live.
- MTF brackets defer when the market is closed.
- MTF max concurrent positions and dollar caps fail closed.
- MTF client order IDs are deterministic and within Alpaca's length limit.
- A new gate cannot pass with unapproved risk limits or allocation tolerance.
- Approved risk limits require explicit capital, daily tail-risk (VaR or
  expected shortfall), drawdown and exposure thresholds; expected-shortfall
  measures, capital sleeves and fixed max-drawdown caps are validated.
- OOS validation requires completed calibration with frozen parameters.
- Risk-event records missing alert delivery or manual-review fields are rejected.
- Omitted pipeline allocation, band and universe fields resolve to the registry
  defaults; explicit pipeline values override them.
- Paper/backtest processes with no scope use `ETF_universe`; explicit
  `--symbols` overrides it.

## Change rules

When changing any of these, add or update a test in the same change:

- config defaults or validation,
- report artifact format or CLI report behavior,
- paper/live gate,
- order construction or caps,
- idempotency or reconciliation,
- signal timing / next-bar-open behavior,
- OOS splitting or slippage modeling,
- strategy contracts,
- shared universe loading or CLI scope resolution,
- governance stage order, gate thresholds or required promotion artifacts,
- pipeline registry schema, registration defaults (allocation/band/universe),
  allocation bands, approved risk limits or risk-event delivery/manual-review
  fields.

Do not mock away a safety invariant just to make a test pass. If a fake makes a
guard impossible to exercise, test the guard directly.

## Related

- [Governance policy](../governance/README.md)
- [Validation gates](../governance/validation-gates.md)
- [Architecture](architecture.md)
- [Execution safety](execution-safety.md)
- [Runbook](runbook.md)
