"""The phone plays the LIVE video (config.audio.voice_output = "phone"): the director's video half.

VirtualObs (obs/virtual.py) keeps the Studio's video clock exactly as without OBS: which file, playing or not, which
second, at what level. Instead of decoding it to a virtual camera, PhoneFeed makes every connected Android Live Studio
phone play the ORIGINAL file itself (synced to the phone as an asset, full quality) on that clock, with Studio Link
control requests only. Nothing is encoded or streamed, and nothing here buffers: a change of the clock reaches the
phone as one request.

What Studio owns on a phone (ids prefixed ``sarae.``; the user's own scenes, sources and items are never touched):

* scene ``sarae.live`` ("Sarae LIVE"), put on program when the phone connects (unless the phone's user holds the
  control lock; then nothing is sent until it is released);
* two ``video_file`` slots ``sarae.video.a`` / ``sarae.video.b`` with items ``sarae.item.video.a`` / ``.b`` covering
  the whole canvas (fit ``cover``: the 9:16 frame is filled, extra edges cut, like the virtual camera);
* the voice ``audio_file`` ``sarae.voice`` with item ``sarae.item.voice`` (phone/voice.py).

A new file goes to the idle slot, under the picture on air and already heard (the old one is muted at that moment),
so its first words are never cut; the old picture stays on top until the new slot reports ``active`` (its first
frame is on screen), then it is hidden: no black gap. Pause/play/seek/stop of the clock become ``source.control`` on
the slot on air; a seek is a cursor jump against the elapsed wall time. The level (voice ducking, mute) becomes
``audio.set gain``. A file not on the phone yet is synced first (``assets.sync``) while the old picture stays.

Android facts this relies on (F:/Coder/android-live-studio):
* a ``video_file`` source decodes while it is in the program scene, visible or not; it is heard only while its item
  is visible (engine DecoderBudget.kt:459-471, PlanBuilder.kt:403-411);
* changing a source's playlist restarts its worker from 0 and keeps its paused flag; the same playlist again changes
  nothing (SourceNodes.kt:118-130), hence an explicit ``restart`` when a slot gets the file it already had;
* ``active`` is reported when the first frame is rendered, ``ended`` when the last clip ends without loop, and the
  layer keeps its last frame (MediaWorker.kt:378-381, 492-496, 37);
* ``seek`` and ``play`` start a paused worker again; ``pause`` keeps the frame (MediaWorker.kt:181-203).
"""
from __future__ import annotations

import itertools
import logging
import threading
import time
from pathlib import Path
from typing import Any, Callable

from sarae_agent.phone.api import PhoneError, PhoneLink, phone_link

log = logging.getLogger("sarae.phone")

SCENE = "sarae.live"
SCENE_NAME = "Sarae LIVE"
SLOT_SOURCES = {"a": "sarae.video.a", "b": "sarae.video.b"}
SLOT_ITEMS = {"a": "sarae.item.video.a", "b": "sarae.item.video.b"}
VOICE_SOURCE = "sarae.voice"
VOICE_ITEM = "sarae.item.voice"

PLAYING, PAUSED, STOPPED, ENDED, NONE = ("OBS_MEDIA_STATE_PLAYING", "OBS_MEDIA_STATE_PAUSED",
                                         "OBS_MEDIA_STATE_STOPPED", "OBS_MEDIA_STATE_ENDED", "OBS_MEDIA_STATE_NONE")
TICK_SECONDS = 0.1         # a device follows the clock this often (and at once when VirtualObs pokes it)
DEVICE_SCAN_SECONDS = 1.0  # connected phones are listed this often (and on every connect)
SEEK_SLACK_MS = 750        # the clock this far from where it should be: the operator sought, or a restart
RESTART_MS = 300           # a start this close to 0 is a restart, not a seek
SWAP_TIMEOUT = 4.0         # the new slot never said "active" (studio not started on the phone): show it anyway
POLL_AFTER = 0.3           # no "active" event this long after the change: read status.get (events can coalesce)
POLL_EVERY = 0.4
FAILED_RETRY = 5.0
HOLD_SECONDS = 1.0        # sought while paused: the frame of the new second shows, then it is held
RETRY_MIN, RETRY_MAX = 1.0, 10.0
SYNC_RETRY = 10.0          # a file that did not sync is tried again this long after
VIDEO_SYNC_TIMEOUT = 1800.0
SYNC_IDLE_EXIT = 30.0


def _gain(target) -> float:
    return max(0.0, min(1.0, float(getattr(target, "gain", 1.0) or 0.0)))


def _asset_of(uri: str | None) -> str | None:
    return uri[len("asset://"):] if isinstance(uri, str) and uri.startswith("asset://") else None


def _name(path: str | None) -> str | None:
    return Path(path).name if path else None


