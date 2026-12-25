# Testing

Status: canonical  
Last reviewed: 2026-12-25  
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
| `test_universes.py` | Shared `core/universes` loader and paper/backtest/research scope integration |
| `test_governance.py` | Top-level governance policy, stage order, gate metrics and doc links |
| `test_strategy.py` | SMA crossover directionality |
| `test_backtest.py` | Signal at close fills at next open; flat without signals |
| `test_evidence.py` | OOS split, slippage sweep, benchmark/excess/beta, fill comparison |
| `test_portfolio.py` | Weights, momentum selection, validation, BIL sweep, order splitting |
| `test_execution.py` | Limit submission, caps, replay, partial fills, journal, adapter gate |
| `test_mtf_rsi_pullback.py` | MTF config, RSI/ATR, bar alignment, SIP request, strategy, backtest, bracket execution |
| `test_strategy_1.py` | Frozen config, next-bar evidence, walk-forward OOS, IS-only research, strategy_1 paper helpers |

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
- governance stage order, gate thresholds or required promotion artifacts.

Do not mock away a safety invariant just to make a test pass. If a fake makes a
guard impossible to exercise, test the guard directly.

## Related

- [Governance policy](../governance/README.md)
- [Validation gates](../governance/validation-gates.md)
- [Architecture](architecture.md)
- [Execution safety](execution-safety.md)
- [Runbook](runbook.md)
