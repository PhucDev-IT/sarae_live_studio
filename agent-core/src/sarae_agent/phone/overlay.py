"""Studio's overlays on the Android Live Studio phones (phone output: no OBS, so no Browser Source to draw them).

Each overlay of the revision the OverlayService stages is drawn once, on this PC, by the same renderer page OBS loads,
in still mode (`?still=<revision>#<index>`, desktop/src/features/overlay/obs/StillOverlayApp.tsx) in a headless
browser: fully shown, no animation, transparent, cropped to its box (plus a margin for text shadows). The PNGs are
kept under ``paths.phone/overlay-stills`` by content (overlay, the products and images it reads, renderer build), so
an unchanged overlay is never drawn again, and published as Studio Link image assets (content-addressed too: a phone
that has one does not download it again). Once drawn, the revision is reported READY to the OverlayService, as the OBS
page does.

On the phone, overlays are image layers above the video (the feed keeps its video items at the bottom of the
scene): a pool of ``MAX_AT_ONCE`` sources/items ``sarae.overlay.<n>``, filled bottom first with the overlays the
OverlayService has on screen now (`still_view`: same clock and schedules as OBS). An overlay shows only once that
phone has its picture. In/out animations become fades (item opacity, sent when it moved by FADE_STEP or reached an
end); slides and zoom do not move.

Never touches the video or the voice; every failure ends in "no overlay on the phone" plus a log line.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable

from sarae_agent.config import phone_output
from sarae_agent.phone.api import PhoneError, phone_link
from sarae_agent.phone.feed import SCENE, hub

log = logging.getLogger("sarae.phone")

CANVAS = (1080, 1920)          # the renderer's logical canvas (overlay geometry is in fractions of it)
MARGIN = 16                    # canvas pixels kept around a box (text shadows reach past it)
MAX_AT_ONCE = 4                # OverlayService.MAX_AT_ONCE: layers on the phone
PREFIX = "sarae.overlay."
TICK_SECONDS = 0.1
FADE_STEP = 0.15
RENDER_TIMEOUT_MS = 15_000
RENDER_RETRY = 30.0            # a revision that could not be drawn is tried again this long after
SYNC_TIMEOUT = 60.0
KEEP_DAYS = 30                 # a picture not used this long is deleted


def slot_id(n: int) -> str:
    return f"{PREFIX}{n}"


def box_of(overlay: dict) -> tuple[int, int, int, int]:
    """The overlay's box on the canvas, in pixels, with MARGIN around it, inside the canvas: (x, y, width, height)."""
    layout = overlay.get("layout") or {}
    width, height = CANVAS
    left = max(0, int(float(layout.get("x", 0)) * width) - MARGIN)
    top = max(0, int(float(layout.get("y", 0)) * height) - MARGIN)
    right = min(width, int(round((float(layout.get("x", 0)) + float(layout.get("width", 1))) * width)) + MARGIN)
    bottom = min(height, int(round((float(layout.get("y", 0)) + float(layout.get("height", 1))) * height)) + MARGIN)
    return left, top, max(1, right - left), max(1, bottom - top)


def _refs(overlay: dict) -> tuple[set[str], set[str]]:
    products = {str(overlay["product_id"])} if overlay.get("product_id") else set()
    assets: set[str] = set()
    for element in overlay.get("elements") or []:
        if element.get("product_id"):
            products.add(str(element["product_id"]))
        if element.get("asset_id"):
            assets.add(str(element["asset_id"]))
    return products, assets


def still_key(overlay: dict, scene: dict, build: str) -> str:
    """What the picture of `overlay` depends on: itself (timing aside), the products and images it reads, the renderer."""
    products, assets = _refs(overlay)
    drawn = {k: v for k, v in overlay.items() if k not in ("start_ms", "duration_ms", "show_ms", "enabled", "label")}
    content = {"overlay": drawn, "build": build,
               "products": {p: (scene.get("products") or {}).get(p) for p in sorted(products)},
               "assets": {a: (scene.get("assets") or {}).get(a) for a in sorted(assets)}}
    return hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:32]


