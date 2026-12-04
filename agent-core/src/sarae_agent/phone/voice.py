"""The phone speaks the AI voice (config.audio.voice_output = "phone"): the director's voice half.

The voice queue (voice/tts.py) calls the same three methods it calls on ObsController and LocalAudioPlayer
(play_file / media_status / media_action) and reads the same OBS media states. Here a sentence is an mp3 published
as an asset, synced to every connected phone (a small file: fast) and played there by the ``audio_file`` source
``sarae.voice`` (item ``sarae.item.voice`` in Studio's scene ``sarae.live``: an audio source plays only from the program
scene and is heard only through a visible item - engine DecoderBudget.kt:498-502, PlanBuilder.kt:403-411; the item
draws nothing, Compositor.kt:241). The video is ducked as before: the queue lowers VirtualObs' volume, which PhoneFeed
turns into ``audio.set gain``.

The sentence ends when the phone reports ``ended`` for ``sarae.voice``, or - so the queue never hangs on a phone that
dropped or an event that never came - when its length (read from the file) has passed. Without a phone connected a
sentence ends at once (logged) and the queue goes on.
"""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Callable

from sarae_agent.errors import AgentError
from sarae_agent.phone.api import PhoneError
from sarae_agent.phone.feed import SCENE, SCENE_NAME, VOICE_ITEM, VOICE_SOURCE, hub

log = logging.getLogger("sarae.phone")

PLAYING, ENDED, STOPPED = "OBS_MEDIA_STATE_PLAYING", "OBS_MEDIA_STATE_ENDED", "OBS_MEDIA_STATE_STOPPED"
SYNC_TIMEOUT = 15.0
END_GRACE = 1.5         # after the clip's length (from when the phone started it): ended even without the event
MAX_SECONDS = 60.0      # a clip whose length could not be read
CANVAS = (720, 1280)


def audio_duration_ms(path: str) -> int | None:
    try:
        import miniaudio
        seconds = miniaudio.get_file_info(path).duration
        if seconds > 0:
            return int(seconds * 1000)
    except Exception:  # noqa: BLE001 - fall back to ffprobe
        pass
    try:
        from sarae_agent.media.probe import probe_media
        seconds = probe_media(Path(path)).duration
        return int(seconds * 1000) if seconds > 0 else None
    except Exception:  # noqa: BLE001 - the queue's own limit applies
        return None


