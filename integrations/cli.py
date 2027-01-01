"""CLI for publishing the Alpaca paper/backtest workspace to MySQL + web.

Examples:
    python -m integrations.cli check
    python -m integrations.cli deploy --dry-run
    python -m integrations.cli sync
    python -m integrations.cli push
    python -m integrations.cli publish
    python -m integrations.cli publish --skip-deploy
"""

from __future__ import annotations

import argparse
import json
import sys

from .config import IntegrationConfig, IntegrationError
from .publish import (
    deploy_webapp,
    health_web,
    mysql_counts,
    push_snapshot,
    sync_mysql,
    verify_web,
)
from .remote import Remote
from .snapshot import build_snapshot, summarize_snapshot


def _print_json(value) -> None:
    print(json.dumps(value, indent=2, default=str, sort_keys=True))


def cmd_check(cfg: IntegrationConfig) -> int:
    failures = 0
    print(f"web:  {cfg.web_base_url}")
    print(f"ssh:  {cfg.ssh_user}@{cfg.ssh_host}:{cfg.ssh_port}")
    print(f"app:  {cfg.app_root}")
    print(
        "mysql: "
        f"{cfg.mysql_host or '(from private/db_uri.txt)'}"
        f":{cfg.mysql_port}/{cfg.mysql_database} "
        f"tunnel={'yes' if cfg.mysql_use_ssh_tunnel else 'no'}"
    )
    remote = Remote(cfg)
    try:
        try:
            code, out, err = remote.run("echo ssh-ok")
            if code == 0 and "ssh-ok" in out:
                print("SSH: ok")
            else:
                print(f"SSH: failed ({err[:160]})")
                failures += 1
        except Exception as exc:  # noqa: BLE001
            print(f"SSH: failed ({exc})")
            failures += 1
            return 1

        try:
            counts = mysql_counts(cfg, remote)
            print("MySQL: ok", counts)
        except Exception as exc:  # noqa: BLE001
            print(f"MySQL: failed ({exc})")
            failures += 1

        try:
            health = health_web(cfg, remote)
            print(
                f"Web health: HTTP {health['status']} "
                f"{health['body'].get('marker') if isinstance(health.get('body'), dict) else ''}"
            )
        except Exception as exc:  # noqa: BLE001
            print(f"Web health: failed ({exc})")
            failures += 1

        try:
            verify = verify_web(cfg, remote)
            print(
                "Web page: "
                f"anonymous={verify['anonymous_status']} "
                f"authenticated={verify['authenticated_status']} "
                f"marker={verify['marker_found']} ok={verify['ok']}"
            )
            if verify.get("error"):
                print(f"Web page error: {verify['error']}")
            if not verify["ok"]:
                failures += 1
        except Exception as exc:  # noqa: BLE001
            print(f"Web page: failed ({exc})")
            failures += 1
    finally:
        remote.close()
    return 1 if failures else 0


def cmd_deploy(cfg: IntegrationConfig, dry_run: bool) -> int:
    remote = Remote(cfg)
    try:
        result = deploy_webapp(cfg, remote, dry_run=dry_run)
    finally:
        remote.close()
    _print_json(result)
    return 0


def cmd_sync(cfg: IntegrationConfig, dry_run: bool) -> int:
    snapshot = build_snapshot()
    print("snapshot:", summarize_snapshot(snapshot))
    if dry_run:
        print("dry-run: not writing to MySQL")
        print(json.dumps(snapshot["summary"], indent=2, sort_keys=True))
        return 0
    remote = Remote(cfg)
    try:
        counts = sync_mysql(cfg, remote, snapshot)
    finally:
        remote.close()
    print("saved to MySQL:", counts)
    return 0


def cmd_push(cfg: IntegrationConfig, dry_run: bool) -> int:
    snapshot = build_snapshot()
    print("snapshot:", summarize_snapshot(snapshot))
    if dry_run:
        print("dry-run: not POSTing to web")
        return 0
    remote = Remote(cfg)
    try:
        result = push_snapshot(cfg, snapshot, remote)
    finally:
        remote.close()
    _print_json(result)
    return 0


def cmd_publish(
    cfg: IntegrationConfig,
    *,
    skip_deploy: bool,
    transport: str,
    dry_run: bool,
) -> int:
    snapshot = build_snapshot()
    print("snapshot:", summarize_snapshot(snapshot))
    if dry_run:
        print("dry-run: not deploying or writing")
        return 0
    remote = Remote(cfg)
    try:
        if not skip_deploy:
            deployed = deploy_webapp(cfg, remote, dry_run=False)
            print(
                "deployed files:",
                len(deployed["files"]),
                "nav:",
                (deployed.get("nav") or {}).get("status"),
            )
        if transport == "http":
            result = push_snapshot(cfg, snapshot, remote)
            print("web push:", result.get("counts", result))
        else:
            counts = sync_mysql(cfg, remote, snapshot)
            print("saved to MySQL:", counts)
        verify = verify_web(cfg, remote)
        print(
            "web:",
            f"anonymous={verify['anonymous_status']}",
            f"authenticated={verify['authenticated_status']}",
            f"marker={verify['marker_found']}",
            f"ok={verify['ok']}",
        )
        if verify.get("error"):
            print("web error:", verify["error"])
        if verify.get("body_preview"):
            print("body preview:", verify["body_preview"])
        return 0 if verify["ok"] else 1
    finally:
        remote.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m integrations.cli",
        description="Publish paper/backtest reports to MySQL and the web2py mirror.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="verify SSH, MySQL and web access")
    deploy = sub.add_parser("deploy", help="upload the web2py mirror files")
    deploy.add_argument("--dry-run", action="store_true")
    sync = sub.add_parser("sync", help="save the local snapshot to MySQL")
    sync.add_argument("--dry-run", action="store_true")
    push = sub.add_parser("push", help="POST the snapshot to the web endpoint")
    push.add_argument("--dry-run", action="store_true")
    publish = sub.add_parser(
        "publish", help="deploy + save snapshot to MySQL + verify web page"
    )
    publish.add_argument("--skip-deploy", action="store_true")
    publish.add_argument(
        "--transport",
        choices=("mysql", "http"),
        default="mysql",
        help="write to MySQL directly (default) or via the web push endpoint",
    )
    publish.add_argument("--dry-run", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg = IntegrationConfig.from_env()
    try:
        if args.command == "check":
            return cmd_check(cfg)
        if args.command == "deploy":
            return cmd_deploy(cfg, args.dry_run)
        if args.command == "sync":
            return cmd_sync(cfg, args.dry_run)
        if args.command == "push":
            return cmd_push(cfg, args.dry_run)
        if args.command == "publish":
            return cmd_publish(
                cfg,
                skip_deploy=args.skip_deploy,
                transport=args.transport,
                dry_run=args.dry_run,
            )
    except IntegrationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
