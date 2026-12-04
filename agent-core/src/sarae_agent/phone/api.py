"""The contract between the parts of the phone output (Android Live Studio over Studio Link v1).

Three parts build on this file and nothing else of each other:

* ``sarae_agent.phone.gateway`` (the server): pairing, the Studio Link WebSocket, TLS, file serving. It implements
  :class:`PhoneLink` and is reached through :func:`phone_link`.
* ``sarae_agent.phone.feed`` / ``sarae_agent.phone.voice`` (the director): turn the Studio's video clock
  (obs/virtual.py) and the voice queue (voice/tts.py) into requests to the phones.
* the IPC methods ``studio.phone.*`` and the desktop "Điện thoại" page.

Protocol reference: F:/Coder/android-live-studio/docs/v3/control-protocol.md. Every method here is synchronous and
thread-safe: Studio calls it from its own worker threads, never from the gateway's event loop. Listeners are called
on a gateway worker thread, never on the event loop, and must return quickly.
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Callable, Literal, Protocol

AssetKind = Literal["video", "audio", "image"]


class PhoneError(Exception):
    """A request that did not apply. ``code`` is a Studio Link error code (``control_locked``, ``revision_conflict``,
    ``not_found``, ``capacity_exceeded``, ...) or ``offline`` (device not connected), ``timeout``, ``not_running``."""

    def __init__(self, code: str, message: str = "", retryable: bool = False):
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code
        self.message = message
        self.retryable = retryable


class PhoneLink(Protocol):
    # --- lifecycle and the desktop page ---------------------------------------------------
    def start(self) -> None:
        """Start the listener if ``config.phone.enabled`` (idempotent). Errors go to ``status()["error"]``."""

    def stop(self) -> None:
        """Close every link and the listener (idempotent)."""

    def status(self) -> dict[str, Any]:
        """``{"enabled", "running", "error", "link_url", "pair_url", "tls_pin", "devices": [device...]}``; a device is
        ``{"device_id", "name", "app_version", "online", "last_seen_at", "health", "control_locked", "lock_reason",
        "revision", "program_scene", "sources": [{"id", "state", "kind"}]}``. Never contains tokens or codes."""

    def create_invite(self) -> dict[str, Any]:
        """A single-use pairing invite: ``{"code", "expires_at", "qr"}`` where ``qr`` is the JSON text to show as a
        QR code (server profile + ``code``, control-protocol.md §2). Raises PhoneError("not_running")."""

    def revoke(self, device_id: str) -> None:
        """Revoke the device's tokens and close its link."""

    # --- what the director uses -----------------------------------------------------------
    def connected_devices(self) -> list[str]:
        """Device ids with a live link (after ``welcome``)."""

    def publish_file(self, path: Path, kind: AssetKind) -> str:
        """Make a local file downloadable by paired phones and return its asset id (stable for the same bytes, so a
        phone that already has it does not download it again). Hashing a large file can take a while: call it off
        any latency-critical path, or rely on the cache (same path + size + mtime → no rehash)."""

    def ensure_assets(self, device_id: str, asset_ids: list[str], timeout: float = 120.0) -> bool:
        """Send ``assets.sync`` for the ids this device has not yet received in its current link session and wait for
        ``job.done``. True when all are on the phone. Raises PhoneError on refusal/offline."""

    def patch(self, device_id: str, ops: list[dict], secrets: dict | None = None, timeout: float = 5.0) -> dict:
        """``document.patch`` (ops as in control-protocol.md §7, applied all-or-nothing). Returns the ``res`` result.
        Raises PhoneError."""

    def request(self, device_id: str, type: str, data: dict | None = None, timeout: float = 5.0) -> dict:
        """Any other request (``document.get``, ``status.get``, ``source.control``, ``source.preload``,
        ``program.set_scene``, ...). Returns the ``res`` result. Raises PhoneError."""

    def on_device_connected(self, fn: Callable[[str], None]) -> None:
        """``fn(device_id)`` after every (re)connect, so the director can bring that phone up to date."""

    def on_event(self, fn: Callable[[str, str, dict], None]) -> None:
        """``fn(device_id, event_type, data)`` for every ``evt`` from a phone (``source.state``, ``status``,
        ``control.lock``, ``asset.missing``, ...)."""


_lock = threading.Lock()
_link: PhoneLink | None = None
_factory: Callable[[Any], PhoneLink] | None = None


def phone_link(config) -> PhoneLink:
    """The process-wide PhoneLink for this ConfigStore (made on first use; not started)."""
    global _link
    with _lock:
        if _link is None:
            if _factory is not None:
                _link = _factory(config)
            else:
                from sarae_agent.phone.gateway import StudioLinkServer
                _link = StudioLinkServer(config)
        return _link


def set_phone_link(link: PhoneLink | None, factory: Callable[[Any], PhoneLink] | None = None) -> None:
    """Tests: install a fake (or a factory), or reset with ``None``."""
    global _link, _factory
    with _lock:
        _link, _factory = link, factory
