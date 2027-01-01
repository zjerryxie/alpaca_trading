"""Environment-driven configuration for the MySQL / web integration.

No credentials are stored in this module. Values come from environment
variables (normally loaded from a gitignored ``.env``) or from the server's
own private files read over SSH (``private/db_uri.txt`` and
``private/console_auth.txt``).
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
from urllib.parse import unquote

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - bare installs/tests
    def load_dotenv(*_args, **_kwargs):
        return False

try:
    load_dotenv()
except PermissionError:  # pragma: no cover - restricted environment
    pass


class IntegrationError(RuntimeError):
    """Raised when integration access is missing or malformed."""


@dataclass(frozen=True)
class IntegrationConfig:
    """Access settings for PythonAnywhere, its MySQL server and the web app."""

    # PythonAnywhere SSH / SFTP (used for deploy and for reading server secrets)
    ssh_host: str = "ssh.pythonanywhere.com"
    ssh_port: int = 22
    ssh_user: str = "zxie24"
    ssh_password: str = ""
    ssh_pass_file: str = str(Path.home() / "VC-Project" / ".pa_pass")

    # web2py app on PythonAnywhere
    app_root: str = "/home/zxie24/web2py/applications/redwood"
    web_wsgi_file: str = "/var/www/www_redwood-capital_net_wsgi.py"
    web_base_url: str = "https://www.redwood-capital.net"
    web_username: str = ""
    web_password: str = ""
    request_timeout: float = 30.0

    # MySQL (defaults can also be resolved from the server's private/db_uri.txt)
    mysql_host: str = ""
    mysql_port: int = 3306
    mysql_user: str = ""
    mysql_password: str = ""
    mysql_database: str = "zxie24$redwood"
    mysql_use_ssh_tunnel: bool = True

    @classmethod
    def from_env(cls) -> "IntegrationConfig":
        """Build config from environment variables, with safe defaults."""
        return cls(
            ssh_host=os.getenv("PA_SSH_HOST", "ssh.pythonanywhere.com"),
            ssh_port=int(os.getenv("PA_SSH_PORT", "22")),
            ssh_user=os.getenv("PA_SSH_USER", "zxie24"),
            ssh_password=os.getenv("PA_SSH_PASSWORD", ""),
            ssh_pass_file=os.getenv(
                "PA_PASS_FILE", str(Path.home() / "VC-Project" / ".pa_pass")
            ),
            app_root=os.getenv(
                "WEB_APP_ROOT", "/home/zxie24/web2py/applications/redwood"
            ),
            web_wsgi_file=os.getenv(
                "WEB_WSGI_FILE", "/var/www/www_redwood-capital_net_wsgi.py"
            ),
            web_base_url=os.getenv(
                "WEB_BASE_URL", "https://www.redwood-capital.net"
            ).rstrip("/"),
            web_username=os.getenv("WEB_BASIC_USER", ""),
            web_password=os.getenv("WEB_BASIC_PASS", ""),
            request_timeout=float(os.getenv("WEB_REQUEST_TIMEOUT", "30")),
            mysql_host=os.getenv("MYSQL_HOST", ""),
            mysql_port=int(os.getenv("MYSQL_PORT", "3306")),
            mysql_user=os.getenv("MYSQL_USER", ""),
            mysql_password=os.getenv("MYSQL_PASSWORD", ""),
            mysql_database=os.getenv("MYSQL_DATABASE", "zxie24$redwood"),
            mysql_use_ssh_tunnel=os.getenv(
                "MYSQL_USE_SSH_TUNNEL", "true"
            ).strip().lower()
            not in ("0", "false", "no"),
        )

    def ssh_password_value(self) -> str:
        """Return the SSH password from env or the configured password file."""
        if self.ssh_password:
            return self.ssh_password
        try:
            return Path(self.ssh_pass_file).expanduser().read_text(
                encoding="utf-8"
            ).rstrip("\n")
        except OSError as exc:
            raise IntegrationError(
                "No PythonAnywhere SSH password: set PA_SSH_PASSWORD or "
                f"PA_PASS_FILE (tried {self.ssh_pass_file}): {exc}"
            ) from exc


def parse_mysql_uri(uri: str) -> dict[str, str | int]:
    """Parse the pydal-style ``mysql://user:pass@host/db`` URI."""
    match = re.match(r"^mysql://([^:]+):([^@]+)@([^/]+)/(.+)$", uri.strip())
    if not match:
        raise IntegrationError("Unrecognised MySQL URI format in private/db_uri.txt")
    user, password, host_port, database = match.groups()
    host, _, port_text = host_port.partition(":")
    return {
        "user": unquote(user),
        "password": unquote(password),
        "host": host,
        "port": int(port_text) if port_text else 3306,
        "database": unquote(database),
    }


def resolve_mysql_target(cfg: IntegrationConfig, remote) -> dict[str, str | int]:
    """Resolve MySQL connection fields from env and/or the server private URI.

    ``remote`` may be ``None`` when all fields are supplied in the environment.
    Environment values always win over the server URI.
    """
    uri = os.getenv("MYSQL_URI", "").strip()
    fields: dict[str, str | int] = {}
    if uri:
        fields.update(parse_mysql_uri(uri))

    if remote is not None:
        needs_remote = not (
            (cfg.mysql_host or fields.get("host"))
            and (cfg.mysql_user or fields.get("user"))
            and (cfg.mysql_password or fields.get("password"))
        )
        if needs_remote:
            path = f"{cfg.app_root.rstrip('/')}/private/db_uri.txt"
            text = remote.read_text(path).strip()
            if text:
                for key, value in parse_mysql_uri(text).items():
                    fields.setdefault(key, value)

    host = cfg.mysql_host or str(fields.get("host") or "")
    user = cfg.mysql_user or str(fields.get("user") or "")
    password = cfg.mysql_password or str(fields.get("password") or "")
    database = cfg.mysql_database or str(fields.get("database") or "")
    port = cfg.mysql_port or int(fields.get("port") or 3306)

    if not (host and user and password and database):
        raise IntegrationError(
            "MySQL access incomplete: set MYSQL_HOST/USER/PASSWORD/DATABASE "
            "or provide SSH access so private/db_uri.txt can be read."
        )
    return {
        "host": host,
        "port": int(port),
        "user": user,
        "password": password,
        "database": database,
    }


def parse_console_auth(text: str) -> tuple[str, str]:
    """Parse ``user:...`` / ``pass:...`` lines from console_auth.txt."""
    found: dict[str, str] = {}
    for line in text.splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            found[key.strip()] = value.strip()
    if not found.get("user") or not found.get("pass"):
        raise IntegrationError("Malformed console_auth.txt on the web app")
    return found["user"], found["pass"]


def resolve_web_auth(cfg: IntegrationConfig, remote) -> tuple[str, str]:
    """Return web Basic-Auth credentials from env or the server private file."""
    if cfg.web_username and cfg.web_password:
        return cfg.web_username, cfg.web_password
    if remote is None:
        raise IntegrationError(
            "No web credentials: set WEB_BASIC_USER/WEB_BASIC_PASS or provide SSH access."
        )
    path = f"{cfg.app_root.rstrip('/')}/private/console_auth.txt"
    return parse_console_auth(remote.read_text(path))
