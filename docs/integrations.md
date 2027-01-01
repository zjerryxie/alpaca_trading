# MySQL and web publishing integration

Status: implemented  
Last reviewed: 2026-12-28  
Source files: `integrations/config.py`, `integrations/remote.py`, `integrations/snapshot.py`, `integrations/mysql_store.py`, `integrations/publish.py`, `integrations/cli.py`, `integrations/webapp/`

## Summary

`integrations/` mirrors local research/paper artifacts into MySQL and publishes a
read-only page on the existing Redwood Capital web2py app
(`https://www.redwood-capital.net/alpaca/index`).

This is a **reporting mirror only**:

- It reads local reports, order journals, the governance registry, the shared
  universe file and non-secret configuration defaults.
- It writes rows into `alpaca_*` tables in `zxie24$redwood`.
- It never places, modifies or cancels orders and never contacts a broker.
- It does not change `AlpacaBroker` invariants, strategies or execution paths.
- No credentials are committed. Secrets come from local `.env` and/or the
  server's own `private/` files read over SSH at runtime.

## What gets copied

The local snapshot is built by `integrations/snapshot.py`:

| Source | Destination |
|---|---|
| `reports/paper_trading/*.json` + sibling `.md` | `alpaca_report` |
| `reports/backtest/*.json` + sibling `.md` | `alpaca_report` |
| `logs/**/*.jsonl` order journals | `alpaca_order` |
| `governance/pipelines/registry.json` | `alpaca_pipeline` |
| Full snapshot (summary, universe, environment) | `alpaca_snapshot` (`snapshot_key='latest'`) |

Missing report/log directories are handled gracefully: the snapshot simply has
zero reports or orders, which is the normal state for a paper workspace that has
not submitted orders yet.

### MySQL tables

Created idempotently by `integrations/mysql_store.py` with
`CREATE TABLE IF NOT EXISTS` and mirrored by the web2py model:

- `alpaca_report` — one row per report key with Markdown body and JSON payload
- `alpaca_order` — latest journal state per `client_order_id`
- `alpaca_pipeline` — pipeline status, stage summary and full registry payload
- `alpaca_snapshot` — latest full snapshot JSON

Existing `console_*` tables and the unrelated legacy `zxie24$Trading` database
are not touched.

`CREATE TABLE IF NOT EXISTS` does not alter an existing table. If a mirror table
needs a new column or index, add an explicit idempotent migration in
`integrations/mysql_store.py` (for example, inspect
`information_schema.columns` and run `ALTER TABLE` only when the column is
missing) and keep the Pydal model fields aligned. The web2py model uses
`migrate=False` because the raw DDL owns table creation.

## Credentials and access

Access uses the existing PythonAnywhere account conventions. Credentials are
resolved at runtime in this order:

1. Environment variables (normally loaded from gitignored `.env`).
2. Server private files over SSH:
   - `<app_root>/private/db_uri.txt` for MySQL connection details
   - `<app_root>/private/console_auth.txt` for web Basic Auth (`user:` / `pass:` lines)
3. SSH password from `PA_SSH_PASSWORD` or `PA_PASS_FILE`
   (default `~/VC-Project/.pa_pass`, matching existing deployment tooling).

The database host is not directly reachable from the local machine, so MySQL
writes use an SSH tunnel through `ssh.pythonanywhere.com` (`sshtunnel` +
`PyMySQL`). Set `MYSQL_USE_SSH_TUNNEL=false` only if direct TCP access exists.

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `PA_SSH_HOST` | `ssh.pythonanywhere.com` | PythonAnywhere SSH host |
| `PA_SSH_PORT` | `22` | SSH port |
| `PA_SSH_USER` | `zxie24` | SSH user |
| `PA_SSH_PASSWORD` | `""` | SSH password (prefer `PA_PASS_FILE`) |
| `PA_PASS_FILE` | `~/VC-Project/.pa_pass` | Local file containing the SSH password |
| `WEB_APP_ROOT` | `/home/zxie24/web2py/applications/redwood` | web2py app directory |
| `WEB_WSGI_FILE` | `/var/www/www_redwood-capital_net_wsgi.py` | WSGI entry touched to reload workers |
| `WEB_BASE_URL` | `https://www.redwood-capital.net` | Public base URL |
| `WEB_BASIC_USER` / `WEB_BASIC_PASS` | from server private file | Optional Basic Auth override |
| `WEB_REQUEST_TIMEOUT` | `30` | HTTP timeout in seconds |
| `MYSQL_URI` | from server private file | Optional `mysql://user:pass@host:port/db` override |
| `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_DATABASE` | from server private file | Optional individual overrides |
| `MYSQL_USE_SSH_TUNNEL` | `true` | Tunnel MySQL through SSH |

## Developer and agent access

Use the helpers in `integrations/` rather than hard-coding credentials or
copying server secrets into the repository or terminal output. Activate the
project environment and start with the health check:

```bash
source .venv/bin/activate
python -m integrations.cli check
```

### Using MySQL directly from Python