# --- drawing ------------------------------------------------------------------------------------------------------
class StillRenderer:
    """Draws overlays to PNG files with the renderer page in a headless Chromium (Chrome, else Edge, else Playwright's
    own). The browser is started for a batch and closed after it (nothing kept running on an 8 GB PC)."""

    def __init__(self, cache_dir: Path):
        self.cache_dir = Path(cache_dir)

    def path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.png"

    def render(self, page_url: str, jobs: list[tuple[int, str, tuple[int, int, int, int]]]) -> None:
        """Draw each (index, key, box) whose file is missing. `page_url`: the still page of the revision, no hash.
        Pictures not used for KEEP_DAYS are deleted."""
        todo = []
        for job in jobs:
            path = self.path(job[1])
            if path.is_file():
                try:
                    os.utime(path)  # in use: kept
                except OSError:
                    pass
            else:
                todo.append(job)
        if not todo:
            return
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._prune()
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            browser = self._launch(playwright)
            try:
                page = browser.new_page(viewport={"width": CANVAS[0], "height": CANVAS[1]}, device_scale_factor=1)
                first = True
                for index, key, (x, y, width, height) in todo:
                    if first:
                        page.goto(f"{page_url}#{index}", wait_until="load")
                        first = False
                    else:
                        page.evaluate("i => { location.hash = '#' + i }", index)
                    page.wait_for_function(
                        "i => ['' + i, 'failed'].includes(document.documentElement.dataset.still || '')",
                        arg=index, timeout=RENDER_TIMEOUT_MS)
                    if page.evaluate("() => document.documentElement.dataset.still") == "failed":
                        raise RuntimeError(page.evaluate("() => document.documentElement.dataset.error || 'scene not read'"))
                    png = page.screenshot(clip={"x": x, "y": y, "width": width, "height": height},
                                          omit_background=True, type="png")
                    target = self.path(key)
                    temporary = target.with_suffix(".part")
                    temporary.write_bytes(png)
                    temporary.replace(target)
            finally:
                browser.close()

    def _prune(self) -> None:
        limit = time.time() - KEEP_DAYS * 86_400
        for path in self.cache_dir.glob("*.png"):
            try:
                if path.stat().st_mtime < limit:
                    path.unlink()
            except OSError:
                pass

    @staticmethod
    def _launch(playwright):
        problems = []
        for channel in ("chrome", "msedge", None):
            try:
                return playwright.chromium.launch(channel=channel, headless=True) if channel \
                    else playwright.chromium.launch(headless=True)
            except Exception as exc:  # noqa: BLE001 - that browser is not installed: the next one
                problems.append(f"{channel or 'chromium'}: {str(exc).splitlines()[0][:120]}")
        raise RuntimeError("no browser to draw overlays (" + "; ".join(problems) + ")")


# --- one phone ----------------------------------------------------------------------------------------------------
class _Phone:
    def __init__(self, device_id: str):
        self.id = device_id
        self.applied: list[tuple[str, int, int, int, int]] = []  # per pool slot, bottom first: (asset, box)
        self.opacity: list[float] = []
        self.clean = False          # leftover overlay layers of an earlier run removed on this link session
        self.has: set[str] = set()  # overlay picture assets this phone has (this link session)
        self.canvas = (720, 1280)


