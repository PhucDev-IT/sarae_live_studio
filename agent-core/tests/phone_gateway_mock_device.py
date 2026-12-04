"""A mock Android Live Studio phone speaking Studio Link v1, for the phone gateway tests (ported from the
sarae-ai-live-studio gateway's conformance/mock_device.py).

``MockDevice`` pairs, connects with its token, sends ``hello``, answers ``document.get/put/patch``,
``program.set_scene``, ``status.get`` and ``assets.sync`` from an in-memory document with a revision, emits events and
can simulate disconnects, duplicate deliveries and a local control lock. It keeps an idempotency ledger like the app (a
repeated request id returns the stored ``res`` without running again) and an event buffer for resume. Asset downloads
work like the app's: URLs relative to the link URL, the device bearer token, an interrupted first part resumed with
``Range: bytes=<n>-`` and ``If-Range: "<sha256>"``, and the SHA-256 checked before the file counts.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import ssl as ssl_lib
import time
import uuid
from collections import Counter, deque
from datetime import datetime, timezone
from typing import Any

import httpx
from websockets.asyncio.client import connect as ws_connect
from websockets.exceptions import ConnectionClosed

from urllib.parse import urljoin

from sarae_agent.phone.gateway import codec
from sarae_agent.phone.gateway import models as m

DEFAULT_REQUESTS = ["document.get", "document.patch", "document.put", "program.set_scene", "status.get",
                    "assets.sync", "actions.schedule", "actions.cancel"]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def initial_document() -> m.StudioDocument:
    return m.StudioDocument.model_validate({
        "schema": 1, "revision": 0, "canvas": {"width": 720, "height": 1280, "fps": 30},
        "scenes": [{"id": "main", "name": "Main"}], "program": {"scene_id": "main"},
        "outputs": [{"id": "preview", "kind": "preview"}]})


def first_run_document() -> m.StudioDocument:
    """The app's first-run document (``Templates.firstRun``): scenes ``live`` (empty) and ``standby``, plus one source
    and item of the phone user's own (``my_logo``) that a Sarae server must never touch."""
    return m.StudioDocument.model_validate({
        "schema": 1, "revision": 0, "canvas": {"width": 720, "height": 1280, "fps": 30},
        "sources": [
            {"kind": "color", "id": "standby_bg", "name": "Nền màn chờ", "color": "#FF1F1A17"},
            {"kind": "text", "id": "standby_text", "name": "Chữ màn chờ",
             "text": "Chương trình sẽ bắt đầu trong ít phút",
             "style": {"size_px": 44, "bold": True, "align": "center"}},
            {"kind": "color", "id": "my_logo", "name": "Logo của tôi", "color": "#FFAA3300"}],
        "scenes": [
            {"id": "live", "name": "Trực tiếp", "items": [
                {"id": "my_logo_item", "source_id": "my_logo",
                 "transform": {"x": 20, "y": 20, "width": 120, "height": 120}}]},
            {"id": "standby", "name": "Màn chờ", "items": [
                {"id": "standby_bg_item", "source_id": "standby_bg",
                 "transform": {"x": 0, "y": 0, "width": 720, "height": 1280}},
                {"id": "standby_text_item", "source_id": "standby_text",
                 "transform": {"x": 60, "y": 560, "width": 600, "height": 160}}]}],
        "program": {"scene_id": "standby"},
        "outputs": [{"id": "preview", "kind": "preview"}, {"id": "record", "kind": "record"},
                    {"id": "camera", "kind": "system", "width": 1280, "height": 720, "rotation": 90}]})


class Refusal(Exception):
    def __init__(self, code: str, message: str, details: Any = None):
        super().__init__(message)
        self.code, self.details = code, details


