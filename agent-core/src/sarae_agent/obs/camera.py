"""Studio plays the session video itself, to a virtual camera, for PCs too small to run OBS (config.audio.voice_output
= "device").

TikTok LIVE Studio takes the virtual camera as its video source and VB-CABLE as its microphone; there is no OBS on
the PC. VirtualObs (virtual.py) still keeps the clock the playback engine reads - which file, playing or not, which
second - and this feed only follows it, about ``fps`` times a second:

* video: FFmpeg decodes the file (on the GPU when it can), scales and crops it to the camera's 9:16 frame (720x1280
  or 1080x1920; a video of another shape fills it, its extra edges cut, never black bars) and writes raw
  frames to a pipe; the frame for the clock's second goes to the camera. A seek, a loop or a new file restarts
  FFmpeg at the new second. Paused or ended, the last frame stays on screen; stopped, the camera shows black.
* sound: a second FFmpeg decodes the file's audio to 48 kHz PCM, played to the same device as the voice (VB-CABLE
  "CABLE Input"), so TikTok hears the video and the voice on one microphone. It follows the same clock (late samples
  are dropped, early ones wait), and its level is the OBS input volume the voice queue lowers while it speaks.

Nothing is composed (no overlays, no second source): only one decoded frame of the camera's size is held at a time,
which is why this costs a fraction of what OBS does.

The camera driver is OBS Virtual Camera: the installer ships it and the operator registers it once
(camera_driver.py); a PC with OBS Studio has it already (OBS need not run). It offers TikTok exactly the size sent
here. Unity Capture is tried too, but it only offers landscape sizes.
"""
from __future__ import annotations

import logging
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable

from sarae_agent.config import CAMERA_SIZES
from sarae_agent.errors import AgentError

log = logging.getLogger("sarae.camera")

PLAYING, PAUSED, STOPPED, ENDED, NONE = ("OBS_MEDIA_STATE_PLAYING", "OBS_MEDIA_STATE_PAUSED",
                                         "OBS_MEDIA_STATE_STOPPED", "OBS_MEDIA_STATE_ENDED", "OBS_MEDIA_STATE_NONE")
RETRY_SECONDS = 5.0
JUMP_MS = 1000         # the clock this far ahead of the decoder (seek, a slow PC): start FFmpeg again there
STILL_MS = 250         # paused/ended: a frame this close to the clock's second is the right one to keep
SAMPLE_RATE = 48000
CHANNELS = 2
FRAME_BYTES = 2 * CHANNELS
AUDIO_SLACK_MS = 60    # sound this far from the video clock is put back in step
AUDIO_BUFFER_MS = 1500  # decoded ahead at most; FFmpeg waits on the pipe beyond it
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass(frozen=True)
class Target:
    """What VirtualObs says the video input is doing now."""
    path: str | None
    state: str
    cursor_ms: int
    gain: float = 1.0
    duration_ms: int | None = None  # length of the file, when known (the phone prepares the next one before the end)


def _ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if not found:
        raise AgentError("FFMPEG_MISSING", "Thiếu ffmpeg.exe: cài lại Sarae Live Studio.")
    return found


def _popen(args: list[str]):
    return subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            bufsize=0, creationflags=CREATE_NO_WINDOW)


# --- camera driver ---------------------------------------------------------------------------------
@dataclass
class Camera:
    device: object        # pyvirtualcam.Camera
    pixel_format: str     # FFmpeg -pix_fmt of the frames it takes
    name: str             # the camera's name TikTok LIVE Studio lists