class PhoneVoicePlayer:
    def __init__(self, config, *, clock: Callable[[], float] = time.monotonic,
                 duration: Callable[[str], int | None] = audio_duration_ms):
        self._config = config
        self._clock = clock
        self._duration = duration
        self._lock = threading.Lock()
        self._hub = None
        self._stops = 0  # bumped by every stop: a sentence still on its way when it came never starts
        self._clip: dict | None = None
        self._uris: dict[str, str | None] = {}  # device -> uri of sarae.voice on the phone (None: none)
        self.last_latency_ms: int | None = None

    # --- link --------------------------------------------------------------------------------
    def _get_hub(self):
        if self._hub is None:
            try:
                self._hub = hub(self._config)
            except Exception as exc:  # noqa: BLE001 - a build without the phone server
                raise AgentError("PHONE_UNAVAILABLE", f"Không mở được máy chủ điện thoại: {exc}"[:200]) from exc
            self._hub.subscribe(self)
        return self._hub

    def _phones(self, hub_) -> list[str]:
        try:
            devices = list(hub_.link.connected_devices())
        except Exception as exc:  # noqa: BLE001
            log.warning("Phone list unavailable: %s", exc)
            return []
        return [d for d in devices if not hub_.is_locked(d)]

    # --- the calls the voice queue makes -----------------------------------------------------
    def play_file(self, source: str, path: str, *, unmute: bool = False) -> dict:
        started = self._clock()
        with self._lock:
            stops = self._stops
            self._clip = None
        hub_ = self._get_hub()
        phones = self._phones(hub_)
        if not phones:
            # Like a sentence that ended at once: "playing" for one look, then "ended" (callers wait for both).
            log.info("No phone connected: voice sentence %s not played", Path(path).name)
            with self._lock:
                self._clip = {"devices": {}, "phantom": True}
            return {"state": PLAYING, "duration_ms": 0, "cursor_ms": 0}
        try:
            asset = hub_.link.publish_file(Path(path), "audio")
        except Exception as exc:  # noqa: BLE001
            raise AgentError("PHONE_VOICE_FAILED", f"Không gửi được giọng đọc sang điện thoại: {exc}"[:200]) from exc
        published = self._clock()
        uri = f"asset://{asset}"
        clip = {"devices": {d: "pending" for d in phones}, "errors": {}, "sent_at": None, "active_at": None,
                "duration_ms": None, "uri": uri, "called_at": started}
        with self._lock:
            if self._stops != stops:
                return {"state": STOPPED, "duration_ms": 0, "cursor_ms": 0}
            self._clip = clip
        if len(phones) == 1:
            self._send(hub_, phones[0], asset, uri, clip, stops)
        else:
            threads = [threading.Thread(target=self._send, args=(hub_, d, asset, uri, clip, stops), daemon=True)
                       for d in phones]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(SYNC_TIMEOUT + 10)
        applied = self._clock()
        with self._lock:
            if self._stops != stops:
                return {"state": STOPPED, "duration_ms": 0, "cursor_ms": 0}
            sent = [d for d, state in clip["devices"].items() if state in ("sent", "playing", "ended")]
            if not sent:
                self._clip = None
                errors = "; ".join(f"{d}: {e}" for d, e in clip["errors"].items())
                raise AgentError("PHONE_VOICE_FAILED", f"Điện thoại chưa phát được giọng đọc: {errors}"[:200])
        self.last_latency_ms = int((applied - started) * 1000)
        log.info("Phone voice %s on %d phone(s) in %d ms (publish %d ms, sync and patch %d ms)", Path(path).name,
                 len(sent), self.last_latency_ms, int((published - started) * 1000), int((applied - published) * 1000))
        duration = self._duration(path)  # after the patch: never delays the voice
        with self._lock:
            clip["duration_ms"] = duration
            return self._status()

    def _send(self, hub_, device_id: str, asset: str, uri: str, clip: dict, stops: int) -> None:
        link = hub_.link
        try:
            if not link.ensure_assets(device_id, [asset], timeout=SYNC_TIMEOUT):
                raise PhoneError("asset_unavailable", "the phone did not confirm the file")
            with self._lock:
                if self._stops != stops:
                    return
            previous = self._known_uri(link, device_id)
            ops = [{"op": "source.upsert", "source": {"kind": "audio_file", "id": VOICE_SOURCE, "name": "Sarae voice",
                                                       "uri": uri, "loop": False,
                                                       "audio": {"gain": 1.0, "muted": False}}},
                   {"op": "item.upsert", "scene_id": SCENE, "item": _voice_item()}]
            with self._lock:
                clip["devices"][device_id] = "sent"
                clip["sent_at"] = clip["sent_at"] or self._clock()
            try:
                link.patch(device_id, ops)
            except PhoneError as exc:
                if exc.code != "not_found":
                    raise
                # Studio's scene is not on this phone yet (the feed sets it up on connect): add it empty first.
                link.patch(device_id, [{"op": "scene.upsert", "scene": {"id": SCENE, "name": SCENE_NAME,
                                                                         "items": []}}] + ops)
            if previous == uri:  # the same sentence again: the same source does not restart by itself
                link.request(device_id, "source.control", {"source_id": VOICE_SOURCE, "action": "restart"})
            self._uris[device_id] = uri
        except PhoneError as exc:
            if exc.code == "control_locked":
                hub_.set_locked(device_id, True)
            self._uris.pop(device_id, None)
            with self._lock:
                clip["devices"][device_id] = "failed"
                clip["errors"][device_id] = exc.code
            log.warning("Phone %s did not take the voice: %s", device_id, exc)
        except Exception as exc:  # noqa: BLE001 - one phone never breaks the sentence on the others
            self._uris.pop(device_id, None)
            with self._lock:
                clip["devices"][device_id] = "failed"
                clip["errors"][device_id] = type(exc).__name__
            log.exception("Phone %s: voice failed", device_id)

    def _known_uri(self, link, device_id: str) -> str | None:
        if device_id in self._uris:
            return self._uris[device_id]
        uri = None
        try:  # first sentence on this link: what the phone already has (the same file would not restart)
            doc = (link.request(device_id, "document.get") or {}).get("document") or {}
            for source in doc.get("sources") or []:
                if isinstance(source, dict) and source.get("id") == VOICE_SOURCE:
                    uri = source.get("uri")
        except PhoneError as exc:
            if exc.code in ("offline", "control_locked"):
                raise
        self._uris[device_id] = uri
        return uri

    def media_status(self, source: str) -> dict:
        try:
            online = set(self._get_hub().link.connected_devices()) if self._hub is not None else set()
        except Exception:  # noqa: BLE001
            online = set()
        with self._lock:
            clip = self._clip
            if clip is not None:
                for device_id, state in clip["devices"].items():
                    if state in ("pending", "sent", "playing") and device_id not in online:
                        clip["devices"][device_id] = "ended"  # dropped: never wait for it
            return self._status()

    def media_action(self, source: str, action: str) -> dict:
        with self._lock:
            if action != "stop":
                return self._status()
            self._stops += 1
            clip, self._clip = self._clip, None
        if clip is not None and self._hub is not None:
            for device_id, state in clip["devices"].items():
                if state in ("sent", "playing"):
                    try:
                        self._hub.link.request(device_id, "source.control",
                                               {"source_id": VOICE_SOURCE, "action": "pause"}, timeout=2.0)
                    except PhoneError as exc:
                        log.warning("Phone %s did not stop the voice: %s", device_id, exc)
        return {"state": STOPPED, "duration_ms": (clip or {}).get("duration_ms") or 0, "cursor_ms": 0}

    def close(self) -> None:
        with self._lock:
            self._stops += 1
            self._clip = None
        if self._hub is not None:
            self._hub.unsubscribe(self)

    # --- hub listener ------------------------------------------------------------------------
    def on_device_connected(self, device_id: str) -> None:
        self._uris.pop(device_id, None)

    def on_phone_event(self, device_id: str, event_type: str, data: dict) -> None:
        if event_type != "source.state" or data.get("source_id") != VOICE_SOURCE:
            return
        state = data.get("state")
        with self._lock:
            clip = self._clip
            if clip is None or device_id not in clip["devices"]:
                return
            current = clip["devices"][device_id]
            if state == "active" and current in ("pending", "sent"):
                clip["devices"][device_id] = "playing"
                clip["active_at"] = clip["active_at"] or self._clock()
            elif state == "ended" and current == "playing":
                clip["devices"][device_id] = "ended"
            elif state == "failed" and current in ("sent", "playing"):
                clip["devices"][device_id] = "failed"
                clip["errors"][device_id] = str(data.get("error") or "failed")[:120]

    # --- internals -------------------------------------------------------------------------------
    def _status(self) -> dict:
        clip = self._clip
        if clip is None:
            return {"state": ENDED, "duration_ms": 0, "cursor_ms": 0}
        if clip.get("phantom"):
            self._clip = None
            return {"state": ENDED, "duration_ms": 0, "cursor_ms": 0}
        duration = clip["duration_ms"]
        now = self._clock()
        begun = clip["active_at"] or clip["sent_at"] or now
        cursor = max(0, int((now - begun) * 1000))
        limit = (duration / 1000 if duration else MAX_SECONDS) + END_GRACE
        states = clip["devices"].values()
        if all(state in ("ended", "failed") for state in states) or now - begun > limit:
            self._clip = None
            return {"state": ENDED, "duration_ms": duration or cursor, "cursor_ms": duration or cursor}
        # The queue times a sentence from its call to play_file: the sync before the phone started counts too.
        lead = max(0, round((begun - clip["called_at"]) * 1000))
        return {"state": PLAYING, "duration_ms": duration + lead if duration else None,
                "cursor_ms": lead + (min(cursor, duration) if duration else cursor)}


def _voice_item() -> dict:
    width, height = CANVAS  # nothing is drawn for an audio source; the size only has to be valid
    return {"id": VOICE_ITEM, "source_id": VOICE_SOURCE, "visible": True, "opacity": 1.0,
            "transform": {"x": 0, "y": 0, "width": width, "height": height}}
