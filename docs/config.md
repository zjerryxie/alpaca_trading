# Config

Status: canonical  
Last reviewed: 2026-12-25  
Source files: `core/config.py`, `backtest/cli.py`, `paper_trading/cli.py`, `.gitignore`, `.clineignore`

## Summary

All account-level settings come from environment variables, normally loaded
from a gitignored `.env`. `core/config.py` contains no credentials. `TradingConfig`
is frozen, and `settings` is the module-level instance used across the project.

There is no tracked `.env.example` in the current working tree. Create `.env`
locally with your own paper keys; never commit it.

## Environment variables

| Variable | Default | Meaning |
|---|---:|---|
| `ALPACA_API_KEY` | `""` | Alpaca API key; required by `validate()` |
| `ALPACA_SECRET_KEY` | `""` | Alpaca secret key; required by `validate()` |
| `ALPACA_PAPER` | `true` | Paper mode unless explicitly set to `false` |
| `ALPACA_ALLOW_LIVE` | `""` | Must equal `I_UNDERSTAND_LIVE_TRADING` for live |
| `MAX_ORDER_DOLLAR_VALUE` | `5000.0` | Per-order cap, checked before submission |
| `MAX_POSITION_DOLLAR_VALUE` | `15000.0` | Per-symbol position cap, checked on buys |
| `LIMIT_OFFSET_BPS` | `5.0` | Marketable-limit offset from last trade |
| `CLIENT_ORDER_ID_PREFIX` | `alpaca` | Prefix for generated order IDs |
| `ORDER_JOURNAL_PATH` | `logs/orders.jsonl` | Append-only journal location |
| `BENCHMARK_SYMBOL` | `SPY` | Default benchmark |
| `CASH_BUFFER_WEIGHT` | `0.05` | Portfolio cash buffer |
| `OOS_SPLIT_RATIO` | `0.3` | Out-of-sample fraction |

## Validation rules

`TradingConfig.validate()` raises when:

- API key or secret key is missing;
- dollar caps are not positive;
- `limit_offset_bps` is negative;
- `cash_buffer_weight` is outside `[0, 1)`;
- `oos_split_ratio` is outside `(0, 1)`;
- journal path is empty;
- paper is false without the exact live phrase.

`is_live_allowed()` is true only when:

```python
(not settings.paper) and settings.allow_live == "I_UNDERSTAND_LIVE_TRADING"
```

## Paper/live gate

Paper is the default. Live requires **both**:

```bash
ALPACA_PAPER=false
ALPACA_ALLOW_LIVE=I_UNDERSTAND_LIVE_TRADING
```

The gate exists in both `config.validate()` and
`paper_trading.execution.broker.AlpacaBroker._assert_paper_gate()`. The second check is
defence in depth: a misconfigured process cannot silently route real money.

## Loading behavior

`core/config.py` calls `load_dotenv()` at import time. If `python-dotenv` is absent,
a no-op fallback is used. A `PermissionError` from `load_dotenv()` is tolerated
so tests and restricted environments can still import the module.

`paper_trading/cli.py` calls `settings.validate()` at startup, so paper commands
require valid credentials. `backtest/cli.py` does not validate credentials up
front: cached or injected data can run without keys; fetching missing data or
constructing the paper broker validates config and requires `.env`.

## Secret hygiene

- Credentials live only in `.env`.
- `.env`, `.env.*`, `*.pem`, `*.key`, `secrets/`, logs and market-data caches are
  ignored. See `.gitignore` and `.clineignore`.
- Do not put API keys, secret keys, account numbers or client identifiers in
  docs, tests, fixtures or commits.
- The profile-local journal and cache are ignored via `research/**/logs/` and
  `research/**/data/*.parquet` patterns.

## Related

- [Execution safety](execution-safety.md)
- [Order journal and reconciliation](order-journal.md)
- [Runbook](runbook.md)
- [Decision: paper-first](decisions/0001-paper-first.md)