```python
from integrations.config import IntegrationConfig, resolve_mysql_target
from integrations.mysql_store import connection, load_latest_snapshot, query_summary
from integrations.remote import Remote

cfg = IntegrationConfig.from_env()
with Remote(cfg) as remote:
    target = resolve_mysql_target(cfg, remote)  # contains a password: do not print
    with connection(cfg, target) as conn:
        print(query_summary(conn))
        snapshot = load_latest_snapshot(conn)
        # Parameterised queries are fine:
        # with conn.cursor() as cur:
        #     cur.execute(
        #         "SELECT pipeline_id, lifecycle_status FROM alpaca_pipeline"
        #     )
        #     rows = cur.fetchall()
```

`connection()` opens the SSH tunnel by default; direct TCP to the MySQL host
does not work from the local machine. Use parameterised SQL for any values and
roll back or let `save_snapshot` handle commits when writing.

### Using the web app / publishing

```python
from integrations.config import IntegrationConfig
from integrations.publish import deploy_webapp, push_snapshot, verify_web
from integrations.remote import Remote
from integrations.snapshot import build_snapshot

cfg = IntegrationConfig.from_env()
snapshot = build_snapshot()
with Remote(cfg) as remote:
    deployed = deploy_webapp(cfg, remote)      # backup + upload + WSGI reload
    result = push_snapshot(cfg, snapshot, remote)  # POST /alpaca/push
    verified = verify_web(cfg, remote)
```

For authenticated HTTP reads (for example `/alpaca/data` or `/alpaca/health`),
resolve credentials at runtime with
`integrations.config.resolve_web_auth(cfg, remote)` and pass
`auth=(user, password)` to `requests`. Never print the returned tuple.

### Extending the mirror safely

1. Collect new data in `integrations/snapshot.py` (JSON-serialisable and
   bounded).
2. Add or migrate DDL and upsert logic in `integrations/mysql_store.py`.
3. Mirror new columns in `integrations/webapp/models/zz_alpaca_db.py` with
   `migrate=False`.
4. Update `integrations/webapp/controllers/alpaca.py` (`index`, `data`,
   `health`, `push`) and the view.
5. Add tests in `tests/test_integrations.py`, update this doc, run
   `python -m pytest -q`, then deploy/publish and run `check`.

Web2py template note: the parser closes a `{{...}}` tag at the first `}}`, so
never place a dict literal directly before the closing tag (`or {}}}`). Use
`or dict()` or put a space before `}}`. After uploading `.py` changes the
deploy helper touches the WSGI file; `verify_web` retries briefly while old
workers drain. If the page returns 500, inspect the newest ticket under
`/home/zxie24/web2py/applications/redwood/errors/` over SSH.

## Web routes

Deployed files live under `<app_root>/`:

- `models/zz_alpaca_db.py` — Pydal table definitions using the app's existing
  `db` connection. `migrate=False` because the tables are created by
  `integrations/mysql_store.py`; a model failure is caught so public marketing
  pages stay up.
- `controllers/alpaca.py`:
  - `GET /alpaca/index` — HTML page, console session or HTTP Basic Auth.
  - `GET /alpaca/data` — JSON snapshot/reports/orders/pipelines, session or Basic Auth.
  - `GET /alpaca/health` — JSON DB readiness/counts, session or Basic Auth.
  - `POST /alpaca/push` — machine-to-machine snapshot upsert, **Basic Auth only**.
- `views/alpaca/index.html` — read-only page extending `layout.html` and reusing
  the console nav.

The deploy step idempotently adds an `Alpaca` tab to `views/console/_nav.html`
if the expected anchor is present. Existing files are backed up with a
`.bak-<UTC timestamp>` suffix before overwrite.

Security properties:

- Anonymous requests to `/alpaca/index` redirect to the console login (or get 401
  on JSON endpoints); the page marker is not leaked anonymously.
- `/alpaca/push` requires HTTP Basic Auth over HTTPS and only accepts
  `schema_version == 1` snapshots.
- No endpoint can place orders or contact Alpaca.

## CLI

```bash
# Verify SSH, MySQL, health endpoint and authenticated page gating
python -m integrations.cli check

# Preview or upload web2py files (with backups and WSGI reload)
python -m integrations.cli deploy --dry-run
python -m integrations.cli deploy

# Build a local snapshot and save it directly to MySQL
python -m integrations.cli sync --dry-run
python -m integrations.cli sync

# POST the snapshot to /alpaca/push instead of direct MySQL
python -m integrations.cli push

# Deploy + save to MySQL + verify the live page
python -m integrations.cli publish
python -m integrations.cli publish --skip-deploy
python -m integrations.cli publish --transport http
```

After changing web2py `.py` files on the host, workers are gracefully reloaded
by touching the WSGI file; `verify_web` retries briefly while old workers drain.

## Tests

`tests/test_integrations.py` covers URI/auth parsing, env credential precedence,
snapshot collection/order-journal deduplication, table-column alignment, and
local web2py file compilation/guards. Live deployment and MySQL/web checks are
run through the CLI above.

## Related

- [Config](config.md)
- [Architecture](architecture.md)
- [Order journal and reconciliation](order-journal.md)
- [Execution safety](execution-safety.md)
- [Runbook](runbook.md)
- [Troubleshooting](troubleshooting.md)
- Skill: `.opencode/skills/mysql-web-integration/SKILL.md`
