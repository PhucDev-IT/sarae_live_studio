"""Cut parts out of a library video with FFmpeg, and move its pin markers and overlays with the cut.

Two modes:

* ``precise``: re-encodes (H.264/AAC MP4), so every cut lands exactly where it was asked. Slow, CPU-heavy.
* ``fast``: copies the streams, so it takes seconds and keeps the quality, but a kept part can only start
  on a keyframe: each kept part starts at the first keyframe at or after its asked start, so nothing the
  operator removed survives (up to one keyframe interval of kept footage is lost instead).

``Segment`` records where each kept part came from and where it lands in the result; ``shift_time``
maps an old position to the new video, and the marker/overlay helpers use it.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from sarae_agent.bundled import bundled_tool
from . import overlays as overlay_rules
from .media_thumbnails import resolve_ffmpeg
from .models import StudioError

MAX_RANGES = 100
# A kept part shorter than this is dropped: a few frames between two removed parts are a mistake.
MIN_PART_MS = 100
MIN_RESULT_MS = 1000
MODES = ("fast", "precise")
PRIORITY = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass(frozen=True)
class Segment:
    """One kept part: [src_start, src_end) of the old video plays at [out_start, out_start + length)."""
    src_start: int
    src_end: int
    out_start: int

    @property
    def length(self) -> int:
        return self.src_end - self.src_start


def removed_ranges(raw: object, duration_ms: int) -> list[tuple[int, int]]:
    """The asked ranges, clipped to the video, sorted and merged."""
    if not isinstance(raw, list) or not raw or len(raw) > MAX_RANGES:
        raise StudioError("VALIDATION_ERROR", f"Chọn từ 1 đến {MAX_RANGES} đoạn cần cắt bỏ.", {"field": "remove"})
    ranges = []
    for index, item in enumerate(raw):
        start, end = (item.get("start_ms"), item.get("end_ms")) if isinstance(item, dict) else (None, None)
        if (not isinstance(item, dict) or set(item) - {"start_ms", "end_ms"}
                or any(isinstance(v, bool) or not isinstance(v, int) for v in (start, end))
                or start < 0 or end <= start):
            raise StudioError("VALIDATION_ERROR", "Một đoạn cắt không hợp lệ.", {"field": "remove", "index": index})
        start, end = min(start, duration_ms), min(end, duration_ms)
        if end > start:
            ranges.append((start, end))
    merged: list[list[int]] = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    if not merged:
        raise StudioError("VALIDATION_ERROR", "Các đoạn cắt nằm ngoài video.", {"field": "remove"})
    return [(start, end) for start, end in merged]


def kept_parts(removed: list[tuple[int, int]], duration_ms: int) -> list[tuple[int, int]]:
    parts, cursor = [], 0
    for start, end in removed:
        if start - cursor >= MIN_PART_MS:
            parts.append((cursor, start))
        cursor = max(cursor, end)
    if duration_ms - cursor >= MIN_PART_MS:
        parts.append((cursor, duration_ms))
    return parts


def snap_to_keyframes(parts: list[tuple[int, int]], keyframes: list[int]) -> list[tuple[int, int]]:
    """Fast mode: each part starts at the first keyframe at or after its start (0 stays 0)."""
    snapped = []
    for start, end in parts:
        if start > 0:
            start = next((k for k in keyframes if k >= start), end)
        if end - start >= MIN_PART_MS:
            snapped.append((start, end))
    return snapped


def segments(parts: list[tuple[int, int]]) -> list[Segment]:
    result, out = [], 0
    for start, end in parts:
        result.append(Segment(start, end, out))
        out += end - start
    return result


def result_length(plan: list[Segment]) -> int:
    return plan[-1].out_start + plan[-1].length if plan else 0


def shift_time(at_ms: int, plan: list[Segment]) -> int:
    """Where an old position lands: inside a removed part, where the video continues after it."""
    for segment in plan:
        if at_ms < segment.src_start:
            return segment.out_start
        if at_ms < segment.src_end:
            return segment.out_start + at_ms - segment.src_start
    return result_length(plan)


def shift_markers(markers: list[dict], plan: list[Segment]) -> list[dict]:
    """Markers inside a removed part move to the cut; at one position the last one wins (it is the state
    the video had when it left the removed part). Markers past the end are dropped."""
    end = result_length(plan)
    by_time: dict[int, dict] = {}
    for marker in sorted(markers, key=lambda m: (m["at_ms"], m.get("seq", 0))):
        at = shift_time(marker["at_ms"], plan)
        if at < end:
            by_time.pop(at, None)
            by_time[at] = {"at_ms": at, "action": marker["action"], "product_id": marker.get("product_id")}
    return sorted(by_time.values(), key=lambda m: m["at_ms"])


def shift_overlays(overlays: list[dict], plan: list[Segment]) -> tuple[list[dict], int]:
    """(overlays that still show at least MIN_DURATION_MS, how many were dropped)."""
    kept, dropped = [], 0
    for overlay in overlays:
        overlay = {key: value for key, value in overlay.items() if key not in ("id", "media_id")}
        start = shift_time(overlay["start_ms"], plan)
        length = shift_time(overlay["start_ms"] + overlay["duration_ms"], plan) - start
        if length < overlay_rules.MIN_DURATION_MS:
            dropped += 1
            continue
        animations = overlay["animation_in"]["duration_ms"] + overlay["animation_out"]["duration_ms"]
        if animations > length:
            scale = length / animations
            overlay["animation_in"] = {**overlay["animation_in"], "duration_ms": int(overlay["animation_in"]["duration_ms"] * scale)}
            overlay["animation_out"] = {**overlay["animation_out"], "duration_ms": int(overlay["animation_out"]["duration_ms"] * scale)}
        kept.append({**overlay, "start_ms": start, "duration_ms": length})
    return kept, dropped


# --- FFmpeg ---------------------------------------------------------------------------------------

def _ffprobe() -> str:
    executable = bundled_tool("ffprobe") or shutil.which("ffprobe")
    if not executable:
        raise StudioError("PROBE_UNAVAILABLE", "Cần FFmpeg (ffprobe) để cắt video.")
    return executable


def _probe_text(source: Path, allowed: set[str], args: list[str], timeout: float) -> str:
    with tempfile.TemporaryFile() as output:
        result = subprocess.run(
            [_ffprobe(), "-v", "error", "-protocol_whitelist", "file", "-format_whitelist", ",".join(sorted(allowed)),
             *args, str(source)],
            stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL, timeout=timeout, check=False,
            creationflags=PRIORITY)
        output.seek(0)
        text = output.read(64 * 1024 * 1024).decode("utf-8", "replace")
    if result.returncode:
        raise StudioError("CUT_FAILED", "FFmpeg không đọc được video này.")
    return text


def has_audio(source: Path, allowed: set[str]) -> bool:
    return bool(_probe_text(source, allowed, ["-select_streams", "a:0", "-show_entries", "stream=index",
                                              "-of", "csv=p=0"], 30).strip())


def keyframes(source: Path, allowed: set[str]) -> list[int]:
    """Keyframe positions (ms) of the first video stream, read from packet flags (no decoding)."""
    text = _probe_text(source, allowed, ["-select_streams", "v:0", "-show_entries", "packet=pts_time,flags",
                                         "-of", "csv=p=0"], 300)
    frames = set()
    for line in text.splitlines():
        time, _, flags = line.partition(",")
        if "K" in flags:
            try:
                frames.add(round(float(time) * 1000))
            except ValueError:
                continue
    return sorted(frames)


class Cancelled(Exception):
    pass


class Runner:
    """Runs one FFmpeg process at a time; ``cancel`` kills the running one."""

    def __init__(self):
        self._lock = threading.Lock()
        self._process: subprocess.Popen | None = None
        self.cancelled = False

    def cancel(self) -> None:
        with self._lock:
            self.cancelled = True
            if self._process is not None and self._process.poll() is None:
                self._process.kill()

    def run(self, args: list[str], on_progress: Callable[[int], None] | None = None) -> None:
        """Run FFmpeg; ``on_progress`` receives the output position (ms) from ``-progress pipe:1``."""
        executable = resolve_ffmpeg()
        with tempfile.TemporaryFile() as errors:
            with self._lock:
                if self.cancelled:
                    raise Cancelled()
                process = self._process = subprocess.Popen(
                    [executable, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", *args,
                     "-progress", "pipe:1", "-nostats"],
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors, creationflags=PRIORITY)
            try:
                for raw in process.stdout:
                    key, _, value = raw.decode("ascii", "replace").strip().partition("=")
                    if key == "out_time_us" and on_progress and value.lstrip("-").isdigit():
                        on_progress(max(0, int(value) // 1000))
                code = process.wait()
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                process.stdout.close()
                with self._lock:
                    self._process = None
            if self.cancelled:
                raise Cancelled()
            if code:
                errors.seek(0)
                detail = errors.read(4000).decode("utf-8", "replace").strip().splitlines()
                raise StudioError("CUT_FAILED", "FFmpeg không cắt được video này.",
                                  {"ffmpeg": detail[-1][:300] if detail else ""})


# Precise cuts encode with the graphics card when FFmpeg can (NVIDIA, Intel, AMD), else on the CPU.
ENCODERS = {
    "h264_nvenc": (["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "20", "-b:v", "0"], "yuv420p"),
    "h264_qsv": (["-c:v", "h264_qsv", "-preset", "faster", "-global_quality", "21"], "nv12"),
    "h264_amf": (["-c:v", "h264_amf", "-quality", "speed", "-rc", "cqp", "-qp_i", "20", "-qp_p", "22"], "yuv420p"),
    "libx264": (["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"], "yuv420p"),
}
_encoder: str | None = None
_encoder_lock = threading.Lock()


def video_encoder() -> str:
    """The first encoder that really encodes a few frames here (a listed encoder may have no device); cached."""
    global _encoder
    with _encoder_lock:
        if _encoder is None:
            _encoder = "libx264"
            for name in ("h264_nvenc", "h264_qsv", "h264_amf"):
                try:
                    result = subprocess.run(
                        [resolve_ffmpeg(), "-hide_banner", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i",
                         "color=c=black:s=256x256:r=20:d=0.5", "-vf", f"format={ENCODERS[name][1]}",
                         *ENCODERS[name][0], "-f", "null", "-"],
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        timeout=20, check=False, creationflags=PRIORITY)
                except (OSError, subprocess.TimeoutExpired):
                    continue
                if result.returncode == 0:
                    _encoder = name
                    break
        return _encoder


def _cpu_from_now_on() -> None:
    global _encoder
    with _encoder_lock:
        _encoder = "libx264"


def cut_precise(source: Path, target: Path, allowed: set[str], parts: list[tuple[int, int]], runner: Runner,
                on_progress: Callable[[float], None]) -> str:
    """One pass: trim each kept part, join them, encode H.264/AAC into an MP4. Returns the encoder used;
    a graphics-card encoder that fails falls back to the CPU (and stays there for this run of the Core)."""
    audio = has_audio(source, allowed)
    total = sum(end - start for start, end in parts) or 1
    encoder = video_encoder()
    while True:
        options, pixels = ENCODERS[encoder]
        filters, inputs = [], []
        for index, (start, end) in enumerate(parts):
            span = f"start={start / 1000:.3f}:end={end / 1000:.3f}"
            filters.append(f"[0:v:0]trim={span},setpts=PTS-STARTPTS[v{index}]")
            inputs.append(f"[v{index}]")
            if audio:
                filters.append(f"[0:a:0]atrim={span},asetpts=PTS-STARTPTS[a{index}]")
                inputs.append(f"[a{index}]")
        filters.append("".join(inputs) + f"concat=n={len(parts)}:v=1:a={int(audio)}[joined]" + ("[a]" if audio else ""))
        # H.264 in 4:2:0 needs even dimensions.
        filters.append(f"[joined]scale=trunc(iw/2)*2:trunc(ih/2)*2,format={pixels}[v]")
        try:
            runner.run(["-protocol_whitelist", "file", "-format_whitelist", ",".join(sorted(allowed)),
                        "-i", str(source), "-filter_complex", ";".join(filters),
                        "-map", "[v]", *(["-map", "[a]"] if audio else []), *options,
                        *(["-c:a", "aac", "-b:a", "192k"] if audio else []),
                        "-movflags", "+faststart", "-f", "mp4", str(target)],
                       lambda ms: on_progress(min(1.0, ms / total)))
            return encoder
        except StudioError as exc:
            if encoder == "libx264" or exc.code != "CUT_FAILED":
                raise
            _cpu_from_now_on()
            encoder = "libx264"


def cut_fast(source: Path, target: Path, allowed: set[str], parts: list[tuple[int, int]], work: Path,
             runner: Runner, on_progress: Callable[[float], None]) -> None:
    """One copy pass: the concat demuxer reads each kept part (each starts on a keyframe) straight from the
    source, so nothing is encoded and the video is written once."""
    # Concat-list quoting: a ' inside '…' is written as '\''.
    name = str(source.resolve()).replace("\\", "/").replace("'", "'\\''")
    listing = []
    for start, end in parts:
        listing.append(f"file '{name}'")
        if start:
            # 1 ms past the keyframe: the demuxer then starts on exactly that keyframe.
            listing.append(f"inpoint {(start + 1) / 1000:.3f}")
        listing.append(f"outpoint {end / 1000:.3f}")
    (work / "parts.txt").write_text("\n".join(listing) + "\n", encoding="utf-8")
    total = sum(end - start for start, end in parts) or 1
    suffix = source.suffix.lower()
    runner.run(["-f", "concat", "-safe", "0", "-protocol_whitelist", "file", "-i", str(work / "parts.txt"),
                "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy",
                *(["-movflags", "+faststart"] if suffix in (".mp4", ".m4v", ".mov") else []), str(target)],
               lambda ms: on_progress(min(1.0, ms / total)))
    on_progress(1.0)


def file_digest(path: Path) -> tuple[str, int]:
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def replace_with_retry(source: Path, target: Path, attempts: int = 20, delay: float = 0.5) -> None:
    """Windows refuses to replace a file another reader has open (a preview stream): retry briefly."""
    for attempt in range(attempts):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise StudioError("MEDIA_BUSY", "Video đang được mở ở nơi khác (xem thử, OBS). Đóng nó rồi thử lại.")
            threading.Event().wait(delay)
