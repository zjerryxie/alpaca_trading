# Troubleshooting

Status: canonical  
Last reviewed: 2027-01-01  
Source files: `core/config.py`, `core/data.py`, `paper_trading/execution/broker.py`, `research/strategies/mtf_rsi_pullback/`, `integrations/`

## Missing credentials

Symptom:

```text
Missing ALPACA_API_KEY or ALPACA_SECRET_KEY in .env
```

Cause: `settings.validate()` requires both keys, even for cached backtests.

Fix: create a local `.env` with paper keys. Do not commit it. See [Config](config.md).

## Live trading locked

Symptom:

```text
Live trading is locked
Adapter safety gate: refusing to trade
```

Cause: `ALPACA_PAPER=false` without the exact live phrase, or a stale environment.

Fix for normal work: keep `ALPACA_PAPER=true`. Do not set the live phrase unless
you deliberately intend live trading and have completed the live conversion
work.

## No market data returned

Possible causes:

- symbol not available on the selected feed,
- wrong feed subscription (SIP vs IEX),
- request window too short or malformed,
- Alpaca API error.

Check `inspect_4h_alignment()` and the profile `check-alignment` mode. For root
data, remember the 16-minute IEX holdback.

## Insufficient bars

Symptom:

```text
Need at least N bars
```

Causes:

- SMA crossover needs `slow_window + 1` bars,
- profile daily trend needs `daily_sma_window` daily bars,
- profile 4H evaluation needs `max(rsi_period, atr_period) + 2` bars.

Fix: extend lookback or use a smaller window. Do not tune windows on the same
window used to report performance.

## Unsupported timeframe or feed

Root supports `1Min`, `5Min`, `15Min`, `1Hour`, `1Day`.  
Profile adds `4Hour`, and feeds are `sip`, `iex`, `delayed_sip`.

Fix: use a supported value. See [Data](data.md).

## Benchmark unavailable

Symptom:

```text
(benchmark SPY unavailable: ...)
```

The benchmark is best-effort. The backtest can still run, but the result lacks a
benchmark and is weaker evidence. Fix the benchmark fetch or cache before
reporting the result as evidence.

## Incomplete 4-hour bar

Symptom: a profile scan reports excluded forming bars.

Cause: Alpaca 4H timestamps are bar starts; the last bar may still be forming.

Fix: keep `drop_incomplete_bar=true` and use `check-alignment`. Do not scan on a
forming bar.

## Bracket order deferred

Symptom:

```text
Market closed: bracket orders require regular hours
```

Cause: profile `regular_hours_only_brackets=true` and the market clock is closed.

Fix: rerun during regular hours or accept the deferral. Do not bypass the guard
to place brackets outside regular hours.

## Risk block

Symptom:

```text
Risk Block: ... exceeds MAX_ORDER_DOLLAR_VALUE
Risk Block: Projected position ... exceeds MAX_POSITION_DOLLAR_VALUE
```

Cause: cap would be breached. This is correct fail-closed behavior.

Fix: reduce size. Do not truncate silently in the adapter. Note that caps are
checked against `limit_price * qty`, not expected fill price.

## Duplicate order replay

Symptom: an order result has `idempotent_replay=True`.

Cause: an existing Alpaca order was found for that `client_order_id`.

Meaning: this is intentional, not a duplicate submission. Root-generated IDs are
unique unless the caller supplies an explicit ID; the MTF profile uses a
deterministic bar-based ID.

## Partial fills

Symptom: reconciliation reports partial fills.

Cause: Alpaca reports `0 < filled_qty < qty`.

Action: inspect the journal row and broker state. Do not assume the full order
filled. Holds and rebalances should reconcile before acting again.

## Stale cache

Symptom: backtest/scan results do not match current market history.

Cause: `--use-cache` or an old Parquet file.

Fix: rerun without `--use-cache`; paper mode already refreshes bars. Delete the
stale cache only when intentionally refetching.

## PDF not searchable

The architecture PDF is a source artifact. Convert important sections into
Markdown in this knowledge base so AI tools can search and cite them.

## MySQL or SSH tunnel failure

Symptom: `python -m integrations.cli check` reports SSH failed, a MySQL
connection timeout, or `No PythonAnywhere SSH password`.

Causes and fixes:

- Direct TCP to the MySQL host is blocked; keep `MYSQL_USE_SSH_TUNNEL=true` and
  use `integrations.mysql_store.connection()`. Do not point local tools directly
  at the MySQL port.
- Check that `PA_PASS_FILE` (default `~/VC-Project/.pa_pass`) exists and is
  readable, or set `PA_SSH_PASSWORD` in local `.env` only.
