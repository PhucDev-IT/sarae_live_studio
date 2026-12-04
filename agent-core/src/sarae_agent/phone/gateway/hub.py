"""Studio Link v1 WebSocket sessions.

One active socket per device: a new connection replaces the old one. Requests the server sends are tracked per
device across reconnects: a request without a ``res`` is re-sent with the same id after the device reconnects (the
app's ledger answers a repeated id without running it twice), until it times out or its ``expires_at`` passes.
Events are deduplicated by ``seq`` within a link session; a ``hello`` whose ``resume.link_session_id`` matches keeps
the session (and its ``seq`` counter), otherwise a fresh session starts and the controller re-reads state.

Logs carry device ids, link session ids, request ids and types only; never tokens, data or secrets. Ported from the
sarae-ai-live-studio gateway (link/hub.py).
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import secrets
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from pydantic import BaseModel
from starlette.responses import JSONResponse
from starlette.websockets import WebSocket, WebSocketDisconnect, WebSocketState

from . import codec
from . import models as m
from .codec import PROTOCOL_VERSION, ProtocolError
from .devices import Devices
from .settings import Settings

log = logging.getLogger("sarae.phone.link")

MAX_IN_FLIGHT = 32
URL_TOKEN_PARAMS = {"token", "access_token", "bearer", "auth", "authorization", "refresh_token"}

# close codes (4000-4999 are application defined)
CLOSE_PROTOCOL = 4400
CLOSE_REVOKED = 4403
CLOSE_IDLE = 4408
CLOSE_REPLACED = 4409
CLOSE_SHUTDOWN = 1001
CLOSE_TOO_BIG = 1009


def utc_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_iso(value: str) -> float | None:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


class LinkError(Exception):
    """A request that did not get an answer: ``code`` is ``timeout``, ``expired``, ``unsupported``, ``closed``."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


@dataclass
class Pending:
    frame: m.Req
    future: asyncio.Future
    expires_ts: float | None
    sends: int = 0


@dataclass
class Connection:
    ws: WebSocket
    device_id: str
    hello: m.Hello
    number: int
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    closing: bool = False

    async def send(self, frame: BaseModel) -> None:
        async with self.send_lock:
            await self.ws.send_text(codec.encode_frame(frame))

    async def close(self, code: int, reason: str) -> None:
        if self.closing:
            return
        self.closing = True
        try:
            async with self.send_lock:
                if self.ws.application_state != WebSocketState.DISCONNECTED:
                    await self.ws.close(code=code, reason=reason)
        except Exception:  # already gone
            pass


@dataclass
class DeviceLink:
    """What the gateway keeps for one device across its connections."""

    device_id: str
    link_session_id: str | None = None
    last_seq: int = 0
    conn: Connection | None = None
    capabilities: m.Capabilities | None = None
    app_version: str | None = None
    pending: dict[str, Pending] = field(default_factory=dict)
    received: deque = field(default_factory=lambda: deque(maxlen=1000))
    duplicates: int = 0
    gaps: int = 0
    connections: int = 0
    in_flight: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(MAX_IN_FLIGHT))

    def info(self) -> dict[str, Any]:
        return {"connected": self.conn is not None, "link_session_id": self.link_session_id,
                "last_seq": self.last_seq, "pending_requests": len(self.pending), "duplicate_events": self.duplicates,
                "event_gaps": self.gaps, "connections": self.connections, "app_version": self.app_version}


Listener = Callable[..., Any]