def open_camera(width: int, height: int, fps: int) -> Camera:
    """The first virtual camera driver this PC has, in the cheapest pixel format it takes."""
    try:
        import pyvirtualcam
        from pyvirtualcam import PixelFormat
    except ImportError as exc:  # pragma: no cover - installed with the app
        raise AgentError("VIRTUAL_CAMERA_MISSING", "Thiếu thư viện camera ảo (pyvirtualcam).") from exc
    tries = (("obs", "OBS Virtual Camera", ((PixelFormat.NV12, "nv12"), (PixelFormat.RGB, "rgb24"))),
             ("unitycapture", "Unity Video Capture", ((PixelFormat.RGBA, "rgba"), (PixelFormat.RGB, "rgb24"))))
    errors = []
    for backend, name, formats in tries:
        for fmt, pix in formats:
            try:
                device = pyvirtualcam.Camera(width, height, fps, fmt=fmt, backend=backend)
            except Exception as exc:  # noqa: BLE001 - driver missing, busy or format not taken: try the next
                errors.append(f"{backend}/{pix}: {exc}")
                continue
            return Camera(device, pix, getattr(device, "device", None) or name)
    log.info("Không mở được camera ảo: %s", "; ".join(errors))
    raise AgentError("VIRTUAL_CAMERA_MISSING", "Chưa mở được camera ảo. Kiểm tra đã cài driver camera ảo (Cách phát "
                                               "LIVE) và OBS Studio không chạy camera ảo của nó cùng lúc.")


def camera_size(cfg) -> tuple[int, int]:
    """Width x height of the camera: always 9:16 portrait."""
    return CAMERA_SIZES[cfg.size]


def frame_bytes(pixel_format: str, width: int, height: int) -> int:
    return {"nv12": width * height * 3 // 2, "rgba": width * height * 4}.get(pixel_format, width * height * 3)


def black_frame(pixel_format: str, width: int, height: int):
    import numpy as np
    size = frame_bytes(pixel_format, width, height)
    frame = np.zeros(size, dtype=np.uint8)
    if pixel_format == "nv12":
        frame[width * height:] = 128  # neutral chroma; zero would be green
    elif pixel_format == "rgba":
        frame[3::4] = 255
    return frame


def shaped(frame, pixel_format: str, width: int, height: int):
    """The array shape pyvirtualcam checks for this format."""
    if pixel_format == "rgba":
        return frame.reshape(height, width, 4)
    if pixel_format == "rgb24":
        return frame.reshape(height, width, 3)
    return frame


# --- video ---------------------------------------------------------------------------------------
class _VideoDecoder:
    """One FFmpeg reading ``path`` from ``start_ms``: raw frames of the camera's size at the camera's rate."""

    def __init__(self, path: str, start_ms: int, width: int, height: int, fps: int, pixel_format: str,
                 popen: Callable = _popen):
        self.path, self.start_ms, self.fps = path, start_ms, fps
        self.size = frame_bytes(pixel_format, width, height)
        self.read_count = 0
        self.eof = False
        scale = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},fps={fps}"
        self.proc = popen([_ffmpeg(), "-hide_banner", "-loglevel", "error", "-nostdin", "-hwaccel", "auto",
                           "-threads", "2", "-ss", f"{start_ms / 1000:.3f}", "-i", path, "-an", "-sn", "-dn",
                           "-vf", scale, "-pix_fmt", pixel_format, "-f", "rawvideo", "pipe:1"])

    def position(self, index: int) -> int:
        return self.start_ms + index * 1000 // self.fps

    @property
    def next_ms(self) -> int:
        return self.position(self.read_count)

    @property
    def last_ms(self) -> int:
        return self.position(max(0, self.read_count - 1))

    def read(self, into: bytearray) -> bool:
        view, got = memoryview(into), 0
        while got < self.size:
            n = self.proc.stdout.readinto(view[got:]) if not self.eof else 0
            if not n:
                self.eof = True
                return False
            got += n
        self.read_count += 1
        return True

    def close(self) -> None:
        try:
            self.proc.kill()
        except Exception:  # noqa: BLE001 - already gone
            pass
        try:
            self.proc.stdout.close()
        except Exception:  # noqa: BLE001
            pass


