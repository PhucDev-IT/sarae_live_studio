"""A stand-in for OBS on PCs too small to run it (config.audio.voice_output = "device").

Studio plays the session video itself to a virtual camera (camera.py) that TikTok LIVE Studio takes as its video
source; the voice goes to a sound device (voice/local_audio.py). Studio keeps its whole flow - the session, the video
timeline, the pins at their markers - through this stand-in: it answers the raw obs-websocket requests ObsController
sends (``send(request, data, raw=True)``) with the media inputs, scene items and media states PlaybackEngine expects,
and keeps the video clock from the wall clock. The camera feed follows that clock, so a pin at 00:42 fires the
second the camera shows 00:42. Requests that only change how OBS looks succeed and do nothing.

With config.audio.voice_output = "phone" the same clock drives an Android Live Studio phone instead of the camera
(phone/feed.py): the phone plays the original file itself, following every change of the clock as it happens.
"""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Callable

from sarae_agent.config import phone_output
from sarae_agent.obs.camera import CameraFeed, Target

log = logging.getLogger("sarae.obs")

SCENE = "Sarae (camera ảo)"
VERSION = "Camera ảo"
PLAYING, PAUSED, STOPPED, ENDED, NONE = ("OBS_MEDIA_STATE_PLAYING", "OBS_MEDIA_STATE_PAUSED",
                                         "OBS_MEDIA_STATE_STOPPED", "OBS_MEDIA_STATE_ENDED", "OBS_MEDIA_STATE_NONE")
ACTION = "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_"


class VirtualObsError(Exception):
    """Same shape as obsws-python's request error: ObsController reads ``code`` (600 = no such input)."""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def probe_duration_ms(path: str) -> int | None:
    from sarae_agent.media.probe import probe_media
    try:
        seconds = probe_media(Path(path)).duration
    except Exception as exc:  # noqa: BLE001 - without a length the video simply never "ends"
        log.warning("Không đọc được độ dài video %s: %s", Path(path).name, exc)
        return None
    return int(seconds * 1000) if seconds > 0 else None


class _Media:
    def __init__(self, kind: str):
        self.kind = kind
        self.settings: dict = {}
        self.muted = False
        self.volume_db = 0.0
        self.state = NONE
        self.duration_ms: int | None = None
        self.base_ms = 0           # position when the clock last started or stopped
        self.started_at: float | None = None  # clock time it started playing; None while not playing


