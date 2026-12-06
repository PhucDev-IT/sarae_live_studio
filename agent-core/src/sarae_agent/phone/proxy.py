"""Phone copies of LIVE videos: no bigger than the phone's 720x1280 canvas needs.

Android Live Studio draws every video into a 720x1280 canvas (fit ``cover``). A 1080x1920 file makes the phone decode
2.25 times the pixels it shows and scale every frame down; with TikTok encoding the LIVE at the same time and the
phone warm, its decoder falls behind and skips source frames (seen on tapas, 2026-12-06: ~1.6 skipped frames/s with a
1080x1920 5.2 Mbps H.264 file). So the phone gets, once per file, a copy scaled to the smallest size that still covers
the canvas, H.264 High, a key frame every 2 s, the audio copied unchanged and the same frame rate, so the clock and
every cursor stay the same as the original's. The original is never changed; OBS and the PC keep using it.

Files that are already small enough (cover scale >= MIN_SCALE) go to the phone as they are. A copy is made once per
file content (path, size, mtime) into ``<data root>/phone_media`` with the NVIDIA encoder when there is one, otherwise
libx264; one FFmpeg run at a time. A copy that fails (no FFmpeg, unreadable file) is not retried until the file or
the process changes: the original is used, as before.
"""
from __future__ import annotations

import hashlib
import logging
import math
import shutil
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

from sarae_agent.media.probe import MediaInfo, probe_media

log = logging.getLogger("sarae.phone.proxy")

CANVAS = (720, 1280)
MIN_SCALE = 0.85        # a file this close to the canvas goes as it is
KEY_SECONDS = 2.0
VERSION = "p720v1"      # part of the cache key: a change of the recipe makes new copies


def target_size(info: MediaInfo) -> tuple[int, int] | None:
    """Display size of the phone copy, or None when the original is small enough."""
    width, height = (info.height, info.width) if info.rotation in (90, 270) else (info.width, info.height)
    if width <= 0 or height <= 0:
        return None
    scale = max(CANVAS[0] / width, CANVAS[1] / height)  # the smallest size that still covers the canvas
    if scale >= MIN_SCALE:
        return None
    return _even_up(width * scale), _even_up(height * scale)


def _even_up(value: float) -> int:
    """Rounded up to an even number (H.264 4:2:0 needs even sizes); never below the cover size."""
    whole = math.ceil(value - 1e-6)
    return max(2, whole + whole % 2)


def _fps(info: MediaInfo) -> float:
    try:
        num, _, den = info.fps.partition("/")
        value = float(num) / float(den or 1)
    except (ValueError, ZeroDivisionError):
        return 30.0
    return value if 1.0 <= value <= 240.0 else 30.0


def ffmpeg_args(source: Path, target: Path, info: MediaInfo, size: tuple[int, int], encoder: str) -> list[str]:
    gop = str(max(1, round(_fps(info) * KEY_SECONDS)))
    video = (["-c:v", "h264_nvenc", "-preset", "p6", "-tune", "hq", "-profile:v", "high", "-rc", "vbr",
              "-cq", "21", "-b:v", "3000k", "-maxrate", "3500k", "-bufsize", "7000k"]
             if encoder == "h264_nvenc" else
             ["-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-crf", "21",
              "-maxrate", "3500k", "-bufsize", "7000k"])
    return ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(source),
            "-map", "0:v:0", "-map", "0:a?",
            "-vf", f"scale={size[0]}:{size[1]}:flags=lanczos,format=yuv420p",
            *video, "-g", gop, "-keyint_min", gop, "-sc_threshold", "0",
            "-c:a", "copy", "-metadata:s:v:0", "rotate=0", "-movflags", "+faststart", str(target)]


