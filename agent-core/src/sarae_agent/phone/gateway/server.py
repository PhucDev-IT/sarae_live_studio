"""``StudioLinkServer``: the :class:`sarae_agent.phone.api.PhoneLink` of Agent Core.

Threads: uvicorn and every Studio Link session run on one asyncio event loop in a daemon thread ("phone-link").
The synchronous PhoneLink methods are called from Studio's own threads and bridge to that loop with
``asyncio.run_coroutine_threadsafe``; calling them on the loop itself is refused (it would deadlock). Listener
callbacks (``on_device_connected``, ``on_event``) run on one worker thread ("phone-listener"), in the order the
events arrived, never on the loop; they must return quickly (a slow listener delays the next events, not the link).

State lives in ``paths.phone``: ``studio-link.sqlite3`` (devices, token hashes, invites, file hashes) and the
self-signed ``tls-cert.pem`` / ``tls-key.pem`` (made once and kept, because the phones pin it).
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import copy
import json
import logging
import os
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Awaitable, Callable, TypeVar

import uvicorn

from sarae_agent import __version__
from sarae_agent.config import ConfigStore, paths
from sarae_agent.phone.api import AssetKind, PhoneError

from . import models as m
from .app import Gateway, create_device_app, create_gateway
from .assets import AssetRegistry, HashCache
from .devices import Devices, Refused, iso
from .hub import LinkError
from .settings import WILDCARD_HOSTS, Settings, lan_address
from .tls import cert_pin, ensure_certificate

log = logging.getLogger("sarae.phone")

T = TypeVar("T")
START_TIMEOUT_S = 15.0
STOP_TIMEOUT_S = 10.0
RETRYABLE_LINK_ERRORS = {"timeout", "busy", "closed"}


def bind_socket(host: str, port: int) -> socket.socket:
    """A bound TCP socket for the listener; on Windows exclusive, so a second process cannot share the port."""
    host = host or "0.0.0.0"
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        if os.name == "nt":
            sock.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_EXCLUSIVEADDRUSE", socket.SO_REUSEADDR), 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host.strip("[]"), port))
    except BaseException:
        sock.close()
        raise
    return sock


class _Runtime:
    """One running listener: its thread, event loop, uvicorn server and gateway parts."""

    def __init__(self, settings: Settings, devices: Devices, assets: AssetRegistry, pin: str, sock: socket.socket,
                 clock: Callable[[], float], wire: Callable[[Gateway], None]):
        self.settings, self.devices, self.assets, self.pin, self.sock = settings, devices, assets, pin, sock
        self.clock, self.wire = clock, wire
        self.loop: asyncio.AbstractEventLoop | None = None
        self.gw: Gateway | None = None
        self.server: uvicorn.Server | None = None
        self.error: str | None = None
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self._run, name="phone-link", daemon=True)

    def start(self) -> None:
        self.thread.start()
        if not self.ready.wait(START_TIMEOUT_S):
            self.error = self.error or "the listener did not start in time"

    def alive(self) -> bool:
        return self.thread.is_alive() and self.server is not None and self.server.started and not self.server.should_exit

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        self.loop = loop
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._main())
        except BaseException as e:  # SystemExit from uvicorn on a failed startup included
            self.error = self.error or f"the listener stopped: {type(e).__name__}"
            log.exception("phone listener stopped")
        finally:
            self.ready.set()
            try:
                pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                loop.run_until_complete(loop.shutdown_asyncgens())
            except Exception:
                pass
            loop.close()
            try:
                self.sock.close()
            except OSError:
                pass

    async def _main(self) -> None:
        s = self.settings
        gw = create_gateway(s, self.devices, self.assets, clock=self.clock)
        self.wire(gw)
        self.gw = gw
        config = uvicorn.Config(
            create_device_app(gw), host=s.host, port=s.port, http="h11", ws="websockets-sansio",
            ws_max_size=1 << 20, ws_ping_interval=None, lifespan="off", access_log=False, log_config=None,
            server_header=False, proxy_headers=False, timeout_graceful_shutdown=3,
            ssl_certfile=str(s.tls_cert), ssl_keyfile=str(s.tls_key))
        server = uvicorn.Server(config)
        self.server = server
        task = asyncio.ensure_future(server.serve(sockets=[self.sock]))
        while not server.started and not task.done():
            await asyncio.sleep(0.02)
        if not server.started:
            self.error = "the listener could not start"
        self.ready.set()
        await task

    async def _shutdown(self) -> None:
        if self.gw is not None:
            await self.gw.hub.close_all()
        if self.server is not None:
            self.server.should_exit = True

    def stop(self) -> None:
        loop = self.loop
        if loop is not None and self.thread.is_alive() and not loop.is_closed():
            try:
                asyncio.run_coroutine_threadsafe(self._shutdown(), loop).result(5)
            except Exception:
                if self.server is not None:
                    self.server.should_exit = True
        self.thread.join(STOP_TIMEOUT_S)
        if self.thread.is_alive():
            if self.server is not None:
                self.server.force_exit = True
            self.thread.join(STOP_TIMEOUT_S)


class StudioLinkServer:
    """Implements :class:`sarae_agent.phone.api.PhoneLink` (see that file for the contract)."""

    def __init__(self, config: ConfigStore, clock: Callable[[], float] = time.time):
        self._config = config
        self._clock = clock
        self._state_dir: Path = paths.phone
        self._lifecycle = threading.RLock()
        self._store_lock = threading.Lock()
        self._registry: AssetRegistry | None = None
        self._rt: _Runtime | None = None
        self._error: str | None = None
        self._online: set[str] = set()
        self._online_lock = threading.Lock()
        self._connected_fns: list[Callable[[str], None]] = []
        self._event_fns: list[Callable[[str, str, dict], None]] = []
        self._listeners = ThreadPoolExecutor(max_workers=1, thread_name_prefix="phone-listener")

    # ------------------------------------------------------------------ settings and state

    def _settings(self) -> Settings:
        phone = self._config.get().phone
        return Settings(state_dir=self._state_dir, name=phone.name, host=phone.host.strip(), port=phone.port,
                        version=__version__)

    def _assets(self) -> AssetRegistry:
        with self._store_lock:
            if self._registry is None:
                self._state_dir.mkdir(parents=True, exist_ok=True)
                self._registry = AssetRegistry(HashCache(self._settings().db_path, self._clock))
            return self._registry

    def _running(self) -> _Runtime | None:
        rt = self._rt
        return rt if rt is not None and rt.gw is not None and rt.alive() else None

    # ------------------------------------------------------------------ lifecycle

    def start(self) -> None:
        with self._lifecycle:
            if not self._config.get().phone.enabled:
                return
            settings = self._settings()
            rt = self._rt
            if rt is not None and rt.alive() and (rt.settings.host, rt.settings.port) == (settings.host, settings.port):
                return
            if rt is not None:
                self._stop_locked()
            self._error = None
            try:
                settings.state_dir.mkdir(parents=True, exist_ok=True)
                hosts = [lan_address(), "127.0.0.1", "localhost"]
                if settings.host not in WILDCARD_HOSTS:
                    hosts.insert(0, settings.host)
                pin = ensure_certificate(settings.tls_cert, settings.tls_key, hosts)
                registry = self._assets()
                devices = Devices(settings, clock=self._clock, tls_pin=pin)
            except Exception as e:
                self._error = f"could not prepare the phone server: {type(e).__name__}"
                log.exception("phone server state")
                return
            try:
                sock = bind_socket(settings.host, settings.port)
            except OSError as e:
                in_use = getattr(e, "winerror", None) in (10048, 10013) or e.errno in (98, 48, 10048, 13)
                self._error = (f"port {settings.port} is already in use" if in_use
                               else f"cannot listen on {settings.host}:{settings.port} ({e.strerror or e})")
                log.warning("phone listener: %s", self._error)
                return
            rt = _Runtime(settings, devices, registry, pin, sock, self._clock, self._wire)
            rt.start()
            if rt.error or not rt.alive():
                self._error = rt.error or "the listener could not start"
                rt.stop()
                return
            self._rt = rt
            log.info("phone server listening on %s:%d (link %s)", settings.host, settings.port, settings.link_url())

    def stop(self) -> None:
        with self._lifecycle:
            self._stop_locked()

    def _stop_locked(self) -> None:
        rt, self._rt = self._rt, None
        if rt is None:
            return
        rt.stop()
        with self._online_lock:
            self._online.clear()
        log.info("phone server stopped")

    # ------------------------------------------------------------------ listeners

    def _wire(self, gw: Gateway) -> None:
        """Hub listeners (they run on the loop, after the controller's and the status tracker's)."""

        def connected(device_id: str, resumed: bool) -> None:
            with self._online_lock:
                self._online.add(device_id)
            for fn in list(self._connected_fns):
                self._listeners.submit(self._call_listener, fn, device_id)

        def disconnected(device_id: str) -> None:
            with self._online_lock:
                self._online.discard(device_id)

        def event(device_id: str, evt: m.Evt, typed: Any) -> None:
            for fn in list(self._event_fns):
                self._listeners.submit(self._call_listener, fn, device_id, evt.type, copy.deepcopy(evt.data))

        gw.hub.on_connect(connected)
        gw.hub.on_disconnect(disconnected)
        gw.hub.on_event(event)

    @staticmethod
    def _call_listener(fn: Callable[..., Any], *args: Any) -> None:
        try:
            fn(*args)
        except Exception:
            log.exception("phone listener failed")

    def on_device_connected(self, fn: Callable[[str], None]) -> None:
        self._connected_fns.append(fn)

    def on_event(self, fn: Callable[[str, str, dict], None]) -> None:
        self._event_fns.append(fn)

    # ------------------------------------------------------------------ bridge to the loop

    def _bridge(self, work: Callable[[Gateway], Awaitable[T]], timeout: float) -> T:
        rt = self._running()
        if rt is None:
            raise PhoneError("not_running", "the phone server is not running")
        if threading.current_thread() is rt.thread:
            raise RuntimeError("PhoneLink methods must not be called on the phone server's event loop")
        future = asyncio.run_coroutine_threadsafe(work(rt.gw), rt.loop)  # type: ignore[arg-type]
        try:
            return future.result(timeout)
        except concurrent.futures.TimeoutError:
            future.cancel()
            raise PhoneError("timeout", "no answer in time", retryable=True) from None
        except concurrent.futures.CancelledError:
            raise PhoneError("not_running", "the phone server stopped") from None

    @staticmethod
    def _check_online(gw: Gateway, device_id: str) -> None:
        if not gw.hub.is_connected(device_id):
            raise PhoneError("offline", "the phone is not connected", retryable=True)

    @staticmethod
    async def _send(gw: Gateway, device_id: str, request: Any, data: dict | None, timeout: float) -> m.Res:
        try:
            res = await gw.hub.request(device_id, request, data, timeout=timeout)
        except LinkError as e:
            raise PhoneError(e.code, str(e), retryable=e.code in RETRYABLE_LINK_ERRORS) from None
        gw.controller.record_answer(device_id, res)
        if not res.ok:
            err = res.error
            raise PhoneError(err.code if err else "internal", err.message if err else "",
                             bool(err.retryable) if err else False)
        return res

    @staticmethod
    def _result(res: m.Res) -> dict:
        if isinstance(res.result, dict):
            return res.result
        return {} if res.result is None else {"value": res.result}

    # ------------------------------------------------------------------ the desktop page

    def status(self) -> dict[str, Any]:
        phone = self._config.get().phone
        settings = self._settings()
        rt = self._running()
        pin = rt.pin if rt is not None else None
        if pin is None and settings.tls_cert.is_file():
            try:
                pin = cert_pin(settings.tls_cert)
            except (OSError, ValueError):
                pin = None
        devices = []
        try:
            if rt is not None:
                devices = rt.devices.list()
            elif settings.db_path.is_file():
                devices = Devices(settings, clock=self._clock).list()
        except Exception:
            log.exception("phone devices")
        live: dict[str, dict[str, Any]] = {}
        if rt is not None and devices:
            ids = [d.device_id for d in devices]

            async def snapshot(gw: Gateway) -> dict[str, dict[str, Any]]:
                out = {}
                for device_id in ids:
                    view = gw.status.view(device_id)
                    ctl = gw.controller.state.get(device_id)
                    out[device_id] = {"view": view, "connected": gw.hub.is_connected(device_id),
                                      "locked": bool(ctl and ctl.locked), "lock_reason": ctl.lock_reason if ctl else None,
                                      "revision": ctl.revision if ctl else None}
                return out

            try:
                live = self._bridge(snapshot, 3.0)
            except PhoneError:
                live = {}
        listed = []
        for d in devices:
            info = live.get(d.device_id)
            view = info["view"] if info else {}
            listed.append({
                "device_id": d.device_id, "name": d.name, "app_version": d.app_version,
                "online": bool(info and info["connected"]), "last_seen_at": iso(d.last_seen_at),
                "health": view.get("health", "unknown"), "control_locked": bool(info and info["locked"]),
                "lock_reason": info["lock_reason"] if info else None,
                "revision": info["revision"] if info else None, "program_scene": view.get("program_scene"),
                "sources": view.get("sources", []),
            })
        error = self._error
        if rt is None and self._rt is not None and error is None:
            error = self._rt.error or "the listener stopped"
        return {"enabled": phone.enabled, "running": rt is not None, "error": error,
                "link_url": settings.link_url(), "pair_url": settings.pair_url(), "tls_pin": pin,
                "devices": listed}

    def create_invite(self) -> dict[str, Any]:
        rt = self._running()
        if rt is None:
            raise PhoneError("not_running", "the phone server is not running")
        invite, expires = rt.devices.create_invite()
        name = self._config.get().phone.name or invite.name  # a renamed server needs no restart for its QR
        qr = json.dumps({"name": name, "link_url": invite.link_url, "pair_url": invite.pair_url,
                         "code": invite.code, "tls_pin_sha256": invite.tls_pin_sha256}, separators=(",", ":"))
        return {"code": invite.code, "expires_at": iso(expires), "qr": qr}

    def revoke(self, device_id: str) -> None:
        rt = self._running()
        try:
            devices = rt.devices if rt is not None else Devices(self._settings(), clock=self._clock)
            devices.revoke(device_id)
        except Refused as e:
            raise PhoneError("not_found" if e.status == 404 else e.code, e.message) from None
        with self._online_lock:
            self._online.discard(device_id)
        if rt is not None:
            async def close(gw: Gateway) -> bool:
                return await gw.hub.disconnect(device_id)

            try:
                self._bridge(close, 5.0)
            except PhoneError:
                pass

    # ------------------------------------------------------------------ what the director uses

    def connected_devices(self) -> list[str]:
        if self._running() is None:
            return []
        with self._online_lock:
            return sorted(self._online)

    def publish_file(self, path: Path, kind: AssetKind) -> str:
        try:
            return self._assets().publish(Path(path), kind).id
        except ValueError as e:
            raise PhoneError("bad_request", str(e)) from None
        except OSError as e:
            raise PhoneError("not_found", f"cannot read the file ({type(e).__name__})") from None

    def ensure_assets(self, device_id: str, asset_ids: list[str], timeout: float = 120.0) -> bool:
        registry = self._assets()
        files = {}
        for asset_id in asset_ids:
            f = registry.current(asset_id)
            if f is None:
                raise PhoneError("not_found", f"asset {asset_id} is not published or its file changed")
            files[asset_id] = f

        async def work(gw: Gateway) -> bool:
            self._check_online(gw, device_id)
            missing = gw.controller.missing_assets(device_id, list(files))
            if not missing:
                return True
            session = gw.hub.links[device_id].link_session_id
            loop = asyncio.get_running_loop()
            deadline = loop.time() + timeout
            request = m.AssetsSync(assets=[files[i].entry() for i in missing])
            res = await self._send(gw, device_id, request, None, min(15.0, timeout))
            job_id = res.result.get("job_id") if isinstance(res.result, dict) else None
            if not job_id:  # answered without a job: nothing left to download
                gw.controller.assets_confirmed(device_id, session, missing)
                return True
            job = gw.controller.register_job(device_id, str(job_id), missing)
            try:
                await asyncio.wait_for(job.finished.wait(), max(0.1, deadline - loop.time()))
            except asyncio.TimeoutError:
                log.info("device %s: job %s did not finish in %.0fs", device_id, job_id, timeout)
                return False
            failed = job.failed_ids()
            gw.controller.assets_confirmed(device_id, session, [i for i in missing if i not in failed])
            return bool(job.ok)

        return self._bridge(work, timeout + 5.0)

    def patch(self, device_id: str, ops: list[dict], secrets: dict | None = None, timeout: float = 5.0) -> dict:
        data: dict[str, Any] = {"ops": list(ops)}
        if secrets:
            data["secrets"] = secrets
        return self.request(device_id, "document.patch", data, timeout)

    def request(self, device_id: str, type: str, data: dict | None = None, timeout: float = 5.0) -> dict:
        if not isinstance(type, str) or not type.strip() or len(type) > 64:
            raise PhoneError("bad_request", "invalid request type")

        async def work(gw: Gateway) -> dict:
            self._check_online(gw, device_id)
            return self._result(await self._send(gw, device_id, type, dict(data) if data else None, timeout))

        return self._bridge(work, timeout + 2.0)