# --- one dispatcher per PhoneLink ------------------------------------------------------------------
class _Hub:
    """Registers once on the PhoneLink (it has no "remove listener") and fans events out to the feed, the voice and
    the asset syncer, which come and go with the output mode. Also remembers each phone's control lock."""

    def __init__(self, link: PhoneLink):
        self.link = link
        self._lock = threading.Lock()
        self._subscribers: list[Any] = []
        self._locked: dict[str, bool] = {}
        self.syncer = AssetSyncer(link)
        self.subscribe(self.syncer)
        link.on_device_connected(self._connected)
        link.on_event(self._event)

    def subscribe(self, subscriber) -> None:
        with self._lock:
            if subscriber not in self._subscribers:
                self._subscribers.append(subscriber)

    def unsubscribe(self, subscriber) -> None:
        with self._lock:
            if subscriber in self._subscribers:
                self._subscribers.remove(subscriber)

    def set_locked(self, device_id: str, locked: bool) -> None:
        with self._lock:
            self._locked[device_id] = bool(locked)

    def is_locked(self, device_id: str) -> bool:
        with self._lock:
            known = self._locked.get(device_id)
        if known is not None:
            return known
        try:  # not told yet on this link: the gateway's view
            for device in self.link.status().get("devices") or []:
                if device.get("device_id") == device_id:
                    locked = bool(device.get("control_locked"))
                    self.set_locked(device_id, locked)
                    return locked
        except Exception:  # noqa: BLE001 - unknown counts as unlocked; a refused request says otherwise
            return False
        self.set_locked(device_id, False)  # until a control.lock event or a refusal says otherwise
        return False

    def _connected(self, device_id: str) -> None:
        with self._lock:
            self._locked.pop(device_id, None)  # read again from the phone
            subscribers = list(self._subscribers)
        for subscriber in subscribers:
            try:
                subscriber.on_device_connected(device_id)
            except Exception:  # noqa: BLE001 - one listener never stops the others
                log.exception("Phone connect listener failed")

    def _event(self, device_id: str, event_type: str, data: dict) -> None:
        data = data if isinstance(data, dict) else {}
        if event_type == "control.lock":
            self.set_locked(device_id, bool(data.get("locked")))
        elif event_type == "status":
            snapshot = data.get("snapshot") if isinstance(data.get("snapshot"), dict) else data
            if "control_locked" in snapshot:
                self.set_locked(device_id, bool(snapshot.get("control_locked")))
        with self._lock:
            subscribers = list(self._subscribers)
        for subscriber in subscribers:
            try:
                subscriber.on_phone_event(device_id, event_type, data)
            except Exception:  # noqa: BLE001
                log.exception("Phone event listener failed")


_hub_lock = threading.Lock()
_hub: _Hub | None = None


def hub(config) -> _Hub:
    """The dispatcher of the process-wide PhoneLink (a new one when tests install another link)."""
    global _hub
    link = phone_link(config)
    with _hub_lock:
        if _hub is None or _hub.link is not link:
            _hub = _Hub(link)
        return _hub


def presync(config, paths: list[Path]) -> None:
    """A LIVE session starts on the phone: its video files, in this order (current and next first), go to every
    connected phone in the background, and to a phone that connects later. ``[]`` drops what is still queued.
    Returns at once; never raises."""
    try:
        hub(config).syncer.set_session([str(Path(p)) for p in paths])
    except Exception:  # noqa: BLE001 - the feed syncs each file when it is needed anyway
        log.exception("Phone pre-sync could not start")