class PhoneProxies:
    def __init__(self, folder: Path, *, probe: Callable[[Path], MediaInfo] = probe_media,
                 run: Callable[..., object] = subprocess.run, which: Callable[[str], str | None] = shutil.which):
        self.folder = folder
        self._probe = probe
        self._run = run
        self._which = which
        self._lock = threading.Lock()
        self._render = threading.Lock()        # one FFmpeg run at a time
        self._plans: dict[tuple, Path | None] = {}  # (path, size, mtime) -> copy path, or None: send the original
        self._failed: set[tuple] = set()
        self._infos: dict[Path, tuple[MediaInfo, tuple[int, int]]] = {}  # copy path -> what to make
        self._nvenc: bool | None = None
        self.preparing: str | None = None      # name of the file being copied now

    # --- queries -------------------------------------------------------------------------------
    @staticmethod
    def _key(path: Path) -> tuple | None:
        try:
            stat = path.stat()
        except OSError:
            return None
        return str(path.resolve()), stat.st_size, stat.st_mtime_ns

    def _plan(self, path: Path, key: tuple) -> Path | None:
        """The copy's path when the file needs one (None: send the original). Probes once per file content."""
        with self._lock:
            if key in self._plans:
                return self._plans[key]
        try:
            info = self._probe(path)
            size = target_size(info)
        except Exception as exc:  # noqa: BLE001 - not a video FFprobe reads: the original, as before
            log.info("Phone copy not needed for %s: %s", path.name, exc)
            size, info = None, None
        target = None
        if size is not None:
            digest = hashlib.sha256(f"{VERSION}:{key[0]}:{key[1]}:{key[2]}".encode()).hexdigest()[:32]
            target = self.folder / f"{digest}.mp4"
            with self._lock:
                self._infos[target] = (info, size)
        with self._lock:
            self._plans[key] = target
        return target

    def ready(self, path: str | Path) -> Path | None:
        """The file to send now without waiting: the copy when it exists, the original when no copy is needed or the
        copy failed; None while a needed copy is not made yet."""
        path = Path(path)
        key = self._key(path)
        if key is None:
            return path
        target = self._plan(path, key)
        if target is None or key in self._failed:
            return path
        return target if target.is_file() else None

    def ensure(self, path: str | Path) -> Path:
        """The file to send, making the copy first when it is needed (blocks for its whole FFmpeg run)."""
        path = Path(path)
        found = self.ready(path)
        if found is not None:
            return found
        key = self._key(path)
        target = self._plan(path, key) if key else None
        if key is None or target is None:
            return path
        with self._render:
            if target.is_file():
                return target
            try:
                self._make(path, target)
            except Exception as exc:  # noqa: BLE001 - the phone gets the original, as before
                log.warning("Phone copy of %s failed, sending the original: %s", path.name, exc)
                with self._lock:
                    self._failed.add(key)
                return path
        return target

    # --- FFmpeg ----------------------------------------------------------------------------------
    def _encoders(self) -> list[str]:
        if self._nvenc is False:
            return ["libx264"]
        return ["h264_nvenc", "libx264"]

    def _make(self, source: Path, target: Path) -> None:
        if not self._which("ffmpeg"):
            raise FileNotFoundError("ffmpeg not found")
        with self._lock:
            info, size = self._infos[target]
        self.folder.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(".partial.mp4")
        timeout = max(1800.0, info.duration * 2 + 600)
        self.preparing = source.name
        try:
            last: Exception | None = None
            for encoder in self._encoders():
                log.info("Phone copy of %s: %dx%d with %s", source.name, size[0], size[1], encoder)
                try:
                    self._run(ffmpeg_args(source, partial, info, size, encoder), capture_output=True, text=True,
                              timeout=timeout, check=True)
                except subprocess.CalledProcessError as exc:
                    last = exc
                    if encoder == "h264_nvenc":
                        self._nvenc = False  # no usable NVIDIA encoder here: libx264 from now on
                    partial.unlink(missing_ok=True)
                    continue
                break
            else:
                raise RuntimeError(f"FFmpeg failed: {getattr(last, 'stderr', '') or last}"[:300])
            self._check(partial, info, size)
            partial.replace(target)
            log.info("Phone copy of %s ready: %s", source.name, target.name)
        finally:
            partial.unlink(missing_ok=True)
            self.preparing = None

    def _check(self, partial: Path, info: MediaInfo, size: tuple[int, int]) -> None:
        made = self._probe(partial)
        if (made.width, made.height) != size or made.rotation != 0 or made.audio != info.audio:
            raise ValueError(f"copy is {made.width}x{made.height} rotation={made.rotation} audio={made.audio}")
        if info.duration > 0 and abs(made.duration - info.duration) > 1.0:
            raise ValueError(f"copy lasts {made.duration:.1f} s, the original {info.duration:.1f} s")


def main(argv: list[str] | None = None) -> int:
    """``python -m sarae_agent.phone.proxy FILE...``: make the phone copies ahead of a LIVE (the first session after
    a new video otherwise sends the original while its copy is made)."""
    import sys

    from sarae_agent.config import paths

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    files = [Path(arg) for arg in (sys.argv[1:] if argv is None else argv)]
    if not files:
        print("usage: python -m sarae_agent.phone.proxy FILE...")
        return 2
    proxies = PhoneProxies(paths.root / "phone_media")
    for file in files:
        made = proxies.ensure(file)
        print(f"{file} -> {made}" if made != file else f"{file}: sent as it is (small enough, or the copy failed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