class MockDevice:
    def __init__(self, base_url: str, *, name: str = "Mock phone", app_version: str = "3.0.0",
                 ssl: ssl_lib.SSLContext | None = None, requests: list[str] | None = None,
                 pin_sha256: str | None = None):
        self.base_url = base_url.rstrip("/")
        self.name, self.app_version, self.ssl, self.pin_sha256 = name, app_version, ssl, pin_sha256
        self.requests = list(requests or DEFAULT_REQUESTS)
        self.install_id = str(uuid.uuid4())
        self.device_id: str | None = None
        self.token: str | None = None
        self.refresh_token: str | None = None
        self.link_url: str | None = None
        self.pair_url: str | None = None
        # studio state
        self.document = initial_document()
        self.secrets: dict[str, m.Secret] = {}
        self.locked, self.lock_reason = False, None
        # protocol state
        self.ledger: dict[str, m.Res] = {}
        self.executed: Counter[str] = Counter()
        self.received: list[tuple[str, str]] = []
        self.seq = 0
        self.delivered_seq = 0
        self.buffer: deque[m.Evt] = deque(maxlen=1000)
        self.link_session_id: str | None = None
        self.welcome: m.Welcome | None = None
        self.pongs: list[m.Pong] = []
        self.ws = None
        self.close_code: int | None = None
        self.closed = asyncio.Event()
        self._reader: asyncio.Task | None = None
        # simulation knobs
        self.drop_before_response: set[str] = set()
        self.duplicate_responses = False
        self.duplicate_on_resume = False
        self.conflicts_to_inject = 0
        self.hold_responses = False
        # assets: downloaded files by id (sha256), and whether assets.sync really downloads them
        self.download_assets = True
        self.assets: dict[str, str] = {}
        self.asset_failures: list[tuple[str, str]] = []
        self.asset_bytes: dict[str, bytes] = {}
        self.range_requests: list[tuple[str, int, str | None]] = []
        self.jobs = 0
        self._bg: set[asyncio.Task] = set()

    # ------------------------------------------------------------------ pairing

    def _http(self) -> httpx.AsyncClient:
        verify: Any = self.ssl if self.ssl is not None else True
        return httpx.AsyncClient(verify=verify, timeout=10)

    async def pair(self, code: str, pair_url: str | None = None) -> httpx.Response:
        url = pair_url or self.pair_url or f"{self.base_url}/studio-link/v1/pair"
        body = m.PairRequest(code=code, device=m.DeviceInfo(install_id=self.install_id, name=self.name,
                                                             app_version=self.app_version, os_version="15"))
        async with self._http() as client:
            r = await client.post(url, json=codec.encode(body))
            self._check_pin(r)
        if r.status_code == 200:
            res = m.PairResponse.model_validate(r.json())
            self.device_id, self.token, self.refresh_token = res.device_id, res.token, res.refresh_token
        return r

    async def refresh(self) -> httpx.Response:
        async with self._http() as client:
            r = await client.post(f"{self.base_url}/studio-link/v1/refresh",
                                  json={"refresh_token": self.refresh_token})
            self._check_pin(r)
        if r.status_code == 200:
            res = m.PairResponse.model_validate(r.json())
            self.token, self.refresh_token = res.token, res.refresh_token
        return r

    def _check_pin(self, r: httpx.Response) -> None:
        if not self.pin_sha256:
            return
        stream = r.extensions.get("network_stream")
        obj = stream.get_extra_info("ssl_object") if stream else None
        der = obj.getpeercert(binary_form=True) if obj else None
        if not der or hashlib.sha256(der).hexdigest() != self.pin_sha256.lower():
            raise ssl_lib.SSLError("certificate pin mismatch")

    # ------------------------------------------------------------------ link

    def _ws_url(self) -> str:
        if self.link_url:
            return self.link_url
        scheme, _, rest = self.base_url.partition("://")
        return f"{'wss' if scheme == 'https' else 'ws'}://{rest}/studio-link/v1"

    def hello(self, resume: bool = True) -> m.Hello:
        kwargs: dict[str, Any] = {}
        if resume and self.link_session_id:
            kwargs["resume"] = m.Resume(link_session_id=self.link_session_id, last_seq=self.delivered_seq)
        caps = m.Capabilities(source_kinds=["video_file", "audio_file", "image", "text", "color", "stream"],
                              stream_protocols=["srt"], requests=self.requests, outputs=["preview", "system"])
        return m.Hello(protocols=[1], device_id=self.device_id or "", app_version=self.app_version,
                       capabilities=caps, **kwargs)

    async def open_socket(self, headers: dict[str, str] | None = None, url: str | None = None):
        """Open the WebSocket only (no hello); raises websockets' InvalidStatus when the upgrade is refused."""
        if headers is None:
            headers = {"Authorization": f"Bearer {self.token}"}
        ws = await ws_connect(url or self._ws_url(), additional_headers=headers, ssl=self.ssl, max_size=None,
                              ping_interval=None, open_timeout=10)
        if self.pin_sha256:
            der = ws.transport.get_extra_info("ssl_object").getpeercert(binary_form=True)
            if hashlib.sha256(der).hexdigest() != self.pin_sha256.lower():
                await ws.close()
                raise ssl_lib.SSLError("certificate pin mismatch")
        return ws

    async def connect(self, resume: bool = True) -> m.Welcome:
        ws = await self.open_socket()
        await ws.send(codec.encode_frame(self.hello(resume)))
        welcome = codec.decode_frame(await asyncio.wait_for(ws.recv(), 10))
        if not isinstance(welcome, m.Welcome):
            raise RuntimeError(f"expected welcome, got {welcome.op}")
        resumed = bool(resume and self.link_session_id and welcome.link_session_id == self.link_session_id)
        self.ws, self.welcome, self.close_code = ws, welcome, None
        self.closed = asyncio.Event()
        if resumed:
            again = [e for e in self.buffer if e.seq > self.delivered_seq]
            if self.duplicate_on_resume:
                again = [e for e in self.buffer if e.seq == self.delivered_seq] + again
        else:
            self.seq, self.delivered_seq, again = 0, 0, []
            self.buffer.clear()
        self.link_session_id = welcome.link_session_id
        self._reader = asyncio.ensure_future(self._read(ws, self.closed))
        for evt in again:
            await self._send_evt(evt)
        return welcome

    @property
    def connected(self) -> bool:
        return self.ws is not None and not self.closed.is_set()

    async def drop(self) -> None:
        """Network loss: the socket goes away without a close handshake."""
        ws = self.ws
        if ws is None:
            return
        ws.transport.abort()
        await self._wait_closed()

    async def close(self) -> None:
        if self.ws is not None:
            await self.ws.close()
            await self._wait_closed()

    async def _wait_closed(self) -> None:
        try:
            await asyncio.wait_for(self.closed.wait(), 5)
        except asyncio.TimeoutError:
            pass
        self.ws = None

    async def wait_closed(self, timeout: float = 5) -> int | None:
        await asyncio.wait_for(self.closed.wait(), timeout)
        return self.close_code

    async def _read(self, ws, closed: asyncio.Event) -> None:
        try:
            async for text in ws:
                await self._frame(ws, text)
        except ConnectionClosed:
            pass
        finally:
            if self.ws is ws:
                rcvd = getattr(ws, "close_code", None)
                self.close_code = rcvd if rcvd is not None else 1006
            closed.set()

    async def _frame(self, ws, text: str | bytes) -> None:
        frame = codec.decode_frame(text)
        if isinstance(frame, m.Ping):
            await ws.send(codec.encode_frame(m.Pong(t=frame.t)))
        elif isinstance(frame, m.Pong):
            self.pongs.append(frame)
        elif isinstance(frame, m.Req):
            self.received.append((frame.id, frame.type))
            res = self.ledger.get(frame.id)
            followups: list[tuple[str, dict]] = []
            if res is None:
                res, followups = self._execute(frame)
                self.ledger[frame.id] = res
            if frame.type in self.drop_before_response:
                self.drop_before_response.discard(frame.type)
                ws.transport.abort()
                return
            while self.hold_responses:
                await asyncio.sleep(0.01)
            await ws.send(codec.encode_frame(res))
            if self.duplicate_responses:
                await ws.send(codec.encode_frame(res))
            for etype, data in followups:
                await self.emit(etype, data)

    # ------------------------------------------------------------------ requests

    def _execute(self, req: m.Req) -> tuple[m.Res, list[tuple[str, dict]]]:
        try:
            result, followups = self._apply(req)
            self.executed[req.id] += 1
            return codec.success(req.id, result), followups
        except Refusal as e:
            res = codec.failure(req.id, e.code, str(e))
            if e.details is not None:
                res.error.details = e.details
            return res, []
        except codec.ProtocolError as e:
            return codec.failure(req.id, e.code, str(e)), []

    def _apply(self, req: m.Req) -> tuple[Any, list[tuple[str, dict]]]:
        if req.expires_at:
            exp = datetime.fromisoformat(req.expires_at.replace("Z", "+00:00")).timestamp()
            if exp <= time.time():
                raise Refusal("expired", "request expired")
        if req.type not in self.requests:
            raise Refusal("unsupported", f"unknown request type {req.type}")
        typed, secrets = codec.decode_request(req)
        if req.type in m.MUTATING_REQUESTS:
            if self.locked:
                raise Refusal("control_locked", self.lock_reason or "local control")
            base = getattr(typed, "base_revision", None)
            if self.conflicts_to_inject > 0:
                self.conflicts_to_inject -= 1
                self.local_edit()
            if base is not None and base != self.document.revision:
                raise Refusal("revision_conflict", "document moved on", {"revision": self.document.revision})
        if isinstance(typed, m.DocumentGet):
            return {"document": codec.encode(self.document)}, []
        if isinstance(typed, m.StatusGet):  # the app answers StatusResult {snapshot}
            return {"snapshot": codec.encode(self.snapshot())}, []
        if isinstance(typed, m.DocumentPut):
            self.secrets.update(secrets)
            return self._commit(typed.document.model_copy(deep=True))
        if isinstance(typed, m.DocumentPatch):  # secrets are kept only when the change is applied (§12a)
            result = self._commit(self._patched(typed.ops))
            self.secrets.update(secrets)
            return result
        if isinstance(typed, m.SetProgramScene):
            if not any(s.id == typed.scene_id for s in self.document.scenes):
                raise Refusal("not_found", f"no scene {typed.scene_id}")
            doc = self.document.model_copy(deep=True)
            program: dict[str, Any] = {"scene_id": typed.scene_id}
            if typed.transition is not None:
                program["transition"] = codec.encode(typed.transition)
            doc.program = m.Program.model_validate(program)
            result = self._commit(doc)
            return result[0], result[1] + [("program.changed", {"scene_id": typed.scene_id})]
        if isinstance(typed, m.ScheduleActions):
            doc = self.document.model_copy(deep=True)
            ids = {a.id for a in typed.actions}
            doc.actions = [a for a in doc.actions if a.id not in ids] + list(typed.actions)
            return self._commit(doc)
        if isinstance(typed, m.CancelActions):
            doc = self.document.model_copy(deep=True)
            doc.actions = [a for a in doc.actions if a.id not in set(typed.ids)]
            return self._commit(doc)
        if isinstance(typed, m.AssetsSync):
            self.jobs += 1
            job_id = f"job_{self.jobs}"
            task = asyncio.ensure_future(self._download(job_id, list(typed.assets)))
            self._bg.add(task)
            task.add_done_callback(self._bg.discard)
            return {"job_id": job_id}, []
        return {}, []

    async def _download(self, job_id: str, entries: list[m.AssetEntry]) -> None:
        """Fetch each asset with the device token (first half, then the rest with Range/If-Range, as after an
        interrupted download), verify its SHA-256, report job.progress / job.done."""
        await asyncio.sleep(0)
        total = sum(e.size for e in entries)
        done, failed = 0, []
        await self.emit("job.progress", {"job_id": job_id, "done_bytes": 0, "total_bytes": total})
        for e in entries:
            if not self.download_assets or self.assets.get(e.id) == e.sha256:
                self.assets[e.id] = e.sha256
                done += e.size
                continue
            try:
                data, code = await self._fetch(e)
            except Exception as ex:  # noqa: BLE001 - reported as a failed job
                data, code = None, "asset_unavailable"
                self.asset_failures.append((e.id, type(ex).__name__))
            if data is None:
                failed.append({"id": e.id, "code": code})
                continue
            self.assets[e.id] = e.sha256
            self.asset_bytes[e.id] = data
            done += len(data)
            await self.emit("job.progress", {"job_id": job_id, "done_bytes": done, "total_bytes": total})
        data_out: dict[str, Any] = {"job_id": job_id, "ok": not failed}
        if failed:
            data_out["error"] = {"code": failed[0]["code"], "message": "download failed", "retryable": True,
                                 "details": {"failed": failed, "insufficient_space": False}}
        await self.emit("job.done", data_out)

    def resolve(self, url: str) -> str:
        """Asset URLs may be relative to the link URL (on the profile's origin)."""
        return urljoin(self.base_url + "/studio-link/v1", url)

    async def _fetch(self, e: m.AssetEntry) -> tuple[bytes | None, str]:
        url = self.resolve(e.url)
        if not url.startswith(self.base_url + "/"):
            self.asset_failures.append((e.id, "origin"))
            return None, "bad_request"
        auth = dict(e.headers) if e.headers else {"Authorization": f"Bearer {self.token}"}
        async with self._http() as client:
            half = e.size // 2
            if half > 0:
                first = await client.get(url, headers={**auth, "Range": f"bytes=0-{half - 1}"})
                self._check_pin(first)
                self.range_requests.append((e.id, first.status_code, first.headers.get("content-range")))
                part = first.content if first.status_code == 206 else b""
                rest = await client.get(url, headers={**auth, "Range": f"bytes={len(part)}-",
                                                      "If-Range": f'"{e.sha256}"'})
                self.range_requests.append((e.id, rest.status_code, rest.headers.get("content-range")))
                if rest.status_code == 206:
                    data = part + rest.content
                elif rest.status_code == 200:
                    data = rest.content
                else:
                    self.asset_failures.append((e.id, str(rest.status_code)))
                    return None, "asset_unavailable"
            else:
                r = await client.get(url, headers=auth)
                if r.status_code != 200:
                    self.asset_failures.append((e.id, str(r.status_code)))
                    return None, "asset_unavailable"
                data = r.content
        if len(data) != e.size or hashlib.sha256(data).hexdigest() != e.sha256:
            self.asset_failures.append((e.id, "checksum"))
            return None, "checksum_mismatch"
        return data, ""

    def run_action(self, action_id: str) -> None:
        """Run a scheduled action now (as the app's scheduler would at its time) and drop it."""
        action = next(a for a in self.document.actions if a.id == action_id)
        doc = self.document.model_copy(deep=True)
        doc.actions = [a for a in doc.actions if a.id != action_id]
        self.document = doc
        command = action.command
        if isinstance(command, m.DocumentPatch):
            self._commit(self._patched(command.ops))
        elif isinstance(command, m.SetProgramScene):
            doc = self.document.model_copy(deep=True)
            doc.program = m.Program(scene_id=command.scene_id)
            self._commit(doc)

    def _commit(self, doc: m.StudioDocument) -> tuple[dict, list[tuple[str, dict]]]:
        revision = self.document.revision + 1
        data = codec.encode(doc)
        data["revision"] = revision
        self.document = m.StudioDocument.model_validate(data)
        return {"revision": revision}, [("document.changed", {"revision": revision, "origin": "remote"})]

    def _patched(self, ops: list) -> m.StudioDocument:
        d = copy.deepcopy(codec.encode(self.document))
        d.setdefault("sources", [])
        d.setdefault("scenes", [])

        def scene(sid: str) -> dict:
            for s in d["scenes"]:
                if s["id"] == sid:
                    return s
            raise Refusal("not_found", f"no scene {sid}")

        def item(sid: str, iid: str) -> dict:
            for it in scene(sid).setdefault("items", []):
                if it["id"] == iid:
                    return it
            raise Refusal("not_found", f"no item {iid}")

        def upsert(rows: list, value: dict) -> None:
            for i, row in enumerate(rows):
                if row["id"] == value["id"]:
                    rows[i] = value
                    return
            rows.append(value)

        def source(src_id: str) -> dict:
            for s in d["sources"]:
                if s["id"] == src_id:
                    return s
            raise Refusal("not_found", f"no source {src_id}")

        for op in ops:
            o = codec.encode(op)
            kind = o["op"]
            # same semantics as the Kotlin StudioReducer: upserts replace in place, removes need the object
            if kind == "source.upsert":
                upsert(d["sources"], o["source"])
            elif kind == "source.remove":
                source(o["source_id"])
                users = [sc["id"] for sc in d["scenes"] for it in sc.get("items", [])
                         if it["source_id"] == o["source_id"]]
                if users:
                    raise Refusal("invalid_document", f"source {o['source_id']} is used in scene {users[0]}")
                d["sources"] = [s for s in d["sources"] if s["id"] != o["source_id"]]
            elif kind == "scene.upsert":
                upsert(d["scenes"], o["scene"])
            elif kind == "scene.remove":
                scene(o["scene_id"])
                if (d.get("program") or {}).get("scene_id") == o["scene_id"]:
                    raise Refusal("invalid_document", f"scene {o['scene_id']} is on program")
                d["scenes"] = [s for s in d["scenes"] if s["id"] != o["scene_id"]]
            elif kind == "item.upsert":
                items = scene(o["scene_id"]).setdefault("items", [])
                index = o.get("index")
                if index is None and any(i["id"] == o["item"]["id"] for i in items):
                    upsert(items, o["item"])
                else:
                    items[:] = [i for i in items if i["id"] != o["item"]["id"]]
                    items.insert(len(items) if index is None else index, o["item"])
            elif kind == "item.remove":
                item(o["scene_id"], o["item_id"])
                items = scene(o["scene_id"]).setdefault("items", [])
                items[:] = [i for i in items if i["id"] != o["item_id"]]
            elif kind == "item.set":
                it = item(o["scene_id"], o["item_id"])
                it.update({k: v for k, v in o.items() if k in {"visible", "transform", "opacity"}})
            elif kind == "text.set":
                if source(o["source_id"]).get("kind") != "text":
                    raise Refusal("bad_request", f"source {o['source_id']} is not a text source")
                source(o["source_id"])["text"] = o["text"]
            elif kind == "audio.set":
                audio = source(o["source_id"]).setdefault("audio", {})
                audio.update({k: v for k, v in o.items() if k in {"gain", "muted", "offset_ms", "monitor"}})
        known = {s["id"] for s in d["sources"]}
        for sc in d["scenes"]:
            for it in sc.get("items", []):
                if it["source_id"] not in known:
                    raise Refusal("invalid_document", f"item {it['id']} uses unknown source {it['source_id']}")
        return m.StudioDocument.model_validate(d)

    # ------------------------------------------------------------------ events

    async def _send_evt(self, evt: m.Evt) -> None:
        if self.ws is None or self.closed.is_set():
            return
        try:
            await self.ws.send(codec.encode_frame(evt))
            self.delivered_seq = max(self.delivered_seq, evt.seq)
        except ConnectionClosed:
            pass

    async def emit(self, event_type: str, data: dict) -> int:
        """Queue an event (sent now when connected, else on resume)."""
        self.seq += 1
        evt = m.Evt(seq=self.seq, type=event_type, data=data, at=now_iso())
        self.buffer.append(evt)
        await self._send_evt(evt)
        return self.seq

    async def resend(self, seq: int) -> None:
        """Deliver an already-sent event again (duplicate delivery)."""
        for evt in self.buffer:
            if evt.seq == seq:
                await self._send_evt(evt)

    def snapshot(self, health: str = "healthy") -> m.StatusSnapshot:
        return m.StatusSnapshot.model_validate({
            "revision": self.document.revision,
            "program_scene": self.document.program.scene_id if self.document.program else None,
            "health": health, "sources": [{"id": s.id, "kind": s.kind, "state": "active"}
                                          for s in self.document.sources],
            "outputs": [{"id": "preview", "state": "running", "fps": 30.0}],
            "clock": {"program_ms": 1000, "utc": now_iso()}, "control_locked": self.locked,
            "device": {"battery_pct": 80, "decoders_in_use": 1}})

    async def emit_status(self, health: str = "healthy") -> int:
        return await self.emit("status", {"snapshot": codec.encode(self.snapshot(health))})

    async def set_lock(self, locked: bool, reason: str | None = "Panic pressed on the device") -> int:
        self.locked, self.lock_reason = locked, reason if locked else None
        data: dict[str, Any] = {"locked": locked}
        if locked and reason:
            data["reason"] = reason
        return await self.emit("control.lock", data)

    def local_edit(self) -> None:
        """A change made on the phone: the revision moves on."""
        data = codec.encode(self.document)
        data["revision"] = self.document.revision + 1
        self.document = m.StudioDocument.model_validate(data)