# --- files on the phones ---------------------------------------------------------------------------
class AssetSyncer:
    """Publishes local files (asset ids from PhoneLink) and keeps track of which ones each phone has in its current
    link session. Two lanes per phone: ``urgent`` (the file the clock needs now) and ``background`` (the session's
    files, in order), so a long pre-sync never delays the video on air."""

    def __init__(self, link: PhoneLink):
        self._link = link
        self._cond = threading.Condition()
        self._published: dict[str, tuple[int, int, str]] = {}  # path -> (size, mtime_ns, asset id)
        self._paths: dict[str, str] = {}                        # asset id -> path
        self._synced: dict[str, set[str]] = {}                  # device -> asset ids on the phone
        self._queues: dict[tuple[str, str], list[str]] = {}     # (device, lane) -> paths
        self._busy: dict[str, set[str]] = {}                    # device -> paths being synced
        self._errors: dict[tuple[str, str], tuple[str, float]] = {}  # (device, path) -> (error, retry at)
        self._threads: dict[tuple[str, str], threading.Thread] = {}
        self._session: list[str] = []
        self.listeners: list[Callable[[str], None]] = []  # called with the device after each file
        self.inline = False  # tests: sync in the calling thread
        self.clock: Callable[[], float] = time.monotonic

    # --- ids ---------------------------------------------------------------------------------
    @staticmethod
    def _stat(path: str) -> tuple[int, int] | None:
        try:
            stat = Path(path).stat()
        except OSError:
            return None
        return stat.st_size, stat.st_mtime_ns

    def asset_id(self, path: str) -> str | None:
        """The asset id of a file published before and unchanged since (no hashing here)."""
        with self._cond:
            known = self._published.get(path)
        if known is None:
            return None
        return known[2] if self._stat(path) in (known[:2], None) else None

    def path_of(self, asset_id: str | None) -> str | None:
        with self._cond:
            return self._paths.get(asset_id) if asset_id else None

    def publish(self, path: str, kind: str = "video") -> str:
        known = self.asset_id(path)
        if known is not None:
            return known
        stat = self._stat(path)
        asset = self._link.publish_file(Path(path), kind)
        with self._cond:
            if stat is not None:
                self._published[path] = (*stat, asset)
            self._paths[asset] = path
        return asset

    def synced(self, device_id: str, path: str) -> str | None:
        asset = self.asset_id(path)
        with self._cond:
            return asset if asset is not None and asset in self._synced.get(device_id, set()) else None

    def has(self, device_id: str, asset_id: str) -> bool:
        with self._cond:
            return asset_id in self._synced.get(device_id, set())

    # --- requests ----------------------------------------------------------------------------
    def request(self, device_id: str, path: str, *, urgent: bool = True) -> None:
        """Make sure ``path`` reaches the phone (no-op when it is there, queued or on its way)."""
        if self.synced(device_id, path) is not None:
            return
        lane = "urgent" if urgent else "background"
        with self._cond:
            error = self._errors.get((device_id, path))
            if error is not None and self.clock() < error[1]:
                return
            if path in self._busy.get(device_id, set()):
                return
            queue = self._queues.setdefault((device_id, lane), [])
            if path in queue:
                return
            if urgent:
                for other in self._queues.get((device_id, "background"), []):
                    if other == path:
                        self._queues[(device_id, "background")].remove(other)
                        break
            queue.append(path)
            self._cond.notify_all()
        if self.inline:
            self._drain(device_id, lane)
        else:
            self._ensure_thread(device_id, lane)

    def set_session(self, paths: list[str]) -> None:
        with self._cond:
            self._session = list(dict.fromkeys(paths))
            for key in [k for k in self._queues if k[1] == "background"]:
                self._queues[key] = []
            devices = list(self._synced)
        for device in self._online(devices):
            self._queue_session(device)

    def _online(self, devices: list[str]) -> list[str]:
        try:
            connected = set(self._link.connected_devices())
        except Exception:  # noqa: BLE001
            return []
        return [d for d in dict.fromkeys(devices + sorted(connected)) if d in connected]

    def _queue_session(self, device_id: str) -> None:
        with self._cond:
            session = list(self._session)
        for path in session:
            self.request(device_id, path, urgent=False)

    # --- hub listener ----------------------------------------------------------------------
    def on_device_connected(self, device_id: str) -> None:
        # A new link session: the gateway sends assets.sync again (instant for files the phone keeps).
        with self._cond:
            self._synced[device_id] = set()
            for key in [k for k in self._errors if k[0] == device_id]:
                del self._errors[key]
        self._queue_session(device_id)

    def on_phone_event(self, device_id: str, event_type: str, data: dict) -> None:
        if event_type == "asset.missing":
            with self._cond:
                self._synced.get(device_id, set()).discard(str(data.get("asset_id") or ""))

    # --- lanes -------------------------------------------------------------------------------
    def _ensure_thread(self, device_id: str, lane: str) -> None:
        with self._cond:
            thread = self._threads.get((device_id, lane))
            if thread is not None and thread.is_alive():
                return
            thread = threading.Thread(target=self._run, args=(device_id, lane), daemon=True,
                                      name=f"phone-sync-{lane}")
            self._threads[(device_id, lane)] = thread
        thread.start()

    def _run(self, device_id: str, lane: str) -> None:
        while True:
            with self._cond:
                deadline = self.clock() + SYNC_IDLE_EXIT
                while not self._queues.get((device_id, lane)):
                    remaining = deadline - self.clock()
                    if remaining <= 0:
                        self._threads.pop((device_id, lane), None)
                        return
                    self._cond.wait(min(remaining, 5.0))
            self._drain(device_id, lane, once=True)

    def _drain(self, device_id: str, lane: str, once: bool = False) -> None:
        while True:
            with self._cond:
                queue = self._queues.get((device_id, lane))
                if not queue:
                    return
                path = queue.pop(0)
                self._busy.setdefault(device_id, set()).add(path)
            try:
                self._sync_one(device_id, path)
            finally:
                with self._cond:
                    self._busy.get(device_id, set()).discard(path)
                    self._cond.notify_all()
                for listener in list(self.listeners):
                    try:
                        listener(device_id)
                    except Exception:  # noqa: BLE001
                        log.exception("Phone sync listener failed")
            if once:
                return

    def _sync_one(self, device_id: str, path: str) -> None:
        started = self.clock()
        try:
            asset = self.publish(path, "video")
            if self.has(device_id, asset):
                return
            if not self._link.ensure_assets(device_id, [asset], timeout=VIDEO_SYNC_TIMEOUT):
                raise PhoneError("asset_unavailable", "the phone did not confirm the file")
        except PhoneError as exc:
            self._failed(device_id, path, exc.code if not exc.message else f"{exc.code}: {exc.message}")
            if exc.code == "offline":
                with self._cond:  # queued again when it connects
                    for key in [k for k in self._queues if k[0] == device_id]:
                        self._queues[key] = []
            return
        except Exception as exc:  # noqa: BLE001 - a file gone from the library, a hashing error
            self._failed(device_id, path, f"{type(exc).__name__}: {exc}"[:200])
            return
        with self._cond:
            self._synced.setdefault(device_id, set()).add(asset)
            self._errors.pop((device_id, path), None)
        log.info("Phone %s has %s (%d ms)", device_id, _name(path), int((self.clock() - started) * 1000))

    def _failed(self, device_id: str, path: str, error: str) -> None:
        log.warning("Phone %s did not get %s: %s", device_id, _name(path), error)
        with self._cond:
            self._errors[(device_id, path)] = (error[:200], self.clock() + SYNC_RETRY)

    def status(self, device_id: str) -> dict:
        with self._cond:
            busy = sorted(self._busy.get(device_id, set()))
            queued = sum(len(self._queues.get((device_id, lane), [])) for lane in ("urgent", "background"))
            errors = [(p, e[0]) for (d, p), e in self._errors.items() if d == device_id]
            synced = len(self._synced.get(device_id, set()))
        return {"syncing": [_name(p) for p in busy], "queued": queued, "synced": synced,
                "sync_error": ({"file": _name(errors[-1][0]), "error": errors[-1][1]} if errors else None)}