class PhoneOverlay:
    """Keeps the phones' overlay layers in step with the OverlayService (own threads; see the module docstring)."""

    def __init__(self, config, service, *, renderer: StillRenderer | None = None, cache_dir: Path | None = None,
                 clock: Callable[[], float] = time.monotonic, start: bool = True):
        from sarae_agent.config import paths

        self._config = config
        self._service = service
        self._renderer = renderer or StillRenderer(cache_dir or paths.phone / "overlay-stills")
        self._clock = clock
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._phones: dict[str, _Phone] = {}
        # revision -> {index: (asset id, box)}; the drawn revisions (the last few)
        self._stills: dict[str, dict[int, tuple[str, tuple[int, int, int, int]]]] = {}
        self._failed: dict[str, float] = {}
        self._syncing: set[str] = set()
        self.error: str | None = None
        self._hub = hub(config)
        self._hub.subscribe(self)
        self._threads: list[threading.Thread] = []
        if start:
            for target, name in ((self._run, "phone-overlay"), (self._run_render, "phone-overlay-draw")):
                thread = threading.Thread(target=target, name=name, daemon=True)
                thread.start()
                self._threads.append(thread)

    # --- hub listener ---------------------------------------------------------------------------------------------
    def on_device_connected(self, device_id: str) -> None:
        with self._lock:
            self._phones[device_id] = _Phone(device_id)  # a new link session: read the phone again
        self._wake.set()

    def on_phone_event(self, device_id: str, event_type: str, data: dict) -> None:
        if event_type == "asset.missing":
            with self._lock:
                phone = self._phones.get(device_id)
                if phone is not None:
                    phone.has.discard(str(data.get("asset_id") or ""))

    # --- drawing (own thread: a browser takes a second or two) ------------------------------------------------------
    def render_once(self) -> bool:
        """Draw the staged revision if it is not drawn yet; True when something was done."""
        stage = self._service.still_stage()
        if stage is None:
            return False
        revision = stage["revision"]
        with self._lock:
            if revision in self._stills:
                drawn = True
            elif self._clock() < self._failed.get(revision, 0.0):
                return False
            else:
                drawn = False
        if drawn:
            if stage["pending"]:
                self._service.renderer_ready({"revision": revision, "ok": True})
            return False
        overlays = stage["overlays"]
        server = self._service.server
        build = getattr(server, "build", "") or ""
        scene = self._service.scene_for(revision) or {}
        jobs = [(i, still_key(o, scene, build), box_of(o)) for i, o in enumerate(overlays)
                if o.get("enabled", True) is not False]
        started = self._clock()
        try:
            page = f"http://127.0.0.1:{server.port}/overlay/?t={self._service.token}&still={revision}"
            self._renderer.render(page, jobs)
            link = phone_link(self._config)
            stills = {i: (link.publish_file(self._renderer.path(key), "image"), box) for i, key, box in jobs}
        except Exception as exc:  # noqa: BLE001 - no overlay on the phone; never the video
            message = f"{type(exc).__name__}: {str(exc).splitlines()[0][:200] if str(exc) else ''}"
            log.warning("Phone overlay: could not draw revision %s: %s", revision, message)
            with self._lock:
                self._failed[revision] = self._clock() + RENDER_RETRY
                self.error = message
            if stage["pending"]:
                self._service.renderer_ready({"revision": revision, "ok": False, "missing": [message]})
            return True
        with self._lock:
            self._stills[revision] = stills
            for old in list(self._stills)[:-3]:
                del self._stills[old]
            self.error = None
        log.info("Phone overlay: revision %s drawn (%d overlay(s)) in %d ms", revision, len(stills),
                 int((self._clock() - started) * 1000))
        if stage["pending"]:
            self._service.renderer_ready({"revision": revision, "ok": True})
        self._wake.set()
        return True

    def _run_render(self) -> None:
        while not self._stop.is_set():
            try:
                if not self.render_once():
                    self._stop.wait(0.5)
            except Exception:  # noqa: BLE001
                log.exception("Phone overlay drawing failed")
                self._stop.wait(5.0)

    # --- the phones ---------------------------------------------------------------------------------------------
    def _sync(self, device_id: str, assets: list[str]) -> None:
        try:
            if phone_link(self._config).ensure_assets(device_id, assets, timeout=SYNC_TIMEOUT):
                with self._lock:
                    phone = self._phones.get(device_id)
                    if phone is not None:
                        phone.has.update(assets)
                self._wake.set()
        except PhoneError as exc:
            log.info("Phone %s: overlay pictures not synced: %s", device_id, exc)
        finally:
            with self._lock:
                self._syncing.discard(device_id)

    def _request_sync(self, phone: _Phone, assets: list[str]) -> None:
        missing = [a for a in dict.fromkeys(assets) if a not in phone.has]
        if not missing:
            return
        with self._lock:
            if phone.id in self._syncing:
                return
            self._syncing.add(phone.id)
        threading.Thread(target=self._sync, args=(phone.id, missing), name="phone-overlay-sync", daemon=True).start()

    def _clean(self, phone: _Phone) -> None:
        """First look on this link session: remove overlay layers left by an earlier run, read the canvas."""
        link = phone_link(self._config)
        doc = (link.request(phone.id, "document.get") or {}).get("document") or {}
        canvas = doc.get("canvas") or {}
        phone.canvas = (int(canvas.get("width") or 720), int(canvas.get("height") or 1280))
        scene = next((s for s in doc.get("scenes") or [] if isinstance(s, dict) and s.get("id") == SCENE), None)
        ops = [{"op": "item.remove", "scene_id": SCENE, "item_id": i["id"]} for i in (scene or {}).get("items") or []
               if isinstance(i, dict) and str(i.get("id", "")).startswith(PREFIX)]
        ops += [{"op": "source.remove", "source_id": s["id"]} for s in doc.get("sources") or []
                if isinstance(s, dict) and str(s.get("id", "")).startswith(PREFIX)]
        if ops:
            link.patch(phone.id, ops)
        phone.applied, phone.opacity, phone.clean = [], [], True

    def _item(self, phone: _Phone, n: int, box: tuple[int, int, int, int], opacity: float) -> dict:
        sx, sy = phone.canvas[0] / CANVAS[0], phone.canvas[1] / CANVAS[1]
        x, y, width, height = box
        return {"id": slot_id(n), "source_id": slot_id(n), "visible": True, "opacity": round(opacity, 3),
                "transform": {"x": round(x * sx, 2), "y": round(y * sy, 2), "width": round(width * sx, 2),
                              "height": round(height * sy, 2), "rotation": 0, "fit": "stretch"}}

    def apply(self, phone: _Phone, wanted: list[tuple[str, tuple[int, int, int, int], float]]) -> None:
        """Make the phone's overlay layers `wanted` (bottom first: asset, box, opacity)."""
        if not phone.clean:
            self._clean(phone)
        layers = [(asset, *box) for asset, box, _ in wanted]
        ops: list[dict[str, Any]] = []
        if layers != phone.applied:
            # Another set or order: every layer of ours out, then the wanted ones in, appended on top (above the video).
            for n in range(len(phone.applied)):
                ops.append({"op": "item.remove", "scene_id": SCENE, "item_id": slot_id(n)})
            for n, (asset, box, opacity) in enumerate(wanted):
                if n >= len(phone.applied) or phone.applied[n][0] != asset:
                    ops.append({"op": "source.upsert", "source": {"kind": "image", "id": slot_id(n),
                                                                  "name": f"Sarae overlay {n + 1}", "uri": f"asset://{asset}"}})
                ops.append({"op": "item.upsert", "scene_id": SCENE, "item": self._item(phone, n, box, opacity)})
            for n in range(len(wanted), len(phone.applied)):
                ops.append({"op": "source.remove", "source_id": slot_id(n)})
            opacity = [o for _, _, o in wanted]
        else:
            opacity = list(phone.opacity)
            for n, (_, _, value) in enumerate(wanted):
                if abs(value - opacity[n]) >= FADE_STEP or (value in (0.0, 1.0) and value != opacity[n]):
                    ops.append({"op": "item.set", "scene_id": SCENE, "item_id": slot_id(n), "opacity": round(value, 3)})
                    opacity[n] = value
        if ops:
            phone_link(self._config).patch(phone.id, ops)
        phone.applied, phone.opacity = layers, opacity

    def tick(self) -> None:
        """One pass over the connected phones."""
        link = phone_link(self._config)
        try:
            connected = list(link.connected_devices())
        except Exception:  # noqa: BLE001
            return
        view = self._service.still_view() if phone_output(self._config.get()) else {"revision": None, "shown": []}
        with self._lock:
            stills = self._stills.get(view.get("revision") or "", {})
            for device_id in connected:
                self._phones.setdefault(device_id, _Phone(device_id))
            phones = [self._phones[d] for d in connected]
        for phone in phones:
            if self._hub.is_locked(phone.id):
                continue
            self._request_sync(phone, [asset for asset, _ in stills.values()])
            wanted = [(stills[s["index"]][0], stills[s["index"]][1], float(s["opacity"]))
                      for s in view.get("shown") or [] if s["index"] in stills][:MAX_AT_ONCE]
            wanted = [w for w in wanted if w[0] in phone.has]
            try:
                self.apply(phone, wanted)
            except PhoneError as exc:
                if exc.code == "control_locked":
                    self._hub.set_locked(phone.id, True)
                log.info("Phone %s: overlay not applied: %s", phone.id, exc)
                phone.clean = False  # read the phone again next time

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.wait(TICK_SECONDS)
            self._wake.clear()
            if self._stop.is_set():
                return
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - never the video
                log.exception("Phone overlay tick failed")

    def status(self) -> dict:
        with self._lock:
            return {"drawn_revisions": list(self._stills), "error": self.error,
                    "phones": {p.id: {"layers": len(p.applied), "pictures": len(p.has)} for p in self._phones.values()}}

    def close(self) -> None:
        """Stop, and take our layers off the connected phones."""
        self._stop.set()
        self._wake.set()
        for thread in self._threads:
            thread.join(timeout=5)
        self._hub.unsubscribe(self)
        with self._lock:
            phones = list(self._phones.values())
        for phone in phones:
            if phone.applied and not self._hub.is_locked(phone.id):
                try:
                    self.apply(phone, [])
                except Exception:  # noqa: BLE001
                    log.info("Phone %s: overlay layers not removed on close", phone.id)
