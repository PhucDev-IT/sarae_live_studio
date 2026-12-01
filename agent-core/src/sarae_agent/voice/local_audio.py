"""Voice played straight to a Windows sound device instead of an OBS input.

For PCs too small to run OBS beside TikTok LIVE Studio: Studio plays the video to a virtual camera (obs/camera.py,
its sound to this same device) and TikTok takes the voice as its microphone through a virtual cable (the app plays
to "CABLE Input", TikTok listens to "CABLE Output"). An optional second device (headphones) plays the same voice so
the operator hears it.

The voice queue calls the same three methods it calls on ObsController (play_file / media_status / media_action) and
reads the same OBS media states, so it does not care where the sound goes.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable

from sarae_agent.config import ConfigStore
from sarae_agent.errors import AgentError

log = logging.getLogger("sarae.voice")

SAMPLE_RATE = 48000  # VB-CABLE's default; a mismatch makes Windows resample it once more
CHANNELS = 2
FRAME_BYTES = 2 * CHANNELS  # signed 16-bit
BUFFER_MS = 40
END_GRACE_MS = 1500  # a device that stops calling back (cable removed) still ends the sentence this long after
DEVICE_LIST_SECONDS = 30.0  # device names -> ids kept this long: no gap between "Lan ơi," and the answer
PLAYING, ENDED, STOPPED = "OBS_MEDIA_STATE_PLAYING", "OBS_MEDIA_STATE_ENDED", "OBS_MEDIA_STATE_STOPPED"


class _Stream:
    """One device playing one decoded file; fed from the device's own audio thread."""

    def __init__(self, device, pcm: bytes, clock: Callable[[], float] = time.monotonic):
        self.device = device
        self.pcm = memoryview(pcm)
        self.pos = 0
        self.empty_calls = 0
        self.stopped = False
        self._clock = clock
        self.deadline = clock() + (len(pcm) // FRAME_BYTES * 1000 // SAMPLE_RATE + END_GRACE_MS) / 1000

    def feed(self):
        frames = yield b""
        while True:
            if self.stopped:
                chunk = b""
            else:
                chunk = self.pcm[self.pos:self.pos + frames * FRAME_BYTES]
                self.pos += len(chunk)
            if not chunk:
                self.empty_calls += 1
            frames = yield chunk

    @property
    def done(self) -> bool:
        # Two empty periods after the last sample: what was buffered has reached the speaker. A device that stopped
        # calling back (unplugged, miniaudio error) ends it too, at the latest a little after the sentence's length.
        return (self.stopped or (self.pos >= len(self.pcm) and self.empty_calls >= 2)
                or getattr(self.device, "running", True) is False or self._clock() > self.deadline)

    @property
    def cursor_ms(self) -> int:
        return self.pos // FRAME_BYTES * 1000 // SAMPLE_RATE

    def close(self) -> None:
        self.stopped = True
        try:
            self.device.close()
        except Exception:  # noqa: BLE001 - a device unplugged meanwhile
            pass


def _miniaudio():
    try:
        import miniaudio
    except ImportError as exc:  # pragma: no cover - installed with the app
        raise AgentError("AUDIO_UNAVAILABLE", "Thiếu thư viện phát âm thanh (miniaudio)") from exc
    return miniaudio


def list_playback_devices() -> list[dict]:
    """Output devices Windows has now: [{"name", "id"}]; the id is only valid for this process."""
    miniaudio = _miniaudio()
    return [{"name": d["name"], "id": d["id"]} for d in miniaudio.Devices().get_playbacks()]


def decode_file(path: str) -> bytes:
    """MP3/WAV/FLAC/OGG to signed 16-bit stereo PCM at SAMPLE_RATE."""
    miniaudio = _miniaudio()
    decoded = miniaudio.decode_file(path, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=CHANNELS,
                                    sample_rate=SAMPLE_RATE)
    return decoded.samples.tobytes()


def open_device(device_id):
    miniaudio = _miniaudio()
    return miniaudio.PlaybackDevice(output_format=miniaudio.SampleFormat.SIGNED16, nchannels=CHANNELS,
                                    sample_rate=SAMPLE_RATE, buffersize_msec=BUFFER_MS, device_id=device_id,
                                    app_name="Sarae Live Studio")


class LocalAudioPlayer:
    def __init__(self, config: ConfigStore, *, devices: Callable[[], list[dict]] = list_playback_devices,
                 decode: Callable[[str], bytes] = decode_file, open_device: Callable = open_device):
        self._config = config
        self._devices = devices
        self._decode = decode
        self._open_device = open_device
        self._lock = threading.Lock()
        self._streams: list[_Stream] = []
        self._duration_ms = 0
        self._stops = 0  # bumped by every stop: a sentence still decoding when it came never starts
        self._listed: tuple[float, list[dict]] | None = None

    def device_names(self) -> list[str]:
        try:
            return [d["name"] for d in self._devices()]
        except AgentError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise AgentError("AUDIO_DEVICE_FAILED", f"Không đọc được danh sách thiết bị âm thanh: {exc}"[:200]) from exc

    def find_device(self, name: str):
        """Device id for a saved name; None means the Windows default output."""
        if not name:
            return None
        now = time.monotonic()
        for fresh in (False, True):  # a cached list first; on a miss (cable just installed) ask Windows again
            if fresh or self._listed is None or now - self._listed[0] > DEVICE_LIST_SECONDS:
                if fresh and self._listed is not None and now - self._listed[0] < 0.5:
                    break
                self._listed = (now, self._devices())
            for match in (lambda d: d["name"] == name, lambda d: d["name"].casefold() == name.casefold()):
                for device in self._listed[1]:
                    if match(device):
                        return device["id"]
        raise AgentError("AUDIO_DEVICE_MISSING", f"Không thấy thiết bị âm thanh '{name}'. Kiểm tra VB-CABLE đã cài "
                                                 "và chọn lại thiết bị trong Cài đặt trả lời khách.", {"device": name})

    def _start(self, name: str, pcm: bytes) -> _Stream:
        device_id = self.find_device(name)
        try:
            device = self._open_device(device_id)
        except Exception as exc:  # noqa: BLE001
            raise AgentError("AUDIO_DEVICE_FAILED", f"Không mở được thiết bị âm thanh '{name or 'mặc định'}': {exc}"[:200],
                             {"device": name}) from exc
        stream = _Stream(device, pcm)
        feed = stream.feed()
        next(feed)
        try:
            device.start(feed)
        except Exception as exc:  # noqa: BLE001
            stream.close()
            raise AgentError("AUDIO_DEVICE_FAILED", f"Không phát được ra '{name or 'mặc định'}': {exc}"[:200],
                             {"device": name}) from exc
        return stream

    # --- the calls the voice queue makes on ObsController ----------------------------------
    def play_file(self, source: str, path: str, *, unmute: bool = False,
                  targets: tuple[str, str] | None = None) -> dict:
        """``targets`` (device, monitor) plays to devices not saved yet (the settings' test button)."""
        cfg = self._config.get().audio
        device, monitor = targets if targets is not None else (cfg.device, cfg.monitor_device)
        with self._lock:
            stops = self._stops
        try:
            pcm = self._decode(path)
        except Exception as exc:  # noqa: BLE001
            raise AgentError("TTS_FAILED", f"Không đọc được file âm thanh: {exc}"[:200]) from exc
        with self._lock:
            if self._stops != stops:  # stopped (emergency stop) while decoding: never goes on air
                return {"state": STOPPED, "duration_ms": 0, "cursor_ms": 0}
            self._close_all()
            streams = [self._start(device, pcm)]
            if monitor and monitor.casefold() != device.casefold():
                try:
                    streams.append(self._start(monitor, pcm))
                except AgentError as exc:  # the operator's headphones are optional, the LIVE voice is not
                    log.warning("Không phát được ra thiết bị nghe kiểm tra: %s", exc.message)
            self._streams = streams
            self._duration_ms = len(pcm) // FRAME_BYTES * 1000 // SAMPLE_RATE
            return self._status()

    def media_status(self, source: str) -> dict:
        with self._lock:
            return self._status()

    def media_action(self, source: str, action: str) -> dict:
        with self._lock:
            if action == "stop":
                self._stops += 1
                self._close_all()
                return {"state": STOPPED, "duration_ms": self._duration_ms, "cursor_ms": 0}
            return self._status()

    def close(self) -> None:
        with self._lock:
            self._stops += 1
            self._close_all()

    # --- internals -------------------------------------------------------------------------
    def _status(self) -> dict:
        if not self._streams:
            return {"state": ENDED, "duration_ms": self._duration_ms, "cursor_ms": self._duration_ms}
        main = self._streams[0]
        if main.done:
            cursor = main.cursor_ms
            self._close_all()  # the device thread is idle now; close it here, never from inside its callback
            return {"state": ENDED, "duration_ms": self._duration_ms, "cursor_ms": cursor}
        return {"state": PLAYING, "duration_ms": self._duration_ms, "cursor_ms": main.cursor_ms}

    def _close_all(self) -> None:
        streams, self._streams = self._streams, []
        for stream in streams:
            stream.close()