# --- one phone -------------------------------------------------------------------------------------
class _Slot:
    def __init__(self, key: str):
        self.key = key
        self.source = SLOT_SOURCES[key]
        self.item = SLOT_ITEMS[key]
        self.exists = False     # source and item are on the phone
        self.asset: str | None = None
        self.visible = False
        self.paused = False     # paused by us (stand-by)
        self.muted = False
        self.gain: float | None = None
        self.audio_extra = {"offset_ms": 0, "monitor": False}
        self.state = "idle"     # the phone's source state
        self.state_at = 0.0
        self.error: str | None = None


class _Device:
    def __init__(self, feed: "PhoneFeed", device_id: str):
        self.feed = feed
        self.id = device_id
        self.slots = {key: _Slot(key) for key in SLOT_SOURCES}
        self.current: str | None = None
        self.incoming: str | None = None
        self.incoming_since = 0.0
        self.incoming_rev = 0
        self.polled_at = 0.0
        self.failed_retry_at = 0.0
        self.pause_when_active = False
        self.hold_at: float | None = None
        self.need_setup = True
        self.claim_program = True
        self.online = True
        self.locked = False
        self.blacked = False
        self.canvas = (720, 1280)
        self.last: tuple | None = None  # (path, state, cursor_ms, wall) of the clock last followed
        self.waiting_for: str | None = None  # file being synced before it can play
        self.error: str | None = None
        self.retry_at = 0.0
        self.backoff = RETRY_MIN
        self.applied_ms: int | None = None
        self.state_lock = threading.Lock()
        self.wake = threading.Event()
        self.thread: threading.Thread | None = None

    # --- requests ----------------------------------------------------------------------------
    @property
    def link(self) -> PhoneLink:
        return self.feed._hub.link

    def _patch(self, ops: list[dict]) -> int:
        started = self.feed._clock()
        result = self.link.patch(self.id, ops) or {}
        self.applied_ms = int((self.feed._clock() - started) * 1000)
        revision = result.get("revision") if isinstance(result, dict) else None
        return int(revision) if isinstance(revision, int) else 0

    def _control(self, slot: _Slot, action: str, position_ms: int | None = None) -> None:
        data: dict = {"source_id": slot.source, "action": action}
        if position_ms is not None:
            data["position_ms"] = int(max(0, position_ms))
        self.link.request(self.id, "source.control", data)

    def _item(self, slot: _Slot, visible: bool) -> dict:
        width, height = self.canvas
        return {"id": slot.item, "source_id": slot.source, "visible": visible, "opacity": 1.0,
                "transform": {"x": 0, "y": 0, "width": width, "height": height, "rotation": 0, "fit": "cover"}}

    def _voice_item(self) -> dict:
        width, height = self.canvas
        return {"id": VOICE_ITEM, "source_id": VOICE_SOURCE, "visible": True, "opacity": 1.0,
                "transform": {"x": 0, "y": 0, "width": width, "height": height}}

    # --- loop ----------------------------------------------------------------------------------
    def step(self, now: float) -> None:
        if not self.online or now < self.retry_at:
            return
        hub = self.feed._hub
        if hub.is_locked(self.id):
            if not self.locked:
                log.info("Phone %s is under local control: Studio sends nothing until it is released", self.id)
            self.locked = True
            return
        if self.locked:  # released: bring it back, program scene included
            self.locked = False
            self.need_setup = self.claim_program = True
        try:
            if self.need_setup:
                self._setup()
                if self.locked:
                    return
            self.error = None  # a failed new slot sets it again while it stays failed
            self._follow(self.feed._target(), now)
            self.backoff = RETRY_MIN
        except PhoneError as exc:
            if exc.code == "control_locked":
                hub.set_locked(self.id, True)
                self.locked = True
                return
            if exc.code == "offline":
                self.online = False
            self._failed(now, f"{exc.code}: {exc.message}" if exc.message else exc.code)
        except Exception as exc:  # noqa: BLE001 - never into VirtualObs; tried again
            log.exception("Phone %s: following the video failed", self.id)
            self._failed(now, f"{type(exc).__name__}: {exc}"[:200])

    def _failed(self, now: float, error: str) -> None:
        if error != self.error:
            log.warning("Phone %s: %s", self.id, error)
        self.error = error[:200]
        self.retry_at = now + self.backoff
        self.backoff = min(RETRY_MAX, self.backoff * 2)
        self.need_setup = True  # what the phone has may differ from what was assumed

    # --- setup -------------------------------------------------------------------------------
    def _setup(self) -> None:
        """Read what the phone has and add what is missing (idempotent upserts only; never document.put)."""
        doc = (self.link.request(self.id, "document.get") or {}).get("document") or {}
        try:
            snapshot = (self.link.request(self.id, "status.get") or {}).get("snapshot") or {}
        except PhoneError as exc:
            if exc.code in ("offline", "control_locked"):
                raise
            snapshot = {}
        if snapshot.get("control_locked"):
            self.feed._hub.set_locked(self.id, True)
            self.locked = True
            return
        canvas = doc.get("canvas") or {}
        self.canvas = (int(canvas.get("width") or 720), int(canvas.get("height") or 1280))
        sources = {s.get("id"): s for s in doc.get("sources") or [] if isinstance(s, dict)}
        scene = next((s for s in doc.get("scenes") or [] if isinstance(s, dict) and s.get("id") == SCENE), None)
        items = {i.get("id"): i for i in (scene or {}).get("items") or [] if isinstance(i, dict)}
        order = [i.get("id") for i in (scene or {}).get("items") or [] if isinstance(i, dict)]
        states = {s.get("id"): s.get("state") for s in snapshot.get("sources") or [] if isinstance(s, dict)}
        missing: list[dict] = []
        for slot in self.slots.values():
            source = sources.get(slot.source)
            playlist = (source or {}).get("playlist") or []
            if source is None or source.get("kind") != "video_file" or not playlist:
                slot.exists, slot.asset, slot.visible, slot.gain = False, None, False, None
                continue
            audio = source.get("audio") or {}
            slot.exists, slot.asset = True, _asset_of(playlist[0])
            slot.gain = float(audio.get("gain", 1.0))
            slot.muted = bool(audio.get("muted", False))
            slot.audio_extra = {"offset_ms": int(audio.get("offset_ms", 0) or 0),
                                "monitor": bool(audio.get("monitor", False))}
            if slot.source in states:
                with self.state_lock:
                    slot.state, slot.state_at = str(states[slot.source]), self.feed._clock()
            item = items.get(slot.item)
            if item is None:
                missing.append({"op": "item.upsert", "scene_id": SCENE, "item": self._item(slot, False), "index": 0})
                slot.visible = False
            else:
                slot.visible = bool(item.get("visible", True))
        if VOICE_SOURCE in sources and VOICE_ITEM not in items:
            missing.append({"op": "item.upsert", "scene_id": SCENE, "item": self._voice_item()})
        if scene is None:
            ops = [{"op": "scene.upsert", "scene": {"id": SCENE, "name": SCENE_NAME,
                                                     "items": [op["item"] for op in missing]}}]
        else:
            ops = missing
        visible = [s for s in self.slots.values() if s.exists and s.visible]
        if len(visible) > 1:  # keep the picture on top
            visible.sort(key=lambda s: order.index(s.item) if s.item in order else -1)
            for slot in visible[:-1]:
                ops.append({"op": "item.set", "scene_id": SCENE, "item_id": slot.item, "visible": False})
                slot.visible = False
            visible = visible[-1:]
        if ops:
            self._patch(ops)
        self.current = visible[0].key if visible else None
        if self.incoming is not None and not self.slots[self.incoming].exists:
            self.incoming = None
        program = (doc.get("program") or {}).get("scene_id")
        if self.claim_program and program != SCENE:
            self.link.request(self.id, "program.set_scene",
                              {"scene_id": SCENE, "transition": {"kind": "cut", "duration_ms": 0}})
            log.info("Phone %s: program scene set to %s", self.id, SCENE)
        self.claim_program = False
        self.need_setup = False
        self.last = None  # follow the clock from scratch
        self.hold_at = None
        self.blacked = False

    # --- following the clock -------------------------------------------------------------------
    def _follow(self, target, now: float) -> None:
        if target is None or not getattr(target, "path", None):
            return
        path, state = str(target.path), target.state
        if state == STOPPED:
            self._blackout()
            self.last = (path, state, target.cursor_ms, now)
            return
        syncer = self.feed._hub.syncer
        want = syncer.asset_id(path)
        if want is None or not syncer.has(self.id, want):
            syncer.request(self.id, path)  # needed now (and the hash for asset_id)
            want = syncer.asset_id(path)
        if state == NONE:  # the engine is between "new file" and "restart": prepare, change nothing yet
            return
        current = self.slots[self.current] if self.current else None
        if self.incoming is not None and (want is None or self.slots[self.incoming].asset != want):
            self._cancel_incoming()
        if self.incoming is not None:
            self._await_incoming(target, now)
        elif current is not None and current.exists and want is not None and current.asset == want:
            self.waiting_for = None
            self._control_current(current, target, now)
        elif want is not None and syncer.has(self.id, want):
            self.waiting_for = None
            self._start_incoming(want, target, now)
        else:
            self.waiting_for = path  # the old picture stays while the file reaches the phone
        self._apply_gain(target)
        self.last = (path, state, target.cursor_ms, now)

    def _jumped(self, target, now: float) -> bool:
        last = self.last
        if last is None or last[0] != str(target.path):
            return False
        _, state, cursor, wall = last
        expected = cursor + ((now - wall) * 1000 if state == PLAYING else 0)
        if abs(target.cursor_ms - expected) <= SEEK_SLACK_MS:
            return False
        if self.feed._looping() and target.cursor_ms < expected and target.cursor_ms <= SEEK_SLACK_MS + 1000:
            return False  # the clock wrapped round a looping file; the phone loops by itself
        return True

    def _seek(self, slot: _Slot, cursor_ms: int) -> None:
        if cursor_ms < RESTART_MS:
            self._control(slot, "restart")
        else:
            self._control(slot, "seek", cursor_ms)
        slot.paused = False

    def _control_current(self, slot: _Slot, target, now: float) -> None:
        if not slot.visible:  # after a stop, or set up hidden
            self._patch([{"op": "item.set", "scene_id": SCENE, "item_id": slot.item, "visible": True}]
                        + ([{"op": "audio.set", "source_id": slot.source, "muted": False}] if slot.muted else []))
            slot.visible, slot.muted = True, False
            self.blacked = False
        state, cursor = target.state, int(target.cursor_ms)
        last = self.last if self.last is not None and self.last[0] == str(target.path) else None
        with self.state_lock:
            phone_state, state_at = slot.state, slot.state_at
        clock = self.feed._clock()
        if state == PLAYING:
            self.hold_at = None
            if last is None:  # first look after a (re)connect or a stop: leave a playing phone alone
                if slot.paused or phone_state in ("ended", "failed", "idle"):
                    self._seek(slot, cursor)
            elif last[1] != PLAYING or slot.paused or self._jumped(target, now):
                self._seek(slot, cursor)  # resume at the Studio's second, a seek, or a restart after the end
        elif state == PAUSED:
            if (last is not None and self._jumped(target, now)) or (
                    last is None and phone_state in ("ended", "failed", "idle")):
                self.hold_at = clock  # sought while paused: show that second, then hold it
                self._seek(slot, cursor)
            elif self.hold_at is not None:
                if (phone_state == "active" and state_at > self.hold_at) or clock - self.hold_at >= HOLD_SECONDS:
                    self._control(slot, "pause")
                    slot.paused = True
                    self.hold_at = None
            elif not slot.paused and phone_state not in ("ended", "failed"):
                self._control(slot, "pause")
                slot.paused = True
        # ENDED: the phone ends by itself and keeps the last frame.

    def _start_incoming(self, asset: str, target, now: float) -> None:
        current = self.slots[self.current] if self.current else None
        key = "b" if self.current == "a" else "a"
        slot = self.slots[key]
        same = slot.exists and slot.asset == asset
        under = current is not None and current.exists and current.visible
        gain = _gain(target)
        source = {"kind": "video_file", "id": slot.source, "name": f"Sarae video {key.upper()}",
                  "playlist": [f"asset://{asset}"], "loop": bool(self.feed._looping()), "keep_active": False,
                  "audio": {"gain": gain, "muted": False, **slot.audio_extra}}
        # Under the picture on air (drawn first), heard from its first word; on top once it shows its first frame.
        ops = [{"op": "source.upsert", "source": source},
               {"op": "item.upsert", "scene_id": SCENE, "item": self._item(slot, under), "index": 0}]
        if under and not current.muted:
            ops.append({"op": "audio.set", "source_id": current.source, "muted": True})
        since = self.feed._clock()
        with self.state_lock:  # an "active" from now on is the new file's (set before: it can beat the answer)
            slot.state, slot.state_at, slot.error = "preparing", since, None
        revision = self._patch(ops)
        slot.exists, slot.asset, slot.visible, slot.muted, slot.gain = True, asset, under, False, gain
        if under:
            current.muted = True
        cursor = int(target.cursor_ms)
        if same:
            self._seek(slot, cursor)  # the same playlist again does not restart by itself
        elif cursor >= RESTART_MS:
            self._control(slot, "seek", cursor)  # the file reached the phone late: join the clock
        elif slot.paused:
            self._control(slot, "play")  # a new playlist keeps the stand-by pause
        slot.paused = False
        self.incoming, self.incoming_since, self.incoming_rev = key, since, revision
        self.polled_at = self.failed_retry_at = 0.0
        self.pause_when_active = target.state == PAUSED
        log.info("Phone %s: %s into slot %s%s", self.id, _name(self.feed._hub.syncer.path_of(asset)) or asset, key,
                 " under the picture on air" if under else "")

    def _await_incoming(self, target, now: float) -> None:
        slot = self.slots[self.incoming]
        if target.state == PAUSED:
            self.pause_when_active = True
        elif target.state == PLAYING:
            self.pause_when_active = False
            if self._jumped(target, now):
                self._seek(slot, int(target.cursor_ms))
        clock = self.feed._clock()
        waited = clock - self.incoming_since
        with self.state_lock:
            state = slot.state
        if state not in ("active", "failed") and waited >= POLL_AFTER and clock - self.polled_at >= POLL_EVERY:
            self.polled_at = clock
            self._poll(slot)
        with self.state_lock:
            state, state_at, error = slot.state, slot.state_at, slot.error
        if state == "active" and state_at >= self.incoming_since:
            self._swap(waited)
            return
        if state == "failed":
            self.error = f"{slot.source}: {error or 'failed'}"[:200]
            if waited >= SWAP_TIMEOUT and clock >= self.failed_retry_at:  # e.g. the file arrived again: retry
                self.failed_retry_at = clock + FAILED_RETRY
                self._seek(slot, int(target.cursor_ms))
            return
        if waited >= SWAP_TIMEOUT:
            log.warning("Phone %s: slot %s not active after %.1f s (studio not started on the phone?), shown anyway",
                        self.id, slot.key, waited)
            self._swap(waited)

    def _poll(self, slot: _Slot) -> None:
        """Two quick state changes can reach the server as none (the phone reports changes of a coalesced status)."""
        try:
            snapshot = (self.link.request(self.id, "status.get") or {}).get("snapshot") or {}
        except PhoneError as exc:
            if exc.code in ("offline", "control_locked"):
                raise
            return
        if int(snapshot.get("revision") or 0) < self.incoming_rev:
            return
        for source in snapshot.get("sources") or []:
            if isinstance(source, dict) and source.get("id") == slot.source and source.get("state"):
                with self.state_lock:
                    if source["state"] != slot.state:
                        slot.state, slot.state_at = str(source["state"]), self.feed._clock()
                    elif source["state"] == "active":
                        slot.state_at = self.feed._clock()

    def _swap(self, waited: float) -> None:
        new = self.slots[self.incoming]
        old = self.slots[self.current] if self.current and self.current != self.incoming else None
        ops = []
        if not new.visible:
            ops.append({"op": "item.set", "scene_id": SCENE, "item_id": new.item, "visible": True})
        if old is not None and old.visible:
            ops.append({"op": "item.set", "scene_id": SCENE, "item_id": old.item, "visible": False})
        if ops:
            self._patch(ops)
        new.visible = True
        self.current, self.incoming = new.key, None
        self.blacked = False
        self.hold_at = None
        if old is not None:
            old.visible = False
            with self.state_lock:
                old_state = old.state
            if not old.paused and old_state not in ("ended", "failed", "idle"):
                self._control(old, "pause")  # stand-by: no decoding behind the picture
                old.paused = True
        if self.pause_when_active:
            self._control(new, "pause")
            new.paused = True
            self.pause_when_active = False
        log.info("Phone %s: slot %s on air after %d ms", self.id, new.key, int(waited * 1000))

    def _cancel_incoming(self) -> None:
        slot = self.slots[self.incoming]
        current = self.slots[self.current] if self.current and self.current != self.incoming else None
        ops = []
        if slot.visible:
            ops.append({"op": "item.set", "scene_id": SCENE, "item_id": slot.item, "visible": False})
        if current is not None and current.muted:
            ops.append({"op": "audio.set", "source_id": current.source, "muted": False})
        if ops:
            self._patch(ops)
        slot.visible = False
        if current is not None:
            current.muted = False
        self._control(slot, "pause")
        slot.paused = True
        self.incoming = None
        self.pause_when_active = False

    def _blackout(self) -> None:
        """The LIVE stopped: nothing of Studio's on the picture (the virtual camera shows black too)."""
        if self.blacked:
            return
        if self.incoming is not None:
            self._cancel_incoming()
        ops = [{"op": "item.set", "scene_id": SCENE, "item_id": s.item, "visible": False}
               for s in self.slots.values() if s.exists and s.visible]
        if ops:
            self._patch(ops)
        for slot in self.slots.values():
            slot.visible = False
            with self.state_lock:
                state = slot.state
            if slot.exists and not slot.paused and state not in ("ended", "failed", "idle"):
                self._control(slot, "pause")
                slot.paused = True
        self.blacked = True

    def _apply_gain(self, target) -> None:
        gain = _gain(target)
        ops = []
        for key in dict.fromkeys(k for k in (self.current, self.incoming) if k):
            slot = self.slots[key]
            if slot.exists and (slot.gain is None or abs(slot.gain - gain) > 0.005):
                ops.append({"op": "audio.set", "source_id": slot.source, "gain": round(gain, 4)})
        if ops:
            self._patch(ops)
            for key in (self.current, self.incoming):
                if key:
                    self.slots[key].gain = gain

    # --- events -------------------------------------------------------------------------------
    def on_source_state(self, source_id: str, state: str, error: str | None) -> None:
        for slot in self.slots.values():
            if slot.source == source_id:
                with self.state_lock:
                    slot.state, slot.state_at, slot.error = state, self.feed._clock(), error
                self.wake.set()

    def status(self) -> dict:
        syncer = self.feed._hub.syncer
        current = self.slots[self.current] if self.current else None
        incoming = self.slots[self.incoming] if self.incoming else None
        state = ("offline" if not self.online else "locked" if self.locked else "setup" if self.need_setup
                 else "syncing" if self.waiting_for else "error" if self.error else "ready")
        return {"device_id": self.id, "online": self.online, "state": state, "locked": self.locked,
                "current_file": _name(syncer.path_of(current.asset)) if current else None,
                "incoming_file": _name(syncer.path_of(incoming.asset)) if incoming else None,
                "waiting_for_file": _name(self.waiting_for), "last_error": self.error,
                "last_applied_ms": self.applied_ms,
                "slots": {s.key: s.state for s in self.slots.values() if s.exists}, **syncer.status(self.id)}


