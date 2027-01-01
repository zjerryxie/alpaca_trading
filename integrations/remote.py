"""SSH/SFTP helper for the web2py app on PythonAnywhere.

Uses the same account password file convention as the existing deployment
tooling (``PA_PASS_FILE``, default ``~/VC-Project/.pa_pass``). The password is
never placed on a command line or stored in the repository.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from .config import IntegrationConfig, IntegrationError


class Remote:
    """Small lazy-connecting SSH/SFTP client."""

    def __init__(self, cfg: IntegrationConfig) -> None:
        self.cfg = cfg
        self._client = None
        self._sftp = None

    def _connect(self):
        if self._client is not None:
            return self._client
        try:
            import paramiko
        except ImportError as exc:  # pragma: no cover - dependency guard
            raise IntegrationError(
                "paramiko is required for SSH/SFTP access: pip install paramiko"
            ) from exc
        password = self.cfg.ssh_password_value()
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            client.connect(
                self.cfg.ssh_host,
                port=self.cfg.ssh_port,
                username=self.cfg.ssh_user,
                password=password,
                allow_agent=False,
                look_for_keys=False,
                timeout=30,
            )
        except Exception as exc:  # noqa: BLE001 - caller wants a clear message
            raise IntegrationError(f"SSH connection failed: {exc}") from exc
        self._client = client
        return client

    def _get_sftp(self):
        if self._sftp is not None:
            return self._sftp
        self._sftp = self._connect().open_sftp()
        return self._sftp

    def read_text(self, path: str) -> str:
        sftp = self._get_sftp()
        with sftp.open(path, "r") as handle:
            data = handle.read()
        if isinstance(data, bytes):
            return data.decode("utf-8", "replace")
        return str(data)

    def exists(self, path: str) -> bool:
        try:
            self._get_sftp().stat(path)
            return True
        except IOError:
            return False

    def _ensure_dir(self, remote_dir: str) -> None:
        sftp = self._get_sftp()
        current = PurePosixPath("/")
        for part in PurePosixPath(remote_dir).parts:
            if part == "/":
                continue
            current = current / part
            try:
                sftp.stat(str(current))
            except IOError:
                sftp.mkdir(str(current))

    def write_text(
        self, path: str, content: str, *, backup: bool = True
    ) -> dict[str, object]:
        """Upload text, backing up an existing file with a timestamp suffix."""
        return self.write_bytes(path, content.encode("utf-8"), backup=backup)

    def write_bytes(
        self, path: str, payload: bytes, *, backup: bool = True
    ) -> dict[str, object]:
        sftp = self._get_sftp()
        parent = str(PurePosixPath(path).parent)
        self._ensure_dir(parent)
        backup_path = None
        existed = self.exists(path)
        if existed and backup:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
            candidate = f"{path}.bak-{stamp}"
            counter = 1
            while self.exists(candidate):
                candidate = f"{path}.bak-{stamp}-{counter}"
                counter += 1
            sftp.rename(path, candidate)
            backup_path = candidate
        with sftp.open(path, "wb") as handle:
            handle.write(payload)
        return {
            "path": path,
            "bytes": len(payload),
            "backup": backup_path,
            "created": not existed,
        }

    def run(self, command: str, *, timeout: int = 120) -> tuple[int, str, str]:
        client = self._connect()
        _stdin, stdout, stderr = client.exec_command(command, timeout=timeout)
        out = stdout.read().decode("utf-8", "replace")
        err = stderr.read().decode("utf-8", "replace")
        code = stdout.channel.recv_exit_status()
        return code, out, err

    def close(self) -> None:
        if self._sftp is not None:
            try:
                self._sftp.close()
            finally:
                self._sftp = None
        if self._client is not None:
            try:
                self._client.close()
            finally:
                self._client = None

    def __enter__(self) -> "Remote":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()


def local_webapp_dir() -> Path:
    """Directory holding the web2py files this repo deploys."""
    return Path(__file__).resolve().parent / "webapp"
