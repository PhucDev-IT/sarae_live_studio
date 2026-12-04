"""Phone output: Studio's overlays drawn as pictures on this PC and shown as image layers above the video (fake
PhoneLink and a fake still renderer; the OverlayService side is in test_overlay.py)."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from sarae_agent.config import ConfigStore
from sarae_agent.phone.api import set_phone_link
from sarae_agent.phone.feed import SCENE
from sarae_agent.phone.overlay import FADE_STEP, RENDER_RETRY, PhoneOverlay, box_of, still_key
from test_phone_feed import DEV, Clock, FakePhone

VIDEO_ITEM = {"id": "sarae.video.item.a", "source_id": "sarae.video.a", "visible": True,
              "transform": {"x": 0, "y": 0, "width": 720, "height": 1280}}


def overlay(i, x=0.1, y=0.7, width=0.8, height=0.1, product=None):
    return {"id": f"o{i}", "media_id": "m", "start_ms": 0, "duration_ms": 60_000, "product_id": product,
            "layout": {"x": x, "y": y, "width": width, "height": height, "z_index": 0, "opacity": 1},
            "animation_in": {"name": "fade", "duration_ms": 300}, "animation_out": {"name": "fade", "duration_ms": 300},
            "elements": [{"kind": "text", "text": f"#{i}"}]}


class FakeService:
    """The OverlayService as PhoneOverlay sees it."""

    def __init__(self):
        self.stage = None
        self.view = {"revision": None, "shown": []}
        self.ready: list[dict] = []
        self.scenes: dict[str, dict] = {}
        self.server = SimpleNamespace(port=17892, build="build-1")
        self.token = "tok"

    def put(self, revision, overlays, products=None, pending=True):
        self.scenes[revision] = {"overlays": overlays, "products": products or {}, "assets": {}}
        self.stage = {"revision": revision, "pending": pending, "overlays": overlays}

    def still_stage(self):
        return self.stage

    def still_view(self):
        return self.view

    def renderer_ready(self, body):
        self.ready.append(body)
        return {"accepted": True}

    def scene_for(self, revision):
        return self.scenes.get(revision)


class FakeRenderer:
    def __init__(self, folder: Path):
        self.folder = folder
        self.calls: list[tuple[str, list]] = []
        self.fail: Exception | None = None

    def path(self, key):
        return self.folder / f"{key}.png"

    def render(self, page_url, jobs):
        self.calls.append((page_url, [j for j in jobs if not self.path(j[1]).is_file()]))
        if self.fail is not None:
            raise self.fail
        for _, key, _ in jobs:
            self.path(key).write_bytes(b"png")


@pytest.fixture()
def rig(home, tmp_path):
    phone = FakePhone()
    doc = phone.docs[DEV]
    doc["canvas"] = {"width": 720, "height": 1280, "fps": 30}
    doc["sources"].append({"kind": "video_file", "id": "sarae.video.a", "playlist": ["asset://v"]})
    doc["scenes"].append({"id": SCENE, "name": "Sarae LIVE", "items": [dict(VIDEO_ITEM)]})
    set_phone_link(phone)
    config = ConfigStore()
    config.update({"audio": {"voice_output": "phone"}})
    service = FakeService()
    renderer = FakeRenderer(tmp_path)
    clock = Clock()
    stills = PhoneOverlay(config, service, renderer=renderer, clock=clock, start=False)
    stills._request_sync = lambda phone_, assets: phone_.has.update(  # inline sync (no thread) in tests
        a for a in assets if a not in phone.refuse_assets)
    yield stills, service, phone, renderer, clock
    set_phone_link(None)


def items(phone):
    scene = next(s for s in phone.docs[DEV]["scenes"] if s["id"] == SCENE)
    return scene["items"]


def overlay_sources(phone):
    return {s["id"]: s for s in phone.docs[DEV]["sources"] if s["id"].startswith("sarae.overlay.")}


def test_box_has_a_margin_and_stays_on_the_canvas():
    assert box_of(overlay(0, x=0.1, y=0.7, width=0.8, height=0.1)) == (92, 1328, 896, 224)
    assert box_of(overlay(0, x=0, y=0, width=1, height=1)) == (0, 0, 1080, 1920)


def test_still_key_changes_with_what_the_picture_shows_only():
    scene = {"products": {"p": {"name": "Áo", "price": 100}}, "assets": {}}
    base = still_key(overlay(0, product="p"), scene, "b")
    assert still_key({**overlay(0, product="p"), "start_ms": 999}, scene, "b") == base, "timing is not in the picture"
    assert still_key(overlay(0, product="p"), {"products": {"p": {"name": "Áo", "price": 90}}}, "b") != base
    assert still_key(overlay(0, product="p"), scene, "b2") != base, "another renderer build draws again"


def test_the_staged_revision_is_drawn_once_published_and_reported_ready(rig):
    stills, service, phone, renderer, clock = rig
    service.put("r1", [overlay(0), overlay(1, y=0.1)])
    assert stills.render_once()
    page, jobs = renderer.calls[0]
    assert page == "http://127.0.0.1:17892/overlay/?t=tok&still=r1"
    assert [(i, box) for i, _, box in jobs] == [(0, box_of(overlay(0))), (1, box_of(overlay(1, y=0.1)))]
    assert [entry[2] for entry in phone.log if entry[0] == "publish"] == ["image", "image"]
    assert service.ready == [{"revision": "r1", "ok": True}]
    service.put("r2", [overlay(0), overlay(1, y=0.2)])  # one overlay changed
    stills.render_once()
    assert len(renderer.calls[1][1]) == 1, "an unchanged overlay is not drawn again"


def test_drawing_fails_reports_not_ready_and_tries_again_later(rig):
    stills, service, phone, renderer, clock = rig
    service.put("r1", [overlay(0)])
    renderer.fail = RuntimeError("no browser to draw overlays")
    stills.render_once()
    assert service.ready[-1]["ok"] is False and stills.status()["error"].startswith("RuntimeError")
    renderer.fail = None
    assert not stills.render_once(), "not again at once"
    clock.now += RENDER_RETRY + 1
    stills.render_once()
    assert service.ready[-1] == {"revision": "r1", "ok": True}


def test_shown_overlays_are_image_layers_above_the_video_scaled_to_the_phone(rig):
    stills, service, phone, renderer, clock = rig
    service.put("r1", [overlay(0), overlay(1, y=0.1)])
    stills.render_once()
    service.view = {"revision": "r1", "shown": [{"index": 1, "opacity": 1.0}, {"index": 0, "opacity": 0.5}]}
    stills.tick()
    assert [i["id"] for i in items(phone)] == ["sarae.video.item.a", "sarae.overlay.0", "sarae.overlay.1"]
    sources = overlay_sources(phone)
    assert sources["sarae.overlay.0"]["kind"] == "image"
    asset1 = stills._stills["r1"][1][0]
    assert sources["sarae.overlay.0"]["uri"] == f"asset://{asset1}", "bottom layer: the first shown"
    top = items(phone)[2]
    x, y, width, height = box_of(overlay(0))
    scale = 720 / 1080
    assert top["transform"] == {"x": round(x * scale, 2), "y": round(y * scale, 2), "width": round(width * scale, 2),
                                "height": round(height * scale, 2), "rotation": 0, "fit": "stretch"}
    assert top["opacity"] == 0.5


def test_a_fade_sends_only_steps_and_the_ends(rig):
    stills, service, phone, renderer, clock = rig
    service.put("r1", [overlay(0)])
    stills.render_once()
    service.view = {"revision": "r1", "shown": [{"index": 0, "opacity": 0.1}]}
    stills.tick()
    patches = len([e for e in phone.log if e[0] == "patch"])
    service.view["shown"][0]["opacity"] = 0.1 + FADE_STEP / 2
    stills.tick()
    assert len([e for e in phone.log if e[0] == "patch"]) == patches, "a small change is not sent"
    service.view["shown"][0]["opacity"] = 1.0
    stills.tick()
    last = [e for e in phone.log if e[0] == "patch"][-1][2]
    assert last == [{"op": "item.set", "scene_id": SCENE, "item_id": "sarae.overlay.0", "opacity": 1.0}]


def test_hidden_overlays_leave_the_phone_and_close_cleans_up(rig):
    stills, service, phone, renderer, clock = rig
    service.put("r1", [overlay(0), overlay(1)])
    stills.render_once()
    service.view = {"revision": "r1", "shown": [{"index": 0, "opacity": 1.0}, {"index": 1, "opacity": 1.0}]}
    stills.tick()
    service.view = {"revision": "r1", "shown": [{"index": 1, "opacity": 1.0}]}
    stills.tick()
    assert [i["id"] for i in items(phone)] == ["sarae.video.item.a", "sarae.overlay.0"]
    assert set(overlay_sources(phone)) == {"sarae.overlay.0"}
    stills.close()
    assert [i["id"] for i in items(phone)] == ["sarae.video.item.a"] and overlay_sources(phone) == {}


def test_an_overlay_shows_only_once_the_phone_has_its_picture(rig):
    stills, service, phone, renderer, clock = rig
    service.put("r1", [overlay(0)])
    stills.render_once()
    phone.refuse_assets.add(stills._stills["r1"][0][0])
    service.view = {"revision": "r1", "shown": [{"index": 0, "opacity": 1.0}]}
    stills.tick()
    assert [i["id"] for i in items(phone)] == ["sarae.video.item.a"]


def test_layers_left_by_an_earlier_run_are_removed(rig):
    stills, service, phone, renderer, clock = rig
    doc = phone.docs[DEV]
    doc["sources"].append({"kind": "image", "id": "sarae.overlay.3", "uri": "asset://old"})
    items(phone).append({"id": "sarae.overlay.3", "source_id": "sarae.overlay.3", "visible": True,
                         "transform": {"x": 0, "y": 0, "width": 10, "height": 10}})
    stills.tick()
    assert [i["id"] for i in items(phone)] == ["sarae.video.item.a"] and overlay_sources(phone) == {}


def test_a_locked_phone_is_left_alone(rig):
    stills, service, phone, renderer, clock = rig
    service.put("r1", [overlay(0)])
    stills.render_once()
    phone.locked.add(DEV)
    stills._hub.set_locked(DEV, True)
    service.view = {"revision": "r1", "shown": [{"index": 0, "opacity": 1.0}]}
    stills.tick()
    assert not [e for e in phone.log if e[0] == "patch"]
