"""Deploy the web2py mirror, save snapshots to MySQL and verify the page."""

from __future__ import annotations

from pathlib import Path
import time
from typing import Any

from . import mysql_store
from .config import (
    IntegrationConfig,
    IntegrationError,
    resolve_mysql_target,
    resolve_web_auth,
)
from .remote import local_webapp_dir

PAGE_MARKER = "Alpaca Paper Trading"
PAGE_PATH = "/alpaca/index"
PUSH_PATH = "/alpaca/push"
NAV_ANCHOR = "('Status','/console/status')]"
NAV_PATCHED = "('Status','/console/status'),('Alpaca','/alpaca/index')]"


def deploy_webapp(
    cfg: IntegrationConfig,
    remote,
    *,
    dry_run: bool = False,
    patch_nav: bool = True,
    reload_webapp: bool = True,
) -> dict[str, Any]:
    """Upload web2py model/controller/view files, backing up old copies."""
    local_dir = local_webapp_dir()
    uploaded: list[dict[str, Any]] = []
    skipped: list[str] = []
    files = sorted(
        path
        for path in local_dir.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    )
    for local_path in files:
        rel = local_path.relative_to(local_dir).as_posix()
        remote_path = f"{cfg.app_root.rstrip('/')}/{rel}"
        if dry_run:
            exists = remote.exists(remote_path)
            uploaded.append(
                {
                    "path": remote_path,
                    "bytes": local_path.stat().st_size,
                    "exists": exists,
                    "dry_run": True,
                }
            )
            continue
        action = remote.write_bytes(
            remote_path, local_path.read_bytes(), backup=True
        )
        uploaded.append(action)

    nav_result: dict[str, Any] | None = None
    if patch_nav:
        nav_path = f"{cfg.app_root.rstrip('/')}/views/console/_nav.html"
        try:
            current = remote.read_text(nav_path)
            if "/alpaca/index" in current:
                nav_result = {"path": nav_path, "status": "already linked"}
            elif NAV_ANCHOR in current:
                patched = current.replace(NAV_ANCHOR, NAV_PATCHED, 1)
                if dry_run:
                    nav_result = {"path": nav_path, "status": "would patch"}
                else:
                    nav_result = remote.write_text(nav_path, patched, backup=True)
                    nav_result["status"] = "patched"
            else:
                nav_result = {
                    "path": nav_path,
                    "status": "anchor not found; left untouched",
                }
        except Exception as exc:  # noqa: BLE001 - nav is optional polish
            nav_result = {"path": nav_path, "status": f"skipped: {exc}"}

    reload_result: dict[str, Any] | None = None
    if reload_webapp and not dry_run and cfg.web_wsgi_file:
        try:
            code, out, err = remote.run(f"touch {cfg.web_wsgi_file}")
            reload_result = {
                "path": cfg.web_wsgi_file,
                "status": "reloaded" if code == 0 else f"touch failed: {err[:160]}",
            }
            if code == 0:
                time.sleep(2.0)
        except Exception as exc:  # noqa: BLE001 - reload is best effort
            reload_result = {"path": cfg.web_wsgi_file, "status": f"skipped: {exc}"}
    return {
        "files": uploaded,
        "nav": nav_result,
        "reload": reload_result,
        "skipped": skipped,
    }


def sync_mysql(cfg: IntegrationConfig, remote, snapshot: dict[str, Any]) -> dict[str, int]:
    """Write a snapshot directly to MySQL (via the SSH tunnel)."""
    target = resolve_mysql_target(cfg, remote)
    with mysql_store.connection(cfg, target) as conn:
        return mysql_store.save_snapshot(conn, snapshot)


def mysql_counts(cfg: IntegrationConfig, remote) -> dict[str, int]:
    target = resolve_mysql_target(cfg, remote)
    with mysql_store.connection(cfg, target) as conn:
        return mysql_store.query_summary(conn)


def push_snapshot(
    cfg: IntegrationConfig, snapshot: dict[str, Any], remote=None
) -> dict[str, Any]:
    """POST the snapshot to the web2py ``/alpaca/push`` endpoint."""
    try:
        import requests
    except ImportError as exc:  # pragma: no cover
        raise IntegrationError("requests is required: pip install requests") from exc
    user, password = resolve_web_auth(cfg, remote)
    url = f"{cfg.web_base_url}{PUSH_PATH}"
    response = requests.post(
        url,
        json=snapshot,
        auth=(user, password),
        timeout=cfg.request_timeout,
        allow_redirects=False,
    )
    if response.status_code != 200:
        raise IntegrationError(
            f"Web push failed HTTP {response.status_code}: {response.text[:300]}"
        )
    try:
        return response.json()
    except ValueError:
        return {"ok": True, "raw": response.text[:300]}


def verify_web(cfg: IntegrationConfig, remote=None) -> dict[str, Any]:
    """Check gating (anonymous redirected/401) and the authenticated page."""
    try:
        import requests
    except ImportError as exc:  # pragma: no cover
        raise IntegrationError("requests is required: pip install requests") from exc
    user, password = resolve_web_auth(cfg, remote)
    url = f"{cfg.web_base_url}{PAGE_PATH}"
    result: dict[str, Any] = {}
    last_error = ""
    # A graceful reload can leave old workers answering briefly; retry a few times.
    for attempt in range(5):
        try:
            anonymous = requests.get(
                url, timeout=cfg.request_timeout, allow_redirects=False
            )
            anon_body = anonymous.text or ""
            leaked = PAGE_MARKER in anon_body and anonymous.status_code == 200
            auth = requests.get(
                url,
                auth=(user, password),
                timeout=cfg.request_timeout,
                allow_redirects=False,
            )
            auth_body = auth.text or ""
            gated = anonymous.status_code in (301, 302, 303, 401) and not leaked
            ok = auth.status_code == 200 and PAGE_MARKER in auth_body
            result = {
                "url": url,
                "anonymous_status": anonymous.status_code,
                "gated": gated,
                "authenticated_status": auth.status_code,
                "marker_found": PAGE_MARKER in auth_body,
                "ok": bool(gated and ok),
                "body_preview": auth_body[:200] if not ok else "",
            }
            last_error = ""
        except requests.RequestException as exc:
            last_error = str(exc)[:200]
            result = {
                "url": url,
                "anonymous_status": None,
                "gated": False,
                "authenticated_status": None,
                "marker_found": False,
                "ok": False,
                "body_preview": "",
                "error": last_error,
            }
        if result["ok"] or attempt == 4:
            break
        time.sleep(2.0)
    if last_error:
        result["error"] = last_error
    return result


def health_web(cfg: IntegrationConfig, remote=None) -> dict[str, Any]:
    try:
        import requests
    except ImportError as exc:  # pragma: no cover
        raise IntegrationError("requests is required: pip install requests") from exc
    user, password = resolve_web_auth(cfg, remote)
    response = requests.get(
        f"{cfg.web_base_url}/alpaca/health",
        auth=(user, password),
        timeout=cfg.request_timeout,
    )
    try:
        return {"status": response.status_code, "body": response.json()}
    except ValueError:
        return {"status": response.status_code, "body": response.text[:300]}


def diff_local_files(local_dir: str | Path | None = None) -> list[str]:
    root = Path(local_dir) if local_dir else local_webapp_dir()
    return sorted(
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    )
