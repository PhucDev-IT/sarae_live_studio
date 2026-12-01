"""A stand-in for OBS on PCs that run TikTok LIVE Studio without OBS (config.audio.voice_output = "device").

TikTok LIVE Studio plays the session's video file itself, started by the operator together with the session. Studio
keeps its whole flow - the session, the video timeline, the pins at their markers - and only the clock changes: the
video position is counted here from the wall clock instead of read from an OBS Media Source. A pin at 00:42 then
fires 42 s after the video started, the same second TikTok shows it. The voice goes to a sound device
(voice/local_audio.py), never through here.

It answers the raw obs-websocket requests ObsController sends (``send(request, data, raw=True)``), with the media
inputs, scene items and media states PlaybackEngine expects; requests that only change how OBS looks succeed and do
nothing.
"""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Callable

log = logging.getLogger("sarae.obs")

SCENE = "Sarae (không dùng OBS)"
VERSION = "Không dùng OBS"
PLAYING, PAUSED, STOPPED, ENDED, NONE = ("OBS_MEDIA_STATE_PLAYING", "OBS_MEDIA_STATE_PAUSED",
                                         "OBS_MEDIA_STATE_STOPPED", "OBS_MEDIA_STATE_ENDED", "OBS_MEDIA_STATE_NONE")
ACTION = "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_"
SEAMLESS_SECONDS = 5.0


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
        # Exact clock time the last video ran out. TikTok loops its video with no gap, while the engine sees the end
        # only at its next watchdog tick (up to a second later): the next video is counted from this time, so the
        # pins do not drift a little more at every loop.
        self.ended_at: float | None = None


class VirtualObs:
    def __init__(self, config, *, clock: Callable[[], float] = time.monotonic,
                 duration: Callable[[str], int | None] = probe_duration_ms):
        self._config = config
        self._clock = clock
        self._duration = duration
        self._lock = threading.RLock()
        self._inputs: dict[str, _Media] = {}
        self._items: dict[str, int] = {}
        self._enabled: dict[int, bool] = {}
        self._transforms: dict[int, dict] = {}
        self._durations: dict[str, int | None] = {}

    # --- the obsws-python client surface ObsController uses ----------------------------------
    def send(self, request: str, data: dict | None = None, raw: bool = True) -> dict:
        handler = getattr(self, "_" + request, None)
        with self._lock:
            self._sync_inputs()
            return handler(data or {}) if handler else {}

    def disconnect(self) -> None:
        pass

    # --- inputs ---------------------------------------------------------------------------
    def _sync_inputs(self) -> None:
        """The inputs OBS would have: the configured video (and A/B) sources, the voice, the camera."""
        cfg = self._config.get().obs
        kinds = {cfg.media_input: "ffmpeg_source", cfg.voice_input: "ffmpeg_source"}
        # One source only: A/B swaps a little before the end, which would put the count ahead of TikTok's video.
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
            media.ended_at = media.started_at + (media.duration_ms - media.base_ms) / 1000
            media.state, media.base_ms, media.started_at = ENDED, media.duration_ms, None
            return media.duration_ms
        return cursor

    def _play_from(self, media: _Media, position_ms: int) -> None:
        media.state, media.base_ms, media.started_at = PLAYING, max(0, position_ms), self._clock()

    def _play_next(self, media: _Media) -> None:
        """From the start; right after a video ran out, from the moment it ran out (seamless like TikTok's loop)."""
        now = self._clock()
        ended, media.ended_at = media.ended_at, None
        self._play_from(media, 0)
        if ended is not None and 0 <= now - ended <= SEAMLESS_SECONDS:
            media.started_at = ended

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
            self._play_next(media)
        elif action == "PLAY":
            if media.state in (ENDED, STOPPED, NONE):
                self._play_next(media)
            elif media.state == PAUSED:
                self._play_from(media, media.base_ms)
        elif action == "PAUSE":
            if media.state == PLAYING:
                self._hold(media, PAUSED)
        elif action == "STOP":
            media.state, media.base_ms, media.started_at, media.ended_at = STOPPED, 0, None, None
        return {}
