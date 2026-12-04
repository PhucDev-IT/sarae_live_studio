"""SQLite storage of the Studio Link server (``paths.phone/studio-link.sqlite3``) with short-lived connections.

Times are Unix seconds (UTC). Tokens and pairing secrets are stored only as SHA-256 hashes.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

SCHEMA_VERSION = 1

SCHEMA = """
-- A pairing invite shown as a QR code. The code is <tag>-<secret>: the tag finds the invite (not secret), the
-- secret is stored hashed. Single use, short-lived, closed after too many wrong secrets.
CREATE TABLE IF NOT EXISTS invites (
    id             INTEGER PRIMARY KEY,
    tag            TEXT NOT NULL UNIQUE,
    secret_hash    TEXT NOT NULL,
    created_at     INTEGER NOT NULL,
    expires_at     INTEGER NOT NULL,
    used_at        INTEGER,
    failed         INTEGER NOT NULL DEFAULT 0,
    device_id      TEXT
);

-- A paired phone. device_id is random and assigned here; nothing comes from the hardware.
CREATE TABLE IF NOT EXISTS devices (
    device_id      TEXT PRIMARY KEY,
    install_id     TEXT NOT NULL,
    name           TEXT NOT NULL,
    app_version    TEXT NOT NULL,
    platform       TEXT NOT NULL,
    os_version     TEXT,
    first_seen_at  INTEGER NOT NULL,
    last_seen_at   INTEGER NOT NULL,
    revoked_at     INTEGER
);

-- One row per token pair. A refresh marks the row rotated and adds a new one; using a rotated refresh token again
-- revokes every token of the device (reuse detection).
CREATE TABLE IF NOT EXISTS tokens (
    id                 INTEGER PRIMARY KEY,
    device_id          TEXT NOT NULL REFERENCES devices(device_id) ON DELETE CASCADE,
    access_hash        TEXT NOT NULL UNIQUE,
    refresh_hash       TEXT NOT NULL UNIQUE,
    access_expires_at  INTEGER,
    refresh_expires_at INTEGER NOT NULL,
    created_at         INTEGER NOT NULL,
    rotated_at         INTEGER,
    revoked_at         INTEGER
);
CREATE INDEX IF NOT EXISTS tokens_device ON tokens(device_id);

-- SHA-256 of published files, keyed by what identifies their bytes on disk. A changed size or mtime means a new hash.
CREATE TABLE IF NOT EXISTS asset_hashes (
    path           TEXT PRIMARY KEY,
    size           INTEGER NOT NULL,
    mtime_ns       INTEGER NOT NULL,
    sha256         TEXT NOT NULL,
    computed_at    INTEGER NOT NULL
);
"""


def init(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as conn:
        conn.executescript(SCHEMA)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


@contextmanager
def connect(path: Path) -> Iterator[sqlite3.Connection]:
    """A short-lived connection that commits on success and rolls back on error."""
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()