class LinkHub:
    def __init__(self, settings: Settings, devices: Devices, clock: Callable[[], float] = time.time):
        self.settings, self.devices, self.clock = settings, devices, clock
        self.links: dict[str, DeviceLink] = {}
        self._connect_listeners: list[Listener] = []
        self._disconnect_listeners: list[Listener] = []
        self._event_listeners: list[Listener] = []
        self._tasks: set[asyncio.Task] = set()
        self._numbers = 0

    # ------------------------------------------------------------------ listeners

    def on_connect(self, fn: Listener) -> None:
        """``fn(device_id, resumed)``; may be async (run as a task, so it can send requests)."""
        self._connect_listeners.append(fn)

    def on_disconnect(self, fn: Listener) -> None:
        self._disconnect_listeners.append(fn)

    def on_event(self, fn: Listener) -> None:
        """``fn(device_id, evt, typed_event_or_None)`` for each new (not duplicate) event, in ``seq`` order."""
        self._event_listeners.append(fn)

    def _fire(self, listeners: list[Listener], *args: Any) -> None:
        for fn in listeners:
            try:
                result = fn(*args)
                if inspect.isawaitable(result):
                    self._spawn(result)
            except Exception:
                log.exception("listener failed")

    def _spawn(self, aw: Awaitable) -> None:
        async def run() -> None:
            try:
                await aw
            except LinkError as e:
                log.info("background request ended: %s", e.code)
            except Exception:
                log.exception("background task failed")

        task = asyncio.ensure_future(run())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # ------------------------------------------------------------------ queries

    def link(self, device_id: str) -> DeviceLink:
        link = self.links.get(device_id)
        if link is None:
            link = self.links[device_id] = DeviceLink(device_id)
        return link

    def is_connected(self, device_id: str) -> bool:
        link = self.links.get(device_id)
        return bool(link and link.conn)

    def info(self, device_id: str) -> dict[str, Any]:
        link = self.links.get(device_id)
        return link.info() if link else DeviceLink(device_id).info()

    # ------------------------------------------------------------------ requests (server -> app)

    async def request(self, device_id: str, request: BaseModel | str, data: dict | None = None, *,
                      secrets_: dict[str, m.Secret] | None = None, timeout: float | None = None,
                      expires_in: float | None = None, request_id: str | None = None) -> m.Res:
        """Send a request and wait for its ``res`` (``ok`` or error). Raises ``LinkError`` when no answer came.

        If the device is offline the request waits for it to reconnect (within ``timeout``); if the socket drops
        before the ``res`` the same id is sent again after the reconnect.
        """
        rid = request_id or "s-" + secrets.token_hex(8)
        expires_at = utc_iso(self.clock() + expires_in) if expires_in is not None else None
        if isinstance(request, BaseModel):
            frame = codec.request_frame(rid, request, secrets_, expires_at)
        else:
            frame = m.Req(id=rid, type=request, **({"data": data} if data else {}),
                          **({"expires_at": expires_at} if expires_at else {}))
        link = self.link(device_id)
        if rid in link.pending:
            raise LinkError("busy", "a request with this id is already waiting")
        timeout = self.settings.request_timeout_s if timeout is None else timeout
        async with link.in_flight:
            future = asyncio.get_running_loop().create_future()
            pending = Pending(frame, future, parse_iso(expires_at) if expires_at else None)
            link.pending[rid] = pending
            try:
                if link.conn is not None:
                    await self._send_pending(link, link.conn, pending)
                return await asyncio.wait_for(asyncio.shield(future), timeout)
            except asyncio.TimeoutError:
                raise LinkError("timeout", f"no answer to {frame.type} within {timeout}s") from None
            finally:
                link.pending.pop(rid, None)

    async def _send_pending(self, link: DeviceLink, conn: Connection, pending: Pending) -> None:
        if pending.future.done():
            return
        frame = pending.frame
        if pending.expires_ts is not None and pending.expires_ts <= self.clock():
            pending.future.set_exception(LinkError("expired", f"{frame.type} expired before it was sent"))
            return
        caps = link.capabilities
        if caps is not None and frame.type not in caps.requests:
            pending.future.set_exception(LinkError("unsupported", f"device does not accept {frame.type}"))
            return
        pending.sends += 1
        try:
            await conn.send(frame)
            log.debug("device %s: sent %s %s%s", link.device_id, frame.type, frame.id,
                     " (again)" if pending.sends > 1 else "")
        except Exception:
            log.info("device %s: send of %s failed, will re-send after reconnect", link.device_id, frame.id)

    # ------------------------------------------------------------------ connection lifecycle

    async def disconnect(self, device_id: str, code: int = CLOSE_REVOKED, reason: str = "revoked") -> bool:
        link = self.links.get(device_id)
        if not link or not link.conn:
            return False
        conn = link.conn
        await conn.close(code, reason)
        log.info("device %s: socket closed by server (%s)", device_id, reason)
        return True

    async def close_all(self) -> None:
        for device_id in list(self.links):
            await self.disconnect(device_id, CLOSE_SHUTDOWN, "server shutting down")

    async def _deny(self, ws: WebSocket, status: int, code: str, message: str) -> None:
        body = JSONResponse({"error": {"code": code, "message": message}}, status_code=status,
                            headers={"WWW-Authenticate": "Bearer"} if status == 401 else None)
        try:
            await ws.send_denial_response(body)
        except RuntimeError:  # server without the denial-response extension: plain 403 close
            await ws.close(code=1008)

    async def handle(self, ws: WebSocket) -> None:
        """The body of the ``/studio-link/v1`` WebSocket route."""
        if any(k.lower() in URL_TOKEN_PARAMS for k in ws.query_params.keys()):
            log.warning("link refused: token-like query parameter in the URL")
            await self._deny(ws, 400, "token_in_url", "Send the token in the Authorization header, not the URL.")
            return
        scheme, _, token = ws.headers.get("authorization", "").partition(" ")
        device = self.devices.authenticate(token.strip()) if scheme.lower() == "bearer" and token.strip() else None
        if device is None:
            log.info("link refused: missing or invalid bearer token")
            await self._deny(ws, 401, "unauthorized", "A valid device token is required.")
            return
        await ws.accept()
        try:
            hello = await self._read_hello(ws, device.device_id)
        except (WebSocketDisconnect, asyncio.TimeoutError):
            return
        if hello is None:
            return
        await self._session(ws, device.device_id, hello)

    async def _read_hello(self, ws: WebSocket, device_id: str) -> m.Hello | None:
        text = await asyncio.wait_for(ws.receive_text(), timeout=max(10.0, self.settings.heartbeat_ms / 1000))
        try:
            frame = codec.decode_frame(text)
        except ProtocolError as e:
            frame, problem = None, e.code
        else:
            problem = None
        reason = None
        if not isinstance(frame, m.Hello):
            reason = "first frame must be hello" if problem is None else f"bad hello ({problem})"
        elif PROTOCOL_VERSION not in frame.protocols:
            reason = "no common protocol version"
        elif frame.device_id != device_id:
            reason = "hello device_id does not match the token"
        if reason:
            log.info("device %s: %s", device_id, reason)
            await ws.close(code=CLOSE_PROTOCOL, reason=reason)
            return None
        return frame

    async def _session(self, ws: WebSocket, device_id: str, hello: m.Hello) -> None:
        link = self.link(device_id)
        self._numbers += 1
        conn = Connection(ws, device_id, hello, self._numbers)
        old = link.conn
        if old is not None:
            link.conn = None
            await old.close(CLOSE_REPLACED, "replaced by a newer connection")
            log.info("device %s: older connection replaced", device_id)

        resumed = bool(hello.resume and link.link_session_id
                       and hello.resume.link_session_id == link.link_session_id)
        if not resumed:
            link.link_session_id = "ls_" + secrets.token_hex(8)
            link.last_seq = 0
        link.capabilities = hello.capabilities
        link.app_version = hello.app_version
        link.conn = conn
        link.connections += 1
        self.devices.touch(device_id, hello.app_version)

        welcome = m.Welcome(protocol=PROTOCOL_VERSION, link_session_id=link.link_session_id,
                            server=m.ServerInfo(name=self.settings.name, version=self.settings.version),
                            granted_role=self.settings.granted_role, heartbeat_ms=self.settings.heartbeat_ms,
                            server_time=utc_iso(self.clock()))
        await conn.send(welcome)
        log.info("device %s: connected, link session %s (%s)", device_id, link.link_session_id,
                 "resumed" if resumed else "new")

        for pending in list(link.pending.values()):
            await self._send_pending(link, conn, pending)
        self._fire(self._connect_listeners, device_id, resumed)

        pinger = asyncio.ensure_future(self._pinger(conn))
        idle = 3 * self.settings.heartbeat_ms / 1000
        try:
            while True:
                try:
                    message = await asyncio.wait_for(ws.receive(), timeout=idle)
                except asyncio.TimeoutError:
                    log.info("device %s: nothing received for %.0fs, closing", device_id, idle)
                    await conn.close(CLOSE_IDLE, "heartbeat timeout")
                    break
                if message["type"] == "websocket.disconnect":
                    break
                text = message.get("text")
                if text is None:
                    log.info("device %s: binary frame ignored", device_id)
                    continue
                await self._frame(link, conn, text)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            pinger.cancel()
            if link.conn is conn:
                link.conn = None
                log.info("device %s: disconnected", device_id)
                self._fire(self._disconnect_listeners, device_id)

    async def _pinger(self, conn: Connection) -> None:
        interval = self.settings.heartbeat_ms / 1000
        try:
            while True:
                await asyncio.sleep(interval)
                await conn.send(m.Ping(t=int(self.clock() * 1000)))
        except (asyncio.CancelledError, Exception):
            return

    async def _frame(self, link: DeviceLink, conn: Connection, text: str) -> None:
        try:
            frame = codec.decode_frame(text)
        except ProtocolError as e:
            if e.code == "unsupported":
                log.info("device %s: frame with unknown op ignored", link.device_id)
                return
            log.info("device %s: invalid frame (%s)", link.device_id, e)
            if len(text) >= codec.MAX_FRAME_BYTES:
                await conn.close(CLOSE_TOO_BIG, "frame too large")
            return
        if isinstance(frame, m.Ping):
            await conn.send(m.Pong(t=frame.t, server_time=utc_iso(self.clock())))
        elif isinstance(frame, m.Res):
            pending = link.pending.get(frame.id)
            if pending and not pending.future.done():
                pending.future.set_result(frame)
                log.debug("device %s: res %s ok=%s%s", link.device_id, frame.id, frame.ok,
                         "" if frame.ok else f" ({frame.error.code})")
            else:
                log.info("device %s: res %s for no waiting request ignored", link.device_id, frame.id)
        elif isinstance(frame, m.Evt):
            self._event(link, frame)
        elif isinstance(frame, m.Req):
            # app -> server requests are reserved for later protocol versions
            await conn.send(codec.failure(frame.id, "unsupported", f"server does not accept {frame.type[:64]}"))
        # pong, a second hello, or welcome from the app: nothing to do

    def _event(self, link: DeviceLink, evt: m.Evt) -> None:
        if evt.seq <= link.last_seq:
            link.duplicates += 1
            return
        if evt.seq != link.last_seq + 1:
            link.gaps += 1
            log.info("device %s: events %d..%d missing", link.device_id, link.last_seq + 1, evt.seq - 1)
        link.last_seq = evt.seq
        link.received.append((link.link_session_id, evt.seq, evt.type))
        try:
            typed = codec.decode_event(evt)
        except ProtocolError as e:
            typed = None
            if e.code != "unsupported":
                log.info("device %s: event %s not understood (%s)", link.device_id, evt.type[:64], e)
        self._fire(self._event_listeners, link.device_id, evt, typed)