class VirtualObs:
    def __init__(self, config, *, clock: Callable[[], float] = time.monotonic,
                 duration: Callable[[str], int | None] = probe_duration_ms, feed: Callable | None = None):
        self._config = config
        self._clock = clock
        self._duration = duration
        self._lock = threading.RLock()
        self._inputs: dict[str, _Media] = {}
        self._items: dict[str, int] = {}
        self._enabled: dict[int, bool] = {}
        self._transforms: dict[int, dict] = {}
        self._durations: dict[str, int | None] = {}
        self._media_name = config.get().obs.media_input
        self._custom_feed = feed  # feed=lambda *_: None in tests: no camera
        self._phone = phone_output(config.get())
        self._feed = self._make_feed()

    def _make_feed(self):
        if self._custom_feed is not None:
            return self._custom_feed(self._config, self.now_playing)
        if self._phone:
            from sarae_agent.phone.feed import PhoneFeed
            return PhoneFeed(self._config, self.now_playing, looping=self.looping)
        return CameraFeed(self._config, self.now_playing)

    def follow_mode(self) -> None:
        """The output changed between the virtual camera and the phone: the other feed follows the same clock."""
        phone = phone_output(self._config.get())
        if phone == self._phone or self._custom_feed is not None:
            return
        old, self._feed = self._feed, None
        if old is not None:
            old.close()
        self._phone = phone
        self._feed = self._make_feed()

    # --- the obsws-python client surface ObsController uses ----------------------------------
    def send(self, request: str, data: dict | None = None, raw: bool = True) -> dict:
        handler = getattr(self, "_" + request, None)
        with self._lock:
            self._sync_inputs()
            result = handler(data or {}) if handler else {}
        if request.startswith(("Set", "Trigger")):
            poke = getattr(self._feed, "poke", None)
            if poke is not None:  # the phone follows a change at once, not at its next tick
                poke()
        return result

    def disconnect(self) -> None:
        pass  # kept across reconnects: the video on the camera goes on

    def close(self) -> None:
        """Back to OBS: the camera and the video's sound stop."""
        if self._feed is not None:
            self._feed.close()

    def camera_status(self) -> dict | None:
        return self._feed.status() if self._feed is not None else None

    def looping(self) -> bool:
        """The video input loops by itself (OBS "Loop"); the playback engine sets it off and plays the next itself."""
        with self._lock:
            media = self._inputs.get(self._media_name)
            return bool(media is not None and media.settings.get("looping"))

    def now_playing(self) -> Target | None:
        """What the camera should show now (the camera feed asks about fps times a second)."""
        with self._lock:
            media = self._inputs.get(self._media_name)
            if media is None:
                return None
            cursor = self._cursor(media)
            gain = 0.0 if media.muted else 10 ** (media.volume_db / 20)
            return Target(media.settings.get("local_file"), media.state, cursor, gain, media.duration_ms)

    # --- inputs ---------------------------------------------------------------------------
    def _sync_inputs(self) -> None:
        """The inputs OBS would have: the configured video (and A/B) sources, the voice, the camera."""
        cfg = self._config.get().obs
        self._media_name = cfg.media_input
        kinds = {cfg.media_input: "ffmpeg_source", cfg.voice_input: "ffmpeg_source"}
        # One source only: the camera shows one video; A/B is an OBS feature.
        if cfg.camera_input.strip():
            kinds[cfg.camera_input.strip()] = "dshow_input"
        for name, kind in kinds.items():
            if name not in self._inputs:
                self._inputs[name] = _Media(kind)
                self._items[name] = len(self._items) + 1
                self._enabled[self._items[name]] = True

    def _input(self, data: dict) -> _Media:
        name = data.get("inputName") or data.get("sourceName") or ""
        media = self._inputs.get(name)
        if media is None:
            raise VirtualObsError(600, f"No source was found by the name of `{name}`.")
        return media

    def _cursor(self, media: _Media) -> int:
        if media.started_at is None:
            return media.base_ms
        cursor = media.base_ms + int((self._clock() - media.started_at) * 1000)
        if media.duration_ms is None:
            return cursor
        if media.settings.get("looping"):
            return cursor % media.duration_ms
        if cursor >= media.duration_ms:
            media.state, media.base_ms, media.started_at = ENDED, media.duration_ms, None
            return media.duration_ms
        return cursor

    def _play_from(self, media: _Media, position_ms: int) -> None:
        media.state, media.base_ms, media.started_at = PLAYING, max(0, position_ms), self._clock()

    def _hold(self, media: _Media, state: str) -> None:
        media.base_ms = self._cursor(media)
        media.state, media.started_at = state, None

    # --- requests ---------------------------------------------------------------------------
    def _GetVersion(self, data):
        return {"obsVersion": VERSION, "obsWebSocketVersion": VERSION}

    def _GetCurrentProgramScene(self, data):
        return {"currentProgramSceneName": SCENE, "sceneName": SCENE}

    def _GetVideoSettings(self, data):
        return {"baseWidth": 1080, "baseHeight": 1920, "outputWidth": 1080, "outputHeight": 1920}

    def _GetInputList(self, data):
        return {"inputs": [{"inputName": name, "inputKind": media.kind, "unversionedInputKind": media.kind}
                           for name, media in self._inputs.items()]}

    def _GetSceneItemId(self, data):
        name = data.get("sourceName") or ""
        if name not in self._items:
            raise VirtualObsError(600, f"No scene items were found by the name of `{name}`.")
        return {"sceneItemId": self._items[name]}

    def _GetSceneItemList(self, data):
        return {"sceneItems": [{"sourceName": name, "sceneItemId": item, "inputKind": self._inputs[name].kind,
                                "sceneItemEnabled": self._enabled.get(item, True)} for name, item in self._items.items()]}

    def _SetSceneItemEnabled(self, data):
        self._enabled[int(data.get("sceneItemId") or 0)] = bool(data.get("sceneItemEnabled"))
        return {}

    def _GetSceneItemTransform(self, data):
        return {"sceneItemTransform": dict(self._transforms.get(int(data.get("sceneItemId") or 0), {}))}

    def _SetSceneItemTransform(self, data):
        self._transforms[int(data.get("sceneItemId") or 0)] = dict(data.get("sceneItemTransform") or {})
        return {}

    def _GetInputSettings(self, data):
        media = self._input(data)
        return {"inputSettings": dict(media.settings), "inputKind": media.kind}

    def _SetInputSettings(self, data):
        media = self._input(data)
        settings = data.get("inputSettings") or {}
        before = media.settings.get("local_file")
        media.settings = {**media.settings, **settings} if data.get("overlay", True) else dict(settings)
        path = media.settings.get("local_file")
        if path and path != before:
            if path not in self._durations:
                self._durations[path] = self._duration(path)
            media.duration_ms = self._durations[path]
            media.state, media.base_ms, media.started_at = NONE, 0, None
        return {}

    def _GetInputMute(self, data):
        return {"inputMuted": self._input(data).muted}

    def _SetInputMute(self, data):
        self._input(data).muted = bool(data.get("inputMuted"))
        return {}

    def _GetInputVolume(self, data):
        return {"inputVolumeDb": self._input(data).volume_db, "inputVolumeMul": 1.0}

    def _SetInputVolume(self, data):
        self._input(data).volume_db = float(data.get("inputVolumeDb") or 0.0)
        return {}

    def _GetMediaInputStatus(self, data):
        media = self._input(data)
        cursor = self._cursor(media)
        if media.state == NONE:
            return {"mediaState": NONE, "mediaDuration": None, "mediaCursor": None}
        return {"mediaState": media.state, "mediaDuration": media.duration_ms, "mediaCursor": cursor}

    def _SetMediaInputCursor(self, data):
        media = self._input(data)
        position = int(data.get("mediaCursor") or 0)
        if media.duration_ms is not None:
            position = min(position, media.duration_ms)
        if media.started_at is not None:
            self._play_from(media, position)
        else:
            media.base_ms = position
        return {}

    def _TriggerMediaInputAction(self, data):
        media = self._input(data)
        action = str(data.get("mediaAction") or "").removeprefix(ACTION)
        if not media.settings.get("local_file"):
            return {}
        self._cursor(media)  # notices a video that ran out since the last request
        if action == "RESTART":
            self._play_from(media, 0)
        elif action == "PLAY":
            if media.state in (ENDED, STOPPED, NONE):
                self._play_from(media, 0)
            elif media.state == PAUSED:
                self._play_from(media, media.base_ms)
        elif action == "PAUSE":
            if media.state == PLAYING:
                self._hold(media, PAUSED)
        elif action == "STOP":
            media.state, media.base_ms, media.started_at = STOPPED, 0, None
        return {}