- Verify host/user/path env overrides (`PA_SSH_*`, `WEB_APP_ROOT`). MySQL and web
  credentials are resolved at runtime from the server's `private/db_uri.txt`
  and `private/console_auth.txt`; never paste or print those files.
- Network hiccups or worker reloads can time out once; rerun `check` before
  changing configuration.

## Web page returns 401 or 303

- `/alpaca/index` redirects anonymous requests to the console login (303);
  JSON endpoints (`/alpaca/data`, `/alpaca/health`) return 401 without auth.
  This is expected security gating.
- Use the console session in a browser or HTTP Basic Auth resolved by
  `integrations.config.resolve_web_auth()` for scripts. `/alpaca/push` accepts
  Basic Auth only and requires POST with `schema_version == 1`.

## Web page returns 500 after deploy

- A web2py `.py` change needs a graceful worker reload. `integrations.publish.deploy_webapp()`
  touches `WEB_WSGI_FILE`; if done manually, touch
  `/var/www/www_redwood-capital_net_wsgi.py` and wait a few seconds. `verify_web`
  retries transient reload timeouts.
- Inspect the newest ticket under
  `/home/zxie24/web2py/applications/redwood/errors/` over SSH. Tickets are
  pickled; use `strings` or a short remote Python script to read the traceback.
- Template error `invalid syntax. Perhaps you forgot a comma?`: a dict literal
  was placed directly against a web2py closing tag (`or {}}}`). Use
  `or dict()` or add a space before `}}`; the parser closes the tag at the first
  `}}`.

## DAL object has no attribute alpaca_* / Table already exists

- `integrations/webapp/models/zz_alpaca_db.py` must use `migrate=False` because
  `integrations/mysql_store.py` creates the tables with raw DDL. If the model
  tries to migrate, Pydal raises `Table 'alpaca_*' already exists` and the
  guarded model leaves tables undefined.
- Run `python -m integrations.cli sync` to create/populate tables, then deploy
  the current model (`python -m integrations.cli deploy`) and run `check`.

## Schema change not visible in MySQL

`CREATE TABLE IF NOT EXISTS` does not alter existing tables. Add an explicit
idempotent migration in `integrations/mysql_store.py` (check
`information_schema.columns`, then `ALTER TABLE` if missing), keep the Pydal
model fields aligned, and redeploy. See
[MySQL and web publishing integration](integrations.md).

## Pipeline validation rejects strategy_families

`python -m governance.pipeline_registry validate` reports a missing, empty,
duplicate or unknown `strategy_families` entry.

- Choose one or more numbered families (currently `#1`, `#2` and `#3`) from
  `governance/strategies/strategy_universe.json`; run
  `python -m governance.strategy_universe list` to see the numbers and IDs, or
  `python -m governance.strategy_universe show '#1'`.
- In the registry, store the stable family ID (not the number); the first entry
  is the primary family and additional entries describe multi-sleeve designs.
  There is no default.
- To use a new family, add it to the strategy universe with owner approval and
  update tests/docs first (see [Strategy universe policy](../governance/strategy-universe.md)).
- Run both `python -m governance.strategy_universe validate` and
  `python -m governance.pipeline_registry validate`.

## Data policy validation fails

`python -m governance.data_policy validate` reports a stage-order, split-order,
assignment or identifier error (schema version 2).

- The required lifecycle is fixed as `collection → cleaning → normalization →
  split → backup → storage` with split partitions `calibration`, `validation`,
  `out_of_sample` and operational partitions `forward_paper`, `live_production`.
- Every partition must have at least one assignment in `assignments`; only
  `out_of_sample` may feed Gate 2 evidence, and its Gate 2 assignment must be
  single-use and require a frozen design.
- Update `governance/data/policy.json` and `governance/data-policy.md` together;
  do not reorder stages/splits or weaken assignment rules to hide a failing
  dataset. See [Decision 0012](decisions/0012-data-usage-assignments.md).
- Inspect items with `python -m governance.data_policy assignments` or
  `python -m governance.data_policy show <stage-split-or-assignment>`.
- Formal work must also record a source manifest, cleaning/normalization logs,
  split manifest, assignment ID/consumption log, backup/restore verification and
  storage target; see [Data policy](../governance/data-policy.md).

## Registry schema version mismatch

The registry now requires schema version 3 (the additive required
`strategy_families` field). Update the file or code expecting version 2; see
[Decision 0010](decisions/0010-strategy-universe.md).

## Related

- [Config](config.md)
- [Data](data.md)
- [Execution safety](execution-safety.md)
- [Order journal and reconciliation](order-journal.md)
- [MySQL and web publishing integration](integrations.md)
- [Data policy](../governance/data-policy.md)
- [Strategy universe policy](../governance/strategy-universe.md)