# --- the feed --------------------------------------------------------------------------------------
class PhoneFeed:
    """Same surface as obs.camera.CameraFeed (``close()``, ``status()``), plus ``poke()`` for VirtualObs."""

    def __init__(self, config, target: Callable, *, looping: Callable[[], bool] | None = None,
                 clock: Callable[[], float] = time.monotonic, start: bool = True):
        self._config = config
        self._target_fn = target
        self._looping_fn = looping or (lambda: False)
        self._clock = clock
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._devices: dict[str, _Device] = {}
        self._threaded = start
        self._error: str | None = None
        self._hub: _Hub | None = None
        self._thread = None
        try:
            self._hub = hub(config)
            self._hub.subscribe(self)
            self._hub.syncer.listeners.append(self._synced)
        except Exception as exc:  # noqa: BLE001 - e.g. a build without the phone server: report, never raise
            log.exception("Phone output unavailable")
            self._error = f"Không mở được máy chủ điện thoại: {exc}"[:200]
            return
        if start:
            self._thread = threading.Thread(target=self._run, name="phone-feed", daemon=True)
            self._thread.start()

    # --- the surface VirtualObs uses -----------------------------------------------------------
    def poke(self) -> None:
        """The clock changed (play, pause, seek, new file, level): follow it now, not at the next tick."""
        with self._lock:
            devices = list(self._devices.values())
        for device in devices:
            device.wake.set()

    def status(self) -> dict:
        with self._lock:
            devices = [d.status() for d in self._devices.values()]
        if self._error:
            state = "error"
        elif any(d["state"] in ("ready", "syncing") for d in devices if d["online"]):
            state = "ready"
        elif any(d["online"] and d["locked"] for d in devices):
            state = "locked"
        else:
            state = "waiting"  # no phone connected (yet)
        return {"kind": "phone", "state": state, "camera": None, "error": self._error, "devices": devices}

    def close(self) -> None:
        """Back to OBS or the virtual camera: Studio stops directing; what the phone shows stays its own."""
        self._stop.set()
        with self._lock:
            devices = list(self._devices.values())
        for device in devices:
            device.wake.set()
        for thread in [self._thread] + [d.thread for d in devices]:
            if thread is not None and thread is not threading.current_thread():
                thread.join(timeout=3)
        if self._hub is not None:
            self._hub.unsubscribe(self)
            try:
                self._hub.syncer.listeners.remove(self._synced)
            except ValueError:
                pass

    # --- internals -------------------------------------------------------------------------------
    def _target(self):
        try:
            return self._target_fn()
        except Exception:  # noqa: BLE001 - VirtualObs never breaks the feed
            log.exception("Phone feed could not read the video clock")
            return None

    def _looping(self) -> bool:
        try:
            return bool(self._looping_fn())
        except Exception:  # noqa: BLE001
            return False

    def _device(self, device_id: str) -> _Device:
        with self._lock:
            device = self._devices.get(device_id)
            if device is None:
                device = self._devices[device_id] = _Device(self, device_id)
                if self._threaded and not self._stop.is_set():
                    device.thread = threading.Thread(target=self._run_device, args=(device,), daemon=True,
                                                     name=f"phone-feed-{device_id[:12]}")
                    device.thread.start()
            return device

    def _scan(self) -> None:
        if self._hub is None:
            return
        try:
            connected = set(self._hub.link.connected_devices())
        except Exception as exc:  # noqa: BLE001
            log.warning("Phone list unavailable: %s", exc)
            connected = set()
        for device_id in connected:
            device = self._device(device_id)
            if not device.online:
                device.online, device.need_setup, device.retry_at = True, True, 0.0
                device.wake.set()
        with self._lock:
            gone = [d for d in self._devices.values() if d.id not in connected and d.online]
        for device in gone:
            device.online = False

    def tick(self) -> None:
        """One pass over every phone, in the calling thread (tests, or start=False)."""
        self._scan()
        with self._lock:
            devices = list(self._devices.values())
        for device in devices:
            device.step(self._clock())

    def _run(self) -> None:
        while not self._stop.is_set():
            self._scan()
            self._stop.wait(DEVICE_SCAN_SECONDS)

    def _run_device(self, device: _Device) -> None:
        while not self._stop.is_set():
            device.wake.wait(TICK_SECONDS)
            device.wake.clear()
            if self._stop.is_set():
                return
            device.step(self._clock())

    # --- hub listener ----------------------------------------------------------------------
    def on_device_connected(self, device_id: str) -> None:
        device = self._device(device_id)
        device.online, device.need_setup, device.claim_program, device.retry_at = True, True, True, 0.0
        device.backoff = RETRY_MIN
        with device.state_lock:
            for slot in device.slots.values():
                slot.state = "idle"
        device.wake.set()

    def on_phone_event(self, device_id: str, event_type: str, data: dict) -> None:
        with self._lock:
            device = self._devices.get(device_id)
        if device is None:
            return
        if event_type == "source.state":
            device.on_source_state(str(data.get("source_id") or ""), str(data.get("state") or ""), data.get("error"))
        elif event_type == "status":
            snapshot = data.get("snapshot") if isinstance(data.get("snapshot"), dict) else data
            revision = int(snapshot.get("revision") or 0)
            for source in snapshot.get("sources") or []:
                if not isinstance(source, dict) or source.get("id") not in SLOT_SOURCES.values():
                    continue
                incoming = device.slots[device.incoming] if device.incoming else None
                if incoming is not None and incoming.source == source.get("id") and revision < device.incoming_rev:
                    continue  # taken before the new file was set
                for slot in device.slots.values():
                    if slot.source == source.get("id") and source.get("state") and source["state"] != slot.state:
                        with device.state_lock:
                            slot.state, slot.state_at = str(source["state"]), self._clock()
            device.wake.set()
        elif event_type == "document.changed" and data.get("origin") not in (None, "self"):
            device.need_setup = True  # someone else changed the document: read it again (program not reclaimed)
            device.wake.set()
        elif event_type in ("control.lock", "asset.missing"):
            device.wake.set()

    def _synced(self, device_id: str) -> None:
        with self._lock:
            device = self._devices.get(device_id)
        if device is not None:
            device.wake.set()
