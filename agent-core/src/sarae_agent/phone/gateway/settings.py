"""Settings of the Studio Link server, built from ``config.phone`` and ``paths.phone`` (no environment variables).

The listener binds ``host:port`` (default 0.0.0.0:8453) with a self-signed certificate; the URLs phones use are
built from this PC's LAN address when the listener binds every interface.
"""
from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass, replace
from pathlib import Path

DAY = 24 * 60 * 60
WILDCARD_HOSTS = {"0.0.0.0", "::", ""}


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def lan_address() -> str:
    """This machine's address on the default route (a UDP connect sends no packet)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


@dataclass(frozen=True)
class Settings:
    state_dir: Path
    name: str = "Sarae Live Studio"
    host: str = "0.0.0.0"
    port: int = 8453
    version: str = "unknown"
    heartbeat_ms: int = 10_000
    status_interval_s: float = 5.0
    offline_after_s: float = 60.0
    request_timeout_s: float = 15.0
    token_ttl_s: int | None = 30 * DAY
    refresh_ttl_s: int = 180 * DAY
    invite_ttl_s: int = 5 * 60
    invite_max_attempts: int = 5
    pair_fail_limit_per_ip: int = 10
    pair_window_s: int = 15 * 60
    granted_role: str = "operator"

    @property
    def db_path(self) -> Path:
        return self.state_dir / "studio-link.sqlite3"

    @property
    def tls_cert(self) -> Path:
        return self.state_dir / "tls-cert.pem"

    @property
    def tls_key(self) -> Path:
        return self.state_dir / "tls-key.pem"

    def public_host(self) -> str:
        """The address phones dial: the bound address, or this PC's LAN address for a wildcard bind."""
        return lan_address() if self.host in WILDCARD_HOSTS else self.host

    def base_url(self) -> str:
        host = self.public_host()
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return f"https://{host}:{self.port}"

    def link_url(self) -> str:
        return "wss://" + self.base_url().partition("://")[2] + "/studio-link/v1"

    def pair_url(self) -> str:
        return f"{self.base_url()}/studio-link/v1/pair"

    def refresh_url(self) -> str:
        return f"{self.base_url()}/studio-link/v1/refresh"

    def with_(self, **changes) -> "Settings":
        return replace(self, **changes)
