"""Files phones download: published local files, their SHA-256 and Range/If-Range serving (ported from the
sarae-ai-live-studio gateway asset service).

- ``publish(path, kind)`` registers a local file under an id made from its bytes: ``<kind>_<first 32 hex of the
  SHA-256>`` (e.g. ``video_9f86d081884c7d659a2feaa0c55ad015``). The same bytes always get the same id, so a phone
  that holds them does not download them again; the id matches the app's id rule ``[A-Za-z0-9_.-]{1,64}``.
- SHA-256 per file is cached in memory and in SQLite by ``(path, size, mtime_ns)``; concurrent publishes of the same
  file share one computation. Hashing runs on the caller's thread, never on the event loop.
- ``revision`` is the first 16 hex characters of the SHA-256.
- Manifest entries carry no ``headers`` (the app sends its device token) and a URL relative to the link URL's origin
  (``/studio-link/v1/assets/<id>/content?rev=<revision>``), so they stay valid whatever LAN address the phone dials.
- ``GET|HEAD /studio-link/v1/assets/{id}/content``: single-range ``Range``, ``If-Range``, strong ``ETag`` (the
  SHA-256), ``Content-Length``, ``Accept-Ranges: bytes``, streamed in 256 KiB chunks. A file whose size or mtime
  changed since it was published no longer has that id: ``404``. Nothing lists files or folders; paths never leave
  this module.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import AsyncIterator, Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from . import db
from . import models as m

log = logging.getLogger("sarae.phone.assets")

CHUNK = 256 * 1024
KINDS = ("video", "audio", "image")
ASSET_ID = re.compile(r"^(video|audio|image)_[0-9a-f]{32}$")
_RANGE = re.compile(r"^\s*bytes\s*=\s*(\d*)\s*-\s*(\d*)\s*$", re.IGNORECASE)

MIME = {
    ".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".mkv": "video/x-matroska",
    ".webm": "video/webm", ".ts": "video/mp2t",
    ".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".ogg": "audio/ogg",
    ".opus": "audio/ogg", ".flac": "audio/flac",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif",
}
FALLBACK_MIME = {"video": "video/mp4", "audio": "audio/mpeg", "image": "image/png"}


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def asset_id_for(kind: str, sha256: str) -> str:
    return f"{kind}_{sha256[:32]}"


def content_url(asset_id: str, revision: str) -> str:
    return f"/studio-link/v1/assets/{asset_id}/content?rev={revision}"


class HashCache:
    """SHA-256 by ``(path, size, mtime_ns)``, in memory and in SQLite. Thread-safe; blocking."""

    def __init__(self, db_path: Path, clock: Callable[[], float] = time.time,
                 hasher: Callable[[Path], str] = file_sha256):
        self.db_path, self.clock, self.hasher = Path(db_path), clock, hasher
        self._memory: dict[tuple[str, int, int], str] = {}
        self._lock = threading.Lock()
        self._running: dict[tuple[str, int, int], threading.Lock] = {}
        self.computed = 0
        db.init(self.db_path)

    def _cached(self, key: str, size: int, mtime_ns: int) -> str | None:
        with db.connect(self.db_path) as conn:
            row = conn.execute("SELECT size, mtime_ns, sha256 FROM asset_hashes WHERE path = ?", (key,)).fetchone()
        return row["sha256"] if row and row["size"] == size and row["mtime_ns"] == mtime_ns else None

    def _store(self, key: str, size: int, mtime_ns: int, sha: str) -> None:
        with db.connect(self.db_path) as conn:
            conn.execute(
                "INSERT INTO asset_hashes (path, size, mtime_ns, sha256, computed_at) VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT(path) DO UPDATE SET size = excluded.size, mtime_ns = excluded.mtime_ns,"
                " sha256 = excluded.sha256, computed_at = excluded.computed_at",
                (key, size, mtime_ns, sha, int(self.clock())))

    def sha256(self, path: Path) -> tuple[str, int, int]:
        """``(sha256, size, mtime_ns)`` of the file as it is now."""
        st = path.stat()
        key = str(path)
        mark = (key, st.st_size, st.st_mtime_ns)
        with self._lock:
            sha = self._memory.get(mark)
            if sha:
                return sha, st.st_size, st.st_mtime_ns
            gate = self._running.setdefault(mark, threading.Lock())
        try:
            with gate:  # one computation per file version; the others wait for it and read the cache
                with self._lock:
                    sha = self._memory.get(mark)
                if not sha:
                    sha = self._cached(key, st.st_size, st.st_mtime_ns)
                    if not sha:
                        sha = self.hasher(path)
                        self.computed += 1
                        if path.stat().st_mtime_ns != st.st_mtime_ns:
                            raise OSError("the file changed while it was hashed")
                        self._store(key, st.st_size, st.st_mtime_ns, sha)
                    with self._lock:
                        self._memory[mark] = sha
                        if len(self._memory) > 5000:
                            self._memory.pop(next(iter(self._memory)))
        finally:
            with self._lock:
                self._running.pop(mark, None)
        return sha, st.st_size, st.st_mtime_ns


@dataclass(frozen=True)
class PublishedFile:
    id: str
    kind: str
    mime: str
    path: Path
    size: int
    mtime_ns: int
    sha256: str

    @property
    def revision(self) -> str:
        return self.sha256[:16]

    def entry(self) -> m.AssetEntry:
        return m.AssetEntry(id=self.id, kind=self.kind, mime=self.mime, size=self.size, sha256=self.sha256,  # type: ignore[arg-type]
                            revision=self.revision, url=content_url(self.id, self.revision))

    def __repr__(self) -> str:  # no paths in logs or reprs
        return f"PublishedFile(id={self.id!r}, kind={self.kind!r}, size={self.size})"


class AssetRegistry:
    """Published files by asset id. Thread-safe."""

    def __init__(self, cache: HashCache):
        self.cache = cache
        self._files: dict[str, PublishedFile] = {}
        self._lock = threading.Lock()

    def publish(self, path: Path, kind: str) -> PublishedFile:
        if kind not in KINDS:
            raise ValueError(f"unknown asset kind {kind!r}")
        path = Path(path).resolve()
        if not path.is_file():
            raise FileNotFoundError("no such file")
        sha, size, mtime_ns = self.cache.sha256(path)
        f = PublishedFile(asset_id_for(kind, sha), kind, MIME.get(path.suffix.lower(), FALLBACK_MIME[kind]), path,
                          size, mtime_ns, sha)
        with self._lock:
            self._files[f.id] = f
        return f

    def get(self, asset_id: str) -> PublishedFile | None:
        if not isinstance(asset_id, str) or not ASSET_ID.match(asset_id):
            return None
        with self._lock:
            return self._files.get(asset_id)

    def current(self, asset_id: str) -> PublishedFile | None:
        """The published file if its bytes on disk are still the published ones (same size and mtime)."""
        f = self.get(asset_id)
        if f is None:
            return None
        try:
            st = f.path.stat()
        except OSError:
            return None
        if st.st_size != f.size or st.st_mtime_ns != f.mtime_ns:
            return None
        return f


def parse_range(header: str | None, size: int) -> tuple[int, int] | None | str:
    """``(start, end)`` inclusive for one satisfiable range, ``None`` to serve the whole file (no header, several
    ranges or a header that does not parse — ignored as RFC 9110 allows), ``"unsatisfiable"`` for 416."""
    if not header:
        return None
    if "," in header:
        return None
    match = _RANGE.match(header)
    if not match or not (match.group(1) or match.group(2)):
        return None
    first, last = match.group(1), match.group(2)
    if first:
        start = int(first)
        end = min(int(last), size - 1) if last else size - 1
        if last and int(last) < start:
            return None
        if start >= size:
            return "unsatisfiable"
        return start, end
    suffix = int(last)
    if suffix == 0 or size == 0:
        return "unsatisfiable"
    return max(0, size - suffix), size - 1


async def _stream(path: Path, start: int, length: int) -> AsyncIterator[bytes]:
    f = await asyncio.to_thread(open, path, "rb")
    try:
        await asyncio.to_thread(f.seek, start)
        remaining = length
        while remaining > 0:
            chunk = await asyncio.to_thread(f.read, min(CHUNK, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk
    finally:
        await asyncio.to_thread(f.close)


def install_asset_routes(app: FastAPI, registry: AssetRegistry, authenticate: Callable[[Request], object],
                         error: Callable[..., JSONResponse]) -> None:
    """Adds the content route to the device app. ``authenticate`` raises ``Refused`` without a valid device token."""

    @app.api_route("/studio-link/v1/assets/{asset_id}/content", methods=["GET", "HEAD"])
    async def content(asset_id: str, request: Request) -> Response:
        device = authenticate(request)
        f = await asyncio.to_thread(registry.current, asset_id)
        if f is None:
            return error(404, "not_found", "No such asset.")
        rev = request.query_params.get("rev")
        if rev is not None and rev != f.revision:
            return JSONResponse({"error": {"code": "asset_revision_changed",
                                           "message": "The asset changed; sync it again.",
                                           "revision": f.revision}}, status_code=409)
        size, etag = f.size, f'"{f.sha256}"'
        headers = {"ETag": etag, "Accept-Ranges": "bytes", "Cache-Control": "private, max-age=86400",
                   "X-Content-Type-Options": "nosniff"}
        asked = request.headers.get("range")
        if_range = request.headers.get("if-range")
        if asked and if_range is not None and if_range.strip() != etag:
            asked = None  # the copy the app holds is not this one: send the whole file
        span = parse_range(asked, size)
        if span == "unsatisfiable":
            return Response(status_code=416, headers={**headers, "Content-Range": f"bytes */{size}"})
        if span is None:
            start, end, status = 0, size - 1, 200
        else:
            start, end = span  # type: ignore[misc]
            status = 206
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        length = max(0, end - start + 1)
        headers["Content-Length"] = str(length)
        log.info("device %s: asset %s %d bytes from %d", getattr(device, "device_id", "?"), f.id, length, start)
        if request.method == "HEAD" or length == 0:
            return Response(status_code=status, headers=headers, media_type=f.mime)
        return StreamingResponse(_stream(f.path, start, length), status_code=status, headers=headers,
                                 media_type=f.mime)