# --- sound ---------------------------------------------------------------------------------------
class _AudioFeed:
    """The video's own sound to the voice device, kept on the video clock."""

    def __init__(self, config, *, popen: Callable = _popen, open_device: Callable | None = None,
                 find_device: Callable[[str], object] | None = None, clock: Callable[[], float] = time.monotonic):
        self._config = config
        self._popen = popen
        self._open_device = open_device
        self._find_device = find_device
        self._clock = clock
        self._lock = threading.Lock()
        self._room = threading.Condition(self._lock)
        self._buffer = bytearray()
        self._path: str | None = None
        self._start_ms = 0
        self._consumed = 0          # sample frames played (or dropped) since start_ms
        self._eof = False
        self._generation = 0
        self._proc = None
        self._expect: tuple[int, float, bool, float] = (0, 0.0, False, 1.0)  # cursor, at, playing, gain
        self._device = None
        self._device_name: str | None = None
        self._device_retry = 0.0

    # The device thread pulls from here.
    def _feed(self):
        import numpy as np
        frames = yield b""
        while True:
            frames = yield self._take(frames, np)

    def _take(self, frames: int, np) -> bytes:
        silence = bytes(frames * FRAME_BYTES)
        with self._lock:
            cursor, at, playing, gain = self._expect
            if not playing or self._path is None:
                return silence
            expected = cursor + (self._clock() - at) * 1000
            position = self._start_ms + self._consumed * 1000 / SAMPLE_RATE
            if position < expected - AUDIO_SLACK_MS:  # late (decoder just started, a slow PC): drop to catch up
                drop = min(len(self._buffer) // FRAME_BYTES, int((expected - position) * SAMPLE_RATE / 1000))
                del self._buffer[:drop * FRAME_BYTES]
                self._consumed += drop
                position = self._start_ms + self._consumed * 1000 / SAMPLE_RATE
            if position > expected + AUDIO_SLACK_MS:  # early: wait for the clock
                return silence
            chunk = bytes(self._buffer[:frames * FRAME_BYTES])
            del self._buffer[:len(chunk)]
            self._consumed += len(chunk) // FRAME_BYTES
            self._room.notify_all()
        if gain != 1.0 and chunk:
            samples = np.frombuffer(chunk, dtype=np.int16).astype(np.float32) * gain
            chunk = np.clip(samples, -32768, 32767).astype(np.int16).tobytes()
        return chunk + silence[len(chunk):]

    def _read(self, proc, generation: int) -> None:
        limit = AUDIO_BUFFER_MS * SAMPLE_RATE // 1000 * FRAME_BYTES
        try:
            while True:
                data = proc.stdout.read(9600)
                with self._lock:
                    if generation != self._generation:
                        return
                    if not data:
                        self._eof = True
                        return
                    self._buffer += data
                    while len(self._buffer) > limit and generation == self._generation:
                        self._room.wait(0.5)
        except Exception:  # noqa: BLE001 - pipe closed by a restart
            return

    def _restart(self, path: str, cursor_ms: int) -> None:
        self._stop_decoder()
        try:
            proc = self._popen([_ffmpeg(), "-hide_banner", "-loglevel", "error", "-nostdin", "-ss",
                                f"{cursor_ms / 1000:.3f}", "-i", path, "-vn", "-sn", "-dn", "-ac", str(CHANNELS),
                                "-ar", str(SAMPLE_RATE), "-f", "s16le", "pipe:1"])
        except Exception as exc:  # noqa: BLE001
            log.warning("Không đọc được âm thanh video: %s", exc)
            proc = None
        with self._lock:
            self._generation += 1
            self._buffer.clear()
            self._path, self._start_ms, self._consumed = path, cursor_ms, 0
            self._eof = proc is None
            self._proc = proc
            generation = self._generation
        if proc is not None:
            threading.Thread(target=self._read, args=(proc, generation), name="studio-camera-audio",
                             daemon=True).start()

    def _stop_decoder(self) -> None:
        with self._lock:
            proc, self._proc = self._proc, None
            self._generation += 1
            self._buffer.clear()
            self._path = None
            self._room.notify_all()
        if proc is not None:
            try:
                proc.kill()
                proc.stdout.close()
            except Exception:  # noqa: BLE001
                pass

    def _ensure_device(self) -> None:
        name = self._config.get().audio.device
        if self._device is not None and name == self._device_name:
            return
        if self._clock() < self._device_retry:
            return
        self._close_device()
        try:
            from sarae_agent.voice import local_audio
            find = self._find_device or local_audio.LocalAudioPlayer(self._config).find_device
            device = (self._open_device or local_audio.open_device)(find(name))
            feed = self._feed()
            next(feed)
            device.start(feed)
        except Exception as exc:  # noqa: BLE001 - no cable yet: the picture still plays; tried again later
            self._device_retry = self._clock() + RETRY_SECONDS
            log.warning("Không phát được âm thanh video ra '%s': %s", name or "mặc định",
                        getattr(exc, "message", exc))
            return
        self._device, self._device_name = device, name

    def _close_device(self) -> None:
        device, self._device = self._device, None
        if device is not None:
            try:
                device.close()
            except Exception:  # noqa: BLE001
                pass

    def follow(self, target: Target | None) -> None:
        """Called by the video loop each frame with what the clock says now."""
        now = self._clock()
        playing = target is not None and target.state == PLAYING and bool(target.path)
        if target is None or target.state in (STOPPED, NONE) or not target.path:
            with self._lock:
                self._expect = (0, now, False, 1.0)
            if self._path is not None:
                self._stop_decoder()
            return
        with self._lock:
            self._expect = (target.cursor_ms, now, playing, target.gain)
            path, eof = self._path, self._eof
            position = self._start_ms + self._consumed * 1000 / SAMPLE_RATE
            buffered_end = position + len(self._buffer) // FRAME_BYTES * 1000 / SAMPLE_RATE
        if playing:
            jumped_back = target.cursor_ms < position - JUMP_MS
            jumped_ahead = not eof and target.cursor_ms > buffered_end + JUMP_MS
            if path != target.path or jumped_back or jumped_ahead:
                self._restart(target.path, target.cursor_ms)
            self._ensure_device()

    def close(self) -> None:
        self._stop_decoder()
        self._close_device()


# --- the feed ------------------------------------------------------------------------------------
class CameraFeed:
    def __init__(self, config, target: Callable[[], Target | None], *, camera: Callable = open_camera,
                 popen: Callable = _popen, audio: _AudioFeed | None = None, start: bool = True):
        self._config = config
        self._target = target
        self._open_camera = camera
        self._popen = popen
        self._audio = audio if audio is not None else _AudioFeed(config, popen=popen)
        self._stop = threading.Event()
        self._camera: Camera | None = None
        self._size = (720, 1280, 30)
        self._frames = 0
        self._decoder: _VideoDecoder | None = None
        self._buffers: list[bytearray] = []
        self._frame = None
        self._black = None
        self._still: tuple | None = None
        self._status = {"state": "starting", "camera": None, "error": None}
        self._thread = None
        if start:
            self._thread = threading.Thread(target=self._run, name="studio-camera", daemon=True)
            self._thread.start()

    def status(self) -> dict:
        return dict(self._status)

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=3)
        self._close_decoder()
        self._audio.close()
        self._close_camera()

    # --- loop ------------------------------------------------------------------------------
    def _run(self) -> None:
        while not self._stop.is_set():
            if self._camera is None and not self._open():
                self._stop.wait(RETRY_SECONDS)
                continue
            try:
                if self._size_changed():  # 720p <-> 1080p chosen in the settings: reopen at the new size
                    log.info("Đổi cỡ camera ảo, mở lại")
                    self._close_decoder()
                    self._close_camera()
                    continue
                self.tick()
                self._camera.device.sleep_until_next_frame()
            except Exception as exc:  # noqa: BLE001 - a driver gone mid-LIVE: reopen it
                log.warning("Camera ảo lỗi, mở lại: %s", exc)
                self._status = {"state": "error", "camera": None, "error": str(exc)[:200]}
                self._close_camera()
                self._stop.wait(1)

    def _open(self) -> bool:
        cfg = self._config.get().camera
        width, height = camera_size(cfg)
        try:
            self._camera = self._open_camera(width, height, cfg.fps)
        except AgentError as exc:
            self._status = {"state": "missing", "camera": None, "error": exc.message}
            return False
        self._size = (width, height, cfg.fps)
        size = frame_bytes(self._camera.pixel_format, width, height)
        self._buffers = [bytearray(size), bytearray(size)]
        self._black = black_frame(self._camera.pixel_format, width, height)
        self._frame, self._still = None, None
        self._close_decoder()
        self._status = {"state": "ready", "camera": self._camera.name, "error": None, "width": width, "height": height}
        log.info("Camera ảo '%s' %sx%s@%s (%s)", self._camera.name, width, height, cfg.fps,
                 self._camera.pixel_format)
        return True

    def _size_changed(self) -> bool:
        """About once a second (reading the config every frame would copy it 30 times a second)."""
        self._frames += 1
        if self._frames % max(1, self._size[2]) != 0:
            return False
        cfg = self._config.get().camera
        return (*camera_size(cfg), cfg.fps) != self._size

    def tick(self) -> None:
        """One frame: follow the clock, send the frame for its second to the camera."""
        target = self._target()
        frame = self._frame_for(target)
        self._audio.follow(target)
        width, height, _ = self._size
        self._camera.device.send(shaped(frame, self._camera.pixel_format, width, height))

    def _frame_for(self, target: Target | None):
        if target is None or not target.path or target.state == STOPPED:
            self._close_decoder()
            self._frame, self._still = None, None
            return self._black
        decoder, cursor = self._decoder, target.cursor_ms
        if target.state == PLAYING:
            self._still = None
            if (decoder is None or decoder.path != target.path or cursor < decoder.last_ms - JUMP_MS
                    or (cursor > decoder.next_ms + JUMP_MS and not decoder.eof)):
                decoder = self._restart(target.path, cursor)
            _, _, fps = self._size
            for _ in range(fps):  # at most a second of frames per tick; further behind restarts above
                if decoder.eof or (decoder.next_ms > cursor and self._frame is not None):
                    break
                self._read_one(decoder)
        elif target.state in (PAUSED, ENDED):
            close = (decoder is not None and decoder.path == target.path and self._frame is not None
                     and abs(decoder.last_ms - cursor) <= STILL_MS)
            if not close and self._still != (target.path, cursor):
                self._still = (target.path, cursor)
                self._read_one(self._restart(target.path, cursor))
        return self._frame if self._frame is not None else self._black

    def _read_one(self, decoder: _VideoDecoder) -> None:
        import numpy as np
        buffer = self._buffers[decoder.read_count % 2]  # never the one the camera may still be copying
        if decoder.read(buffer):
            self._frame = np.frombuffer(buffer, dtype=np.uint8)

    def _restart(self, path: str, cursor_ms: int) -> _VideoDecoder:
        self._close_decoder()
        width, height, fps = self._size
        self._decoder = _VideoDecoder(path, max(0, cursor_ms), width, height, fps, self._camera.pixel_format,
                                      popen=self._popen)
        return self._decoder

    def _close_decoder(self) -> None:
        decoder, self._decoder = self._decoder, None
        if decoder is not None:
            decoder.close()

    def _close_camera(self) -> None:
        camera, self._camera = self._camera, None
        if camera is not None:
            try:
                camera.device.close()
            except Exception:  # noqa: BLE001
                pass
