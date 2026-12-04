"""Pairing invites, device records, device tokens, revocation and failure rate limits.

A valid single-use pairing code is enough to pair (no licence or seat checks here). Nothing in this module logs a
token, a refresh token or a pairing code; only device ids and invite tags.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import sqlite3
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import db
from . import models as m
from .settings import Settings

log = logging.getLogger("sarae.phone.devices")

# Crockford base32: no I, L, O, U, so codes read aloud and typed from a QR fallback stay unambiguous.
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
TAG_LEN = 4
SECRET_LEN = 10  # 50 bits

MESSAGES = {
    "invalid_code": "The pairing code is not valid.",
    "code_expired": "The pairing code has expired. Create a new one.",
    "code_used": "The pairing code was already used. Create a new one.",
    "code_locked": "Too many wrong attempts for this pairing code. Create a new one.",
    "too_many_attempts": "Too many failed pairing attempts. Try again later.",
    "invalid_token": "The device token is not valid.",
    "token_reused": "A refresh token was used twice; the device must pair again.",
    "device_revoked": "This device was removed from the studio.",
    "not_found": "No such device.",
    "bad_request": "The request is not valid.",
    "unauthorized": "A valid device token is required.",
    "token_in_url": "Send the token in the Authorization header, not the URL.",
}


class Refused(Exception):
    def __init__(self, code: str, status: int, retry_after: int | None = None):
        super().__init__(code)
        self.code, self.status, self.retry_after = code, status, retry_after
        self.message = MESSAGES.get(code, code)


class TokenReused(Refused):
    def __init__(self, device_id: str):
        super().__init__("token_reused", 401)
        self.device_id = device_id


class FailureLimiter:
    """Failure counting per client address (pairing and refresh)."""

    def __init__(self, clock: Callable[[], float], limit: int = 10, window: int = 15 * 60):
        self.clock, self.limit, self.window = clock, limit, window
        self._fails: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> deque[float]:
        q = self._fails.get(key) or deque()
        while q and q[0] <= now - self.window:
            q.popleft()
        return q

    def retry_after(self, key: str) -> int:
        """Seconds until this address may try again; 0 means now."""
        now = self.clock()
        with self._lock:
            q = self._recent(key, now)
            if len(q) >= self.limit:
                return int(q[-self.limit] + self.window - now) + 1
            return 0

    def failed(self, key: str) -> None:
        now = self.clock()
        with self._lock:
            q = self._recent(key, now)
            q.append(now)
            self._fails[key] = q
            if len(self._fails) > 10_000:  # forget addresses that have gone quiet
                for k in [k for k, v in self._fails.items() if not v or v[-1] <= now - self.window]:
                    del self._fails[k]


def token_hash(value: str) -> str:
    # Tokens are 256-bit random values, so a plain SHA-256 is enough (no salt or stretching needed).
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _random_chars(n: int) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(n))


def normalise_code(code: str) -> str:
    """Upper case, separators removed, look-alike letters mapped (Crockford)."""
    code = "".join(ch for ch in code.upper() if ch.isalnum())
    return code.translate(str.maketrans({"O": "0", "I": "1", "L": "1"}))


def format_code(tag: str, secret: str) -> str:
    return f"{tag}-{secret[:5]}-{secret[5:]}"


@dataclass(frozen=True)
class Device:
    device_id: str
    name: str
    app_version: str
    platform: str
    os_version: str | None
    first_seen_at: int
    last_seen_at: int
    revoked_at: int | None

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Device":
        return cls(row["device_id"], row["name"], row["app_version"], row["platform"], row["os_version"],
                   row["first_seen_at"], row["last_seen_at"], row["revoked_at"])


class Devices:
    def __init__(self, settings: Settings, clock: Callable[[], float] = time.time, tls_pin: str | None = None):
        self.settings, self.clock, self.tls_pin = settings, clock, tls_pin
        self.db_path = Path(settings.db_path)
        self.limiter = FailureLimiter(clock, settings.pair_fail_limit_per_ip, settings.pair_window_s)
        db.init(self.db_path)

    def _now(self) -> int:
        return int(self.clock())

    # ------------------------------------------------------------------ invites

    def create_invite(self) -> tuple[m.PairingInvite, int]:
        """A new single-use invite; returns the QR content and its expiry (Unix seconds)."""
        now = self._now()
        secret = _random_chars(SECRET_LEN)
        expires = now + self.settings.invite_ttl_s
        with db.connect(self.db_path) as conn:
            conn.execute("DELETE FROM invites WHERE expires_at < ?", (now - 86400,))
            while True:
                tag = _random_chars(TAG_LEN)
                try:
                    conn.execute("INSERT INTO invites (tag, secret_hash, created_at, expires_at) VALUES (?, ?, ?, ?)",
                                 (tag, token_hash(secret), now, expires))
                    break
                except sqlite3.IntegrityError:
                    continue
        log.info("pairing invite %s created, expires in %ss", tag, self.settings.invite_ttl_s)
        invite = m.PairingInvite(name=self.settings.name, link_url=self.settings.link_url(),
                                 pair_url=self.settings.pair_url(), code=format_code(tag, secret),
                                 tls_pin_sha256=self.tls_pin)
        return invite, expires

    # ------------------------------------------------------------------ pairing (device)

    def pair(self, request: m.PairRequest, ip: str) -> m.PairResponse:
        wait = self.limiter.retry_after(ip)
        if wait:
            raise Refused("too_many_attempts", 429, retry_after=wait)
        code = normalise_code(request.code)
        tag, secret = code[:TAG_LEN], code[TAG_LEN:]
        now = self._now()
        with db.connect(self.db_path) as conn:
            invite = conn.execute("SELECT * FROM invites WHERE tag = ?", (tag,)).fetchone() if len(code) == \
                TAG_LEN + SECRET_LEN else None
            if invite is None:
                self.limiter.failed(ip)
                raise Refused("invalid_code", 400)
            refusal = None
            if invite["used_at"] is not None:
                refusal = Refused("code_used", 410)
            elif invite["failed"] >= self.settings.invite_max_attempts:
                refusal = Refused("code_locked", 410)
            elif invite["expires_at"] <= now:
                refusal = Refused("code_expired", 410)
            elif not hmac.compare_digest(invite["secret_hash"], token_hash(secret)):
                conn.execute("UPDATE invites SET failed = failed + 1 WHERE id = ?", (invite["id"],))
                refusal = Refused("invalid_code", 400)
            if refusal is None:
                claimed = conn.execute("UPDATE invites SET used_at = ? WHERE id = ? AND used_at IS NULL",
                                       (now, invite["id"])).rowcount
                if not claimed:
                    refusal = Refused("code_used", 410)
            if refusal is not None:
                conn.commit()
                self.limiter.failed(ip)
                log.info("pairing refused for invite %s: %s", tag, refusal.code)
                raise refusal
            device_id = "dev_" + secrets.token_hex(12)
            d = request.device
            conn.execute(
                "INSERT INTO devices (device_id, install_id, name, app_version, platform, os_version, first_seen_at,"
                " last_seen_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (device_id, d.install_id, d.name.strip() or "Android", d.app_version, d.platform, d.os_version, now,
                 now))
            conn.execute("UPDATE invites SET device_id = ? WHERE id = ?", (device_id, invite["id"]))
            response = self._issue(conn, device_id, now)
        log.info("device %s paired with invite %s", device_id, tag)
        return response

    def _issue(self, conn: sqlite3.Connection, device_id: str, now: int) -> m.PairResponse:
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        ttl = self.settings.token_ttl_s
        access_exp = now + ttl if ttl else None
        conn.execute(
            "INSERT INTO tokens (device_id, access_hash, refresh_hash, access_expires_at, refresh_expires_at,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (device_id, token_hash(access), token_hash(refresh), access_exp, now + self.settings.refresh_ttl_s, now))
        return m.PairResponse(device_id=device_id, token=access, token_expires_at=iso(access_exp),
                              refresh_token=refresh, refresh_url=self.settings.refresh_url())

    def refresh(self, refresh_token: str) -> m.PairResponse:
        """A new token pair (the old pair stops working). On reuse of a rotated refresh token every token of that
        device is revoked and ``TokenReused`` is raised, so the caller can close the device's socket."""
        now = self._now()
        with db.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT t.*, d.revoked_at AS device_revoked FROM tokens t JOIN devices d USING (device_id)"
                " WHERE t.refresh_hash = ?", (token_hash(refresh_token),)).fetchone()
            if row is None or row["revoked_at"] is not None:
                raise Refused("invalid_token", 401)
            if row["device_revoked"] is not None:
                raise Refused("device_revoked", 403)
            if row["rotated_at"] is not None:
                conn.execute("UPDATE tokens SET revoked_at = ? WHERE device_id = ? AND revoked_at IS NULL",
                             (now, row["device_id"]))
                conn.commit()
                log.warning("device %s: rotated refresh token used again, all its tokens revoked", row["device_id"])
                raise TokenReused(row["device_id"])
            if row["refresh_expires_at"] <= now:
                raise Refused("invalid_token", 401)
            conn.execute("UPDATE tokens SET rotated_at = ? WHERE id = ?", (now, row["id"]))
            response = self._issue(conn, row["device_id"], now)
        log.info("device %s refreshed its token", row["device_id"])
        return response

    # ------------------------------------------------------------------ authentication (link and files)

    def authenticate(self, token: str) -> Device | None:
        """The device for a bearer token, or None. Rotated, revoked and expired tokens do not authenticate."""
        now = self._now()
        with db.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT d.* FROM tokens t JOIN devices d USING (device_id) WHERE t.access_hash = ?"
                " AND t.revoked_at IS NULL AND t.rotated_at IS NULL"
                " AND (t.access_expires_at IS NULL OR t.access_expires_at > ?) AND d.revoked_at IS NULL",
                (token_hash(token), now)).fetchone()
            if row is None:
                return None
            conn.execute("UPDATE devices SET last_seen_at = ? WHERE device_id = ?", (now, row["device_id"]))
        return Device.from_row(row)

    def touch(self, device_id: str, app_version: str | None = None) -> None:
        with db.connect(self.db_path) as conn:
            if app_version:
                conn.execute("UPDATE devices SET last_seen_at = ?, app_version = ? WHERE device_id = ?",
                             (self._now(), app_version[:64], device_id))
            else:
                conn.execute("UPDATE devices SET last_seen_at = ? WHERE device_id = ?", (self._now(), device_id))

    # ------------------------------------------------------------------ the desktop page

    def list(self, include_revoked: bool = False) -> list[Device]:
        with db.connect(self.db_path) as conn:
            rows = conn.execute("SELECT * FROM devices ORDER BY first_seen_at, device_id").fetchall()
        devices = [Device.from_row(r) for r in rows]
        return devices if include_revoked else [d for d in devices if d.revoked_at is None]

    def get(self, device_id: str) -> Device | None:
        with db.connect(self.db_path) as conn:
            row = conn.execute("SELECT * FROM devices WHERE device_id = ?", (device_id,)).fetchone()
        return Device.from_row(row) if row else None

    def revoke(self, device_id: str) -> Device:
        now = self._now()
        with db.connect(self.db_path) as conn:
            if not conn.execute("UPDATE devices SET revoked_at = COALESCE(revoked_at, ?) WHERE device_id = ?",
                                (now, device_id)).rowcount:
                raise Refused("not_found", 404)
            conn.execute("UPDATE tokens SET revoked_at = ? WHERE device_id = ? AND revoked_at IS NULL",
                         (now, device_id))
        log.info("device %s revoked", device_id)
        return self.get(device_id)  # type: ignore[return-value]


def public_device(d: Device) -> dict[str, Any]:
    return {"device_id": d.device_id, "name": d.name, "app_version": d.app_version,
            "last_seen_at": iso(d.last_seen_at)}
