"""Phone output: PhoneFeed makes an Android Live Studio phone play the LIVE video on VirtualObs' clock (fake PhoneLink)."""
from __future__ import annotations

import copy
from dataclasses import dataclass
from pathlib import Path

import pytest

from sarae_agent.config import ConfigStore
from sarae_agent.obs.camera import ENDED, NONE, PAUSED, PLAYING, STOPPED
from sarae_agent.phone import feed as feed_module
from sarae_agent.phone.api import PhoneError, set_phone_link
from sarae_agent.phone.feed import PhoneFeed, presync

DEV = "dev-1"
A, B = "sarae.video.a", "sarae.video.b"
ITEM_A, ITEM_B = "sarae.item.video.a", "sarae.item.video.b"


# --- a phone running Android Live Studio, as far as Studio Link shows it ----------------------------------------------
def initial_document() -> dict:
    return {"schema": 1, "revision": 3, "canvas": {"width": 1080, "height": 1920, "fps": 30},
            "sources": [{"kind": "color", "id": "bg", "color": "#FF000000"}],
            "scenes": [{"id": "main", "name": "Main", "items": [{"id": "bg-item", "source_id": "bg", "visible": True,
                                                                  "transform": {"x": 0, "y": 0, "width": 1080,
                                                                                "height": 1920}}]}],
            "program": {"scene_id": "main"}}


class FakePhone:
    """Applies document.patch like core/StudioReducer.kt (upserts by id, item index, item.set, audio.set; all or
    nothing), answers document.get / status.get, records source.control, and lets tests send events."""

    def __init__(self, devices=(DEV,)):
        self.online = list(devices)
        self.docs = {d: initial_document() for d in devices}
        self.states: dict[str, dict[str, str]] = {d: {} for d in devices}
        self.locked: set[str] = set()
        self.log: list[tuple] = []          # every call that reaches a phone, in order
        self.controls: list[tuple] = []     # (device, source, action, position)
        self.ensured: list[tuple] = []      # (device, asset ids)
        self.refuse_assets: set[str] = set()
        self.preloads: dict[str, set[str]] = {d: set() for d in devices}
        self.refuse_preload = False
        self._connected = []
        self._events = []

    # lifecycle (unused by the director)
    def start(self): pass
    def stop(self): pass
    def create_invite(self): return {}
    def revoke(self, device_id): pass

    def status(self):
        return {"devices": [{"device_id": d, "control_locked": d in self.locked} for d in self.online]}

    def connected_devices(self):
        return list(self.online)

    def publish_file(self, path, kind):
        self.log.append(("publish", Path(path).name, kind))
        return "sha-" + Path(path).stem

    def _check(self, device_id, mutating=True):
        if device_id not in self.online:
            raise PhoneError("offline")
        if mutating and device_id in self.locked:
            raise PhoneError("control_locked", "Đang điều khiển tại máy", retryable=True)

    def ensure_assets(self, device_id, asset_ids, timeout=120.0):
        self._check(device_id, mutating=False)
        self.ensured.append((device_id, list(asset_ids)))
        self.log.append(("ensure", device_id, tuple(asset_ids)))
        return not (set(asset_ids) & self.refuse_assets)

    def patch(self, device_id, ops, secrets=None, timeout=5.0):
        self._check(device_id)
        self.log.append(("patch", device_id, copy.deepcopy(ops)))
        doc = copy.deepcopy(self.docs[device_id])
        for op in ops:
            self._apply(doc, op)
        doc["revision"] += 1
        self.docs[device_id] = doc
        ids = {s["id"] for s in doc["sources"]}
        on_program = self._program_sources(device_id)
        self.preloads[device_id] = {p for p in self.preloads.get(device_id, set()) if p in ids and p not in on_program}
        return {"revision": doc["revision"]}

    def _program_sources(self, device_id):
        doc = self.docs[device_id]
        scene = next((s for s in doc["scenes"] if s["id"] == doc["program"]["scene_id"]), None)
        return {i["source_id"] for i in (scene or {}).get("items", [])}

    def decoding(self, device_id=DEV) -> set[str]:
        """Video sources the phone decodes now (engine DecoderBudget): in the program scene, or preloaded."""
        doc = self.docs[device_id]
        videos = {s["id"] for s in doc["sources"] if s["kind"] == "video_file"}
        return (self._program_sources(device_id) | self.preloads.get(device_id, set())) & videos

    @staticmethod
    def _apply(doc, op):
        def scene(scene_id):
            found = next((s for s in doc["scenes"] if s["id"] == scene_id), None)
            if found is None:
                raise PhoneError("not_found", f"scene '{scene_id}'")
            return found

        kind = op["op"]
        if kind == "source.upsert":
            doc["sources"] = [s for s in doc["sources"] if s["id"] != op["source"]["id"]] + [op["source"]]
        elif kind == "scene.upsert":
            doc["scenes"] = [s for s in doc["scenes"] if s["id"] != op["scene"]["id"]] + [op["scene"]]
        elif kind == "item.upsert":
            items = scene(op["scene_id"]).setdefault("items", [])
            existing = next((i for i, item in enumerate(items) if item["id"] == op["item"]["id"]), None)
            if existing is not None and op.get("index") is None:
                items[existing] = op["item"]
            else:
                rest = [item for item in items if item["id"] != op["item"]["id"]]
                rest.insert(op["index"] if op.get("index") is not None else len(rest), op["item"])
                items[:] = rest
            assert any(s["id"] == op["item"]["source_id"] for s in doc["sources"]), "item of an unknown source"
        elif kind == "item.remove":
            items = scene(op["scene_id"]).get("items", [])
            if not any(i["id"] == op["item_id"] for i in items):
                raise PhoneError("not_found", op["item_id"])
            items[:] = [i for i in items if i["id"] != op["item_id"]]
        elif kind == "source.remove":
            if not any(s["id"] == op["source_id"] for s in doc["sources"]):
                raise PhoneError("not_found", op["source_id"])
            assert not any(i["source_id"] == op["source_id"] for sc in doc["scenes"] for i in sc.get("items", [])),                 "a source still used by an item"
            doc["sources"] = [s for s in doc["sources"] if s["id"] != op["source_id"]]
        elif kind == "item.set":
            item = next((i for i in scene(op["scene_id"])["items"] if i["id"] == op["item_id"]), None)
            if item is None:
                raise PhoneError("not_found", op["item_id"])
            item.update({k: op[k] for k in ("visible", "transform", "opacity") if k in op})
        elif kind == "audio.set":
            source = next((s for s in doc["sources"] if s["id"] == op["source_id"]), None)
            if source is None:
                raise PhoneError("not_found", op["source_id"])
            source.setdefault("audio", {}).update({k: op[k] for k in ("gain", "muted") if k in op})
        else:
            raise AssertionError(f"unexpected op {kind}")

    def request(self, device_id, type, data=None, timeout=5.0):
        data = data or {}
        if type == "document.get":
            self._check(device_id, mutating=False)
            self.log.append(("document.get", device_id))
            return {"document": copy.deepcopy(self.docs[device_id])}
        if type == "status.get":
            self._check(device_id, mutating=False)
            self.log.append(("status.get", device_id))
            doc = self.docs[device_id]
            return {"snapshot": {"revision": doc["revision"], "program_scene": doc["program"]["scene_id"],
                                 "control_locked": device_id in self.locked,
                                 "sources": [{"id": s["id"], "kind": s["kind"],
                                              "state": self.states[device_id].get(s["id"], "idle")}
                                             for s in doc["sources"]]}}
        self._check(device_id)
        self.log.append((type, device_id, dict(data)))
        if type == "program.set_scene":
            self.docs[device_id]["program"] = {"scene_id": data["scene_id"]}
            self.docs[device_id]["revision"] += 1
        elif type == "source.control":
            self.controls.append((device_id, data["source_id"], data["action"], data.get("position_ms")))
        elif type == "source.preload":
            if self.refuse_preload:
                raise PhoneError("capacity_exceeded", "preloading needs 4 video decoders, this device has 3")
            if not any(s["id"] == data["source_id"] for s in self.docs[device_id]["sources"]):
                raise PhoneError("not_found", data["source_id"])
            if data["source_id"] not in self._program_sources(device_id):
                self.preloads.setdefault(device_id, set()).add(data["source_id"])
        else:
            raise AssertionError(f"unexpected request {type}")
        return {}

    def on_device_connected(self, fn):
        self._connected.append(fn)

    def on_event(self, fn):
        self._events.append(fn)

    # --- test controls -----------------------------------------------------------------------------------------------
    def connect(self, device_id=DEV):
        if device_id not in self.online:
            self.online.append(device_id)
        self.docs.setdefault(device_id, initial_document())
        self.states.setdefault(device_id, {})
        for fn in self._connected:
            fn(device_id)

    def emit(self, device_id, event_type, data):
        for fn in self._events:
            fn(device_id, event_type, data)

    def report(self, source_id, state, device_id=DEV):
        self.states[device_id][source_id] = state
        self.emit(device_id, "source.state", {"source_id": source_id, "state": state})

    # --- reading the phone -------------------------------------------------------------------------------------------
    def scene(self, device_id=DEV):
        return next((s for s in self.docs[device_id]["scenes"] if s["id"] == "sarae.live"), None)

    def visible(self, device_id=DEV) -> list[str]:
        return [i["id"] for i in self.scene(device_id)["items"] if i.get("visible", True)]

    def order(self, device_id=DEV) -> list[str]:
        return [i["id"] for i in self.scene(device_id)["items"]]

    def source(self, source_id, device_id=DEV):
        return next((s for s in self.docs[device_id]["sources"] if s["id"] == source_id), None)

    def patches(self):
        return [entry for entry in self.log if entry[0] == "patch"]

    def mutations(self):
        return [entry for entry in self.log if entry[0] in ("patch", "program.set_scene", "source.control")]


@dataclass
class Target:  # what VirtualObs.now_playing() returns (obs/camera.py Target)
    path: str | None
    state: str
    cursor_ms: int
    gain: float = 1.0
    duration_ms: int | None = None


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture()
def phone(home):
    fake = FakePhone()
    set_phone_link(fake)
    yield fake
    set_phone_link(None)


@pytest.fixture()
def files(tmp_path):
    made = {}
    for name in ("ao-thun", "vay-hoa", "quan-jean"):
        path = tmp_path / f"{name}.mp4"
        path.write_bytes(name.encode())
        made[name] = str(path)
    return made


@pytest.fixture()
def rig(phone, files):
    clock = Clock()
    box = {"target": None, "looping": False}
    feed = PhoneFeed(ConfigStore(), lambda: box["target"], looping=lambda: box["looping"], clock=clock, start=False)
    feed._hub.syncer.inline = True
    feed._hub.syncer.clock = clock

    def play(name, state=PLAYING, cursor=0, gain=1.0, duration=None):
        box["target"] = Target(files[name] if name else None, state, cursor, gain, duration)

    yield feed, phone, clock, play
    feed.close()


def on_air(rig_, name, wait=0.0):
    """The feed puts ``name`` on the phone and the phone reports its first frame."""
    feed, phone, clock, play = rig_
    play(name)
    feed.tick()
    source = feed._devices[DEV].slots[feed._devices[DEV].incoming].source
    clock.now += wait
    phone.report(source, "active")
    feed.tick()
    return source


# --- setup ------------------------------------------------------------------------------------------------------------
def test_connect_adds_studio_scene_and_takes_program_without_touching_the_users_items(rig):
    feed, phone, clock, play = rig
    feed.tick()
    doc = phone.docs[DEV]
    assert doc["program"]["scene_id"] == "sarae.live"
    assert phone.scene()["items"] == []
    assert any(s["id"] == "main" and s["items"][0]["id"] == "bg-item" for s in doc["scenes"]), "the user's scene stays"
    assert all(entry[2][0]["op"] == "scene.upsert" for entry in phone.patches())
    assert feed.status()["state"] == "ready" and feed.status()["devices"][0]["state"] == "ready"
    before = len(phone.mutations())
    feed.tick()
    assert len(phone.mutations()) == before, "nothing is sent again while nothing changes"


def test_first_video_is_synced_then_shown_once_it_plays(rig, files):
    feed, phone, clock, play = rig
    play("ao-thun")
    feed.tick()
    assert (DEV, ["sha-ao-thun"]) in phone.ensured, "the file reaches the phone before the document uses it"
    ensure_at = next(i for i, e in enumerate(phone.log) if e[0] == "ensure")
    upsert_at = next(i for i, e in enumerate(phone.log) if e[0] == "patch" and e[2][0]["op"] == "source.upsert")
    assert ensure_at < upsert_at
    src = phone.source(A)
    assert src["playlist"] == ["asset://sha-ao-thun"] and src["loop"] is False and src["kind"] == "video_file"
    item = phone.scene()["items"][0]
    assert item["transform"] == {"x": 0, "y": 0, "width": 1080, "height": 1920, "rotation": 0, "fit": "cover"}
    assert phone.visible() == [], "nothing on air before its first frame (no stale picture)"
    assert not phone.controls, "a new playlist starts from 0 by itself"
    phone.report(A, "active")
    feed.tick()
    assert phone.visible() == [ITEM_A]
    assert feed.status()["devices"][0]["current_file"] == "ao-thun.mp4"


def test_next_video_plays_under_the_picture_and_swaps_only_once_active(rig):
    feed, phone, clock, play = rig
    on_air(rig, "ao-thun")
    clock.now += 30
    play("vay-hoa")
    feed.tick()
    assert phone.source(B)["playlist"] == ["asset://sha-vay-hoa"]
    assert phone.order()[0] == ITEM_B, "the new slot is drawn first, under the picture on air"
    assert set(phone.visible()) == {ITEM_A, ITEM_B}, "heard from its first word, still covered by the old picture"
    assert phone.source(A)["audio"]["muted"] is True and phone.source(B)["audio"]["muted"] is False
    for _ in range(3):  # no "active" yet: the old picture stays (no black gap)
        clock.now += 0.1
        feed.tick()
        assert ITEM_A in phone.visible()
    phone.report(B, "active")
    feed.tick()
    assert phone.visible() == [ITEM_B]
    assert phone.source(A) is None and ITEM_A not in phone.order(), "the old slot is removed"
    assert phone.decoding() == {B}, "only the video on air decodes"


def test_ended_old_slot_is_not_paused_again(rig):
    feed, phone, clock, play = rig
    on_air(rig, "ao-thun")
    phone.report(A, "ended")
    play("vay-hoa")
    feed.tick()
    phone.report(B, "active")
    feed.tick()
    assert phone.visible() == [ITEM_B] and not phone.controls


def test_swap_without_an_event_reads_status_then_times_out(rig):
    feed, phone, clock, play = rig
    on_air(rig, "ao-thun")
    play("vay-hoa")
    feed.tick()
    phone.states[DEV][B] = "active"  # reached the phone as no event (two quick changes coalesced)
    clock.now += 0.35
    feed.tick()
    assert phone.visible() == [ITEM_B], "status.get found it playing"
    play("quan-jean")
    feed.tick()  # into slot a
    phone.states[DEV][A] = "preparing"
    for _ in range(9):
        clock.now += 0.4
        feed.tick()
        assert ITEM_B in phone.visible()
    clock.now += 0.5
    feed.tick()
    assert phone.visible() == [ITEM_A], "never stuck on the old picture (studio not started on the phone)"


def test_a_video_played_again_after_a_switch_starts_fresh(rig):
    feed, phone, clock, play = rig
    on_air(rig, "ao-thun")
    on_air(rig, "vay-hoa")
    phone.controls.clear()
    play("ao-thun")
    feed.tick()
    assert phone.source(A)["playlist"] == ["asset://sha-ao-thun"], "a new source: it starts from 0 by itself"
    assert not phone.controls
    phone.report(A, "active")
    feed.tick()
    assert phone.visible() == [ITEM_A] and phone.decoding() == {A}


def test_back_to_the_video_on_air_cancels_the_switch(rig):
    feed, phone, clock, play = rig
    on_air(rig, "ao-thun")
    play("vay-hoa", cursor=0)
    feed.tick()
    play("ao-thun", cursor=31_000)
    feed.tick()
    assert phone.visible() == [ITEM_A] and phone.source(A)["audio"]["muted"] is False
    assert phone.source(B) is None and phone.decoding() == {A}, "the dropped slot no longer decodes"


# --- the clock --------------------------------------------------------------------------------------------------------
def test_pause_play_seek_restart_and_gain_follow_the_clock(rig):
    feed, phone, clock, play = rig
    on_air(rig, "ao-thun")
    phone.controls.clear()
    clock.now += 5
    play("ao-thun", PLAYING, 5_000)
    feed.tick()
    assert not phone.controls, "a clock that runs as expected sends nothing"
    play("ao-thun", PAUSED, 5_100)
    feed.tick()
    assert phone.controls[-1] == (DEV, A, "pause", None)
    clock.now += 60
    feed.tick()
    play("ao-thun", PLAYING, 5_100)
    feed.tick()
    assert phone.controls[-1] == (DEV, A, "seek", 5_100), "resumed at the Studio's second"
    clock.now += 1
    play("ao-thun", PLAYING, 42_000)  # the operator sought
    feed.tick()
    assert phone.controls[-1] == (DEV, A, "seek", 42_000)
    clock.now += 2
    play("ao-thun", PLAYING, 44_050)  # normal progress after the seek
    feed.tick()
    assert phone.controls[-1] == (DEV, A, "seek", 42_000)
    play("ao-thun", ENDED, 60_000)
    clock.now += 16
    feed.tick()
    clock.now += 0.9
    play("ao-thun", PLAYING, 0)  # the engine plays it again (loop of one video)
    feed.tick()
    assert phone.controls[-1] == (DEV, A, "restart", None)
    play("ao-thun", PLAYING, 0, gain=10 ** (-12 / 20))  # the voice ducks the video
    feed.tick()
    assert phone.source(A)["audio"]["gain"] == pytest.approx(0.2512, abs=1e-3)
    play("ao-thun", PLAYING, 0, gain=0.0)  # muted
    feed.tick()
    assert phone.source(A)["audio"]["gain"] == 0.0
    play("ao-thun", PLAYING, 0, gain=3.0)  # OBS allows more than 0 dB; the phone takes 0..1
    feed.tick()
    assert phone.source(A)["audio"]["gain"] == 1.0


def test_looping_input_wraps_without_a_seek(rig):
    feed, phone, clock, play = rig
    on_air(rig, "ao-thun")
    feed._looping_fn = lambda: True
    phone.controls.clear()
    play("ao-thun", PLAYING, 59_800)
    feed.tick()
    phone.controls.clear()
    clock.now += 0.4
    play("ao-thun", PLAYING, 200)  # 60 s file wrapped
    feed.tick()
    assert not phone.controls


def test_new_file_starts_at_the_clock_when_it_reached_the_phone_late(rig):
    feed, phone, clock, play = rig
    on_air(rig, "ao-thun")
    play("vay-hoa", PLAYING, 7_500)
    feed.tick()
    assert (DEV, B, "seek", 7_500) in phone.controls


def test_stop_blacks_out_and_a_new_start_shows_again(rig):
    feed, phone, clock, play = rig
    on_air(rig, "ao-thun")
    play("ao-thun", STOPPED, 0)
    feed.tick()
    assert phone.visible() == [] and phone.source(A) is None
    assert phone.decoding() == set(), "stopped: nothing decodes"
    play("ao-thun", NONE, 0)  # between "new file" and "restart" inside the engine: nothing changes
    feed.tick()
    assert phone.visible() == []
    play("ao-thun", PLAYING, 0)
    feed.tick()
    phone.report(feed._devices[DEV].slots[feed._devices[DEV].incoming].source, "active")
    feed.tick()
    assert len(phone.visible()) == 1 and phone.source(A) or phone.source(B)



def test_no_video_in_studio_blacks_out_like_the_camera(rig):
    feed, phone, clock, play = rig
    on_air(rig, "ao-thun")
    play(None, STOPPED, 0)
    feed.tick()
    assert phone.visible() == [] and phone.decoding() == set(), "no file in Studio: nothing on air, nothing decodes"

def test_file_not_on_the_phone_yet_keeps_the_old_picture(rig):
    feed, phone, clock, play = rig
    on_air(rig, "ao-thun")
    phone.refuse_assets.add("sha-vay-hoa")
    play("vay-hoa")
    feed.tick()
    assert phone.visible() == [ITEM_A] and phone.source(B) is None
    device = feed.status()["devices"][0]
    assert device["state"] == "syncing" and device["waiting_for_file"] == "vay-hoa.mp4"
    assert device["sync_error"]["file"] == "vay-hoa.mp4"
    phone.refuse_assets.clear()
    clock.now += 11  # tried again
    feed.tick()
    assert phone.source(B)["playlist"] == ["asset://sha-vay-hoa"]


def test_failed_new_slot_keeps_the_old_picture_and_reports_it(rig):
    feed, phone, clock, play = rig
    on_air(rig, "ao-thun")
    play("vay-hoa")
    feed.tick()
    phone.states[DEV][B] = "failed"
    phone.emit(DEV, "source.state", {"source_id": B, "state": "failed", "error": "asset://sha-vay-hoa: no video track"})
    for _ in range(12):
        clock.now += 0.5
        feed.tick()
        assert ITEM_A in phone.visible()
    assert "no video track" in feed.status()["devices"][0]["last_error"]
    assert (DEV, B, "restart", None) in phone.controls, "tried again"


def test_asset_missing_syncs_the_file_again(rig):
    feed, phone, clock, play = rig
    on_air(rig, "ao-thun")
    count = len(phone.ensured)
    phone.emit(DEV, "asset.missing", {"asset_id": "sha-ao-thun"})
    feed.tick()
    assert len(phone.ensured) == count + 1


# --- reconnect and the phone's own control ------------------------------------------------------------------------------
def test_reconnect_reapplies_what_the_phone_lost(rig):
    feed, phone, clock, play = rig
    on_air(rig, "ao-thun")
    clock.now += 20
    play("ao-thun", PLAYING, 20_000)
    feed.tick()
    phone.docs[DEV] = initial_document()  # the app was restarted with a fresh document
    phone.states[DEV] = {}
    phone.connect(DEV)
    feed.tick()
    assert phone.docs[DEV]["program"]["scene_id"] == "sarae.live"
    assert phone.source(A)["playlist"] == ["asset://sha-ao-thun"]
    assert (DEV, A, "seek", 20_000) in phone.controls, "it joins the clock"
    assert phone.ensured[-1] == (DEV, ["sha-ao-thun"]), "a new link session confirms the file again"
    phone.report(A, "active")
    feed.tick()
    assert phone.visible() == [ITEM_A]


def test_reconnect_with_the_phone_still_playing_changes_nothing(rig):
    feed, phone, clock, play = rig
    on_air(rig, "ao-thun")
    count = len(phone.mutations())
    phone.connect(DEV)  # the link dropped and came back; the phone went on playing
    clock.now += 1
    play("ao-thun", PLAYING, 1_000)
    feed.tick()
    assert phone.mutations()[count:] == [], "no seek, no patch: the program scene is already Studio's"


def test_control_lock_sends_nothing_until_released(rig):
    feed, phone, clock, play = rig
    on_air(rig, "ao-thun")
    phone.docs[DEV]["program"] = {"scene_id": "main"}  # the user cut to their own scene and took control
    phone.locked.add(DEV)
    phone.emit(DEV, "control.lock", {"locked": True, "reason": "Đang điều khiển tại máy"})
    count = len(phone.log)
    play("vay-hoa")
    for _ in range(5):
        clock.now += 1
        feed.tick()
    assert phone.log[count:] == [], "not even a read while locked"
    assert feed.status()["devices"][0]["state"] == "locked"
    phone.locked.discard(DEV)
    phone.emit(DEV, "control.lock", {"locked": False})
    feed.tick()
    assert phone.docs[DEV]["program"]["scene_id"] == "sarae.live", "brought back on release"
    assert phone.source(B)["playlist"] == ["asset://sha-vay-hoa"]


def test_locked_refusal_is_noticed_without_the_event(rig):
    feed, phone, clock, play = rig
    on_air(rig, "ao-thun")
    phone.locked.add(DEV)
    play("vay-hoa")
    feed.tick()
    assert feed.status()["devices"][0]["locked"]
    count = len(phone.log)
    clock.now += 1
    feed.tick()
    assert phone.log[count:] == []


def test_offline_phone_never_raises_and_is_followed_again_when_back(rig):
    feed, phone, clock, play = rig
    on_air(rig, "ao-thun")
    phone.online.clear()
    play("vay-hoa")
    feed.tick()
    assert feed.status()["devices"][0]["online"] is False
    phone.connect(DEV)
    feed.tick()
    assert phone.source(B)["playlist"] == ["asset://sha-vay-hoa"]


def test_errors_are_reported_and_retried(rig, monkeypatch):
    feed, phone, clock, play = rig
    feed.tick()
    real = phone.patch
    calls = []

    def broken(device_id, ops, secrets=None, timeout=5.0):
        calls.append(ops)
        raise PhoneError("capacity_exceeded", "scene needs 4 video decoders, this device has 3")

    phone.patch = broken
    play("ao-thun")
    feed.tick()
    assert "capacity_exceeded" in feed.status()["devices"][0]["last_error"]
    feed.tick()
    assert len(calls) == 1, "backs off"
    phone.patch = real
    clock.now += 2
    feed.tick()
    assert phone.source(A) is not None and feed.status()["devices"][0]["last_error"] is None


def test_two_phones_each_follow(rig, files):
    feed, phone, clock, play = rig
    phone.connect("dev-2")
    play("ao-thun")
    feed.tick()
    assert phone.source(A, "dev-2")["playlist"] == ["asset://sha-ao-thun"]
    phone.report(A, "active", "dev-2")
    feed.tick()
    assert phone.visible("dev-2") == [ITEM_A] and phone.visible(DEV) == []


# --- pre-sync -----------------------------------------------------------------------------------------------------------
def test_presync_sends_the_session_files_in_order_and_to_a_phone_that_connects_later(rig, files):
    feed, phone, clock, play = rig
    presync(ConfigStore(), [Path(files["vay-hoa"]), Path(files["ao-thun"]), Path(files["quan-jean"])])
    assert [ids for d, ids in phone.ensured if d == DEV] == [["sha-vay-hoa"], ["sha-ao-thun"], ["sha-quan-jean"]]
    phone.connect("dev-2")
    assert [ids for d, ids in phone.ensured if d == "dev-2"] == [["sha-vay-hoa"], ["sha-ao-thun"], ["sha-quan-jean"]]
    play("ao-thun")
    count = len(phone.ensured)
    feed.tick()
    assert len([e for e in phone.ensured[count:] if e[0] == DEV]) == 0, "already on the phone: no second sync"


def test_a_session_file_the_phone_refused_is_tried_again_in_the_background(rig, files):
    feed, phone, clock, play = rig
    phone.refuse_assets.add("sha-vay-hoa")  # the phone's storage was full
    presync(ConfigStore(), [Path(files["ao-thun"]), Path(files["vay-hoa"])])
    play("ao-thun")
    feed.tick()
    refused = len([e for e in phone.ensured if e == (DEV, ["sha-vay-hoa"])])
    assert refused == 1
    phone.refuse_assets.clear()  # room made on the phone
    clock.now += 10
    feed.tick()
    assert len([e for e in phone.ensured if e == (DEV, ["sha-vay-hoa"])]) == refused, "not hammered every few seconds"
    clock.now += 25
    feed.tick()
    assert feed._hub.syncer.synced(DEV, files["vay-hoa"]) == "sha-vay-hoa", "the next video arrives before the switch"
    assert feed.status()["devices"][0]["sync_error"] is None

def test_presync_runs_in_the_background(phone, files):
    import threading
    import time

    from sarae_agent.phone.feed import hub

    gate = threading.Event()
    real = phone.ensure_assets

    def slow(device_id, ids, timeout=120.0):
        gate.wait(5)
        return real(device_id, ids, timeout)

    phone.ensure_assets = slow
    presync(ConfigStore(), [Path(files["ao-thun"])])  # returns at once
    assert phone.ensured == []
    gate.set()
    syncer = hub(ConfigStore()).syncer
    for _ in range(200):
        if syncer.synced(DEV, files["ao-thun"]):
            break
        time.sleep(0.01)
    assert syncer.synced(DEV, files["ao-thun"]) == "sha-ao-thun"


# --- inside VirtualObs and the playback engine ---------------------------------------------------------------------------
def test_virtual_obs_uses_the_phone_feed_in_phone_mode_and_pokes_it(home, monkeypatch):
    import sarae_agent.obs.virtual as virtual_module
    from sarae_agent.obs.controller import ObsController

    made, closed, pokes = [], [], []

    class Feed:
        def __init__(self, config, target, looping=None):
            self.target, self.looping = target, looping
            made.append(self)

        def poke(self):
            pokes.append(True)

        def status(self):
            return {"kind": "phone", "state": "ready"}

        def close(self):
            closed.append(self)

    class Camera:
        def __init__(self, config, target):
            made.append(self)

        def status(self):
            return {"state": "ready"}

        def close(self):
            closed.append(self)

    monkeypatch.setattr(feed_module, "PhoneFeed", Feed)
    monkeypatch.setattr(virtual_module, "CameraFeed", Camera)
    config = ConfigStore()
    config.update({"audio": {"voice_output": "phone"}})
    obs = ObsController(config, lambda *_: None, client_factory=lambda cfg, pw: pytest.fail("no OBS here"))
    status = obs.connect()
    assert status["virtual"] and isinstance(made[-1], Feed) and status["camera"]["kind"] == "phone"
    obs.request("TriggerMediaInputAction", {"inputName": config.get().obs.media_input,
                                            "mediaAction": "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_PAUSE"})
    assert pokes, "a change of the clock reaches the phone at once"
    assert made[-1].looping() is False
    config.update({"audio": {"voice_output": "device"}})
    obs.reconnect_later()
    obs.connect()
    assert isinstance(made[-1], Camera) and isinstance(closed[-1], Feed), "same clock, the other feed"


def test_video_session_on_the_phone_end_to_end(phone, home, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from sarae_agent.obs.controller import ObsController, ObsSettingsStore
    from sarae_agent.obs.virtual import VirtualObs
    from sarae_agent.playback import engine as playback_engine
    from sarae_agent.playback.engine import PlaybackEngine

    monkeypatch.setattr(playback_engine, "probe_media", lambda path: SimpleNamespace(rotation=0))
    monkeypatch.setattr(playback_engine.time, "sleep", lambda s: None)
    config = ConfigStore()
    config.update({"audio": {"voice_output": "phone"}})
    clock = Clock()
    feeds = []

    def make_feed(cfg, target):
        feeds.append(PhoneFeed(cfg, target, clock=clock, start=False))
        feeds[-1]._hub.syncer.inline = True
        return feeds[-1]

    obs = ObsController(config, lambda *_: None, client_factory=lambda cfg, pw: pytest.fail("no OBS here"))
    obs._virtual = VirtualObs(config, clock=clock, duration=lambda path: 30_000, feed=make_feed)
    videos = {m: tmp_path / f"{m}.mp4" for m in ("m1", "m2")}
    for path in videos.values():
        path.write_bytes(path.name.encode())
    engine = PlaybackEngine(resolve=videos.get, client_factory=obs.requests_for, store=ObsSettingsStore(config, obs))
    engine.plays_elsewhere = lambda: True  # the phone reads the original file
    engine.video_play(1, "m1", loop=True, media_ids=["m1", "m2"])
    feed = feeds[0]
    feed.tick()
    assert phone.source(A)["playlist"] == ["asset://sha-m1"]
    phone.report(A, "active")
    feed.tick()
    assert phone.visible() == [ITEM_A]
    clock.now += 30.4  # m1 ran out; the watchdog plays m2
    engine.tick()
    feed.tick()
    assert phone.source(B)["playlist"] == ["asset://sha-m2"] and set(phone.visible()) == {ITEM_A, ITEM_B}
    phone.report(B, "active")
    feed.tick()
    assert phone.visible() == [ITEM_B]
    engine.pause()
    feed.tick()
    assert phone.controls[-1] == (DEV, B, "pause", None)
    engine.stop()
    feed.tick()
    assert phone.visible() == []
    feed.close()


# --- only the video on air decodes; the next one is prepared shortly before the switch --------------------------------
def prepared_rig(rig, files):
    feed, phone, clock, play = rig
    on_air(rig, "ao-thun")
    feed._hub.upcoming = lambda: files["vay-hoa"]
    return feed, phone, clock, play


def test_next_video_is_prepared_only_shortly_before_the_end(rig, files):
    feed, phone, clock, play = prepared_rig(rig, files)
    play("ao-thun", PLAYING, 30_000, duration=60_000)
    clock.now += 30
    feed.tick()
    assert phone.source(B) is None and phone.decoding() == {A}, "nothing else decodes mid-video"
    clock.now += 27
    play("ao-thun", PLAYING, 57_500, duration=60_000)
    feed.tick()
    assert phone.source(B)["playlist"] == ["asset://sha-vay-hoa"]
    assert ITEM_B not in phone.order(), "prepared off air: unseen and silent"
    assert phone.decoding() == {A, B}
    assert ("source.preload", DEV, {"source_id": B}) in phone.log
    phone.report(B, "active")
    feed.tick()
    assert phone.controls[-1] == (DEV, B, "pause", None), "held at its first frame"
    assert feed.status()["devices"][0]["prepared_file"] == "vay-hoa.mp4"
    phone.controls.clear()
    before = len(phone.patches())
    clock.now += 2.3
    play("vay-hoa", PLAYING, 0, duration=40_000)
    feed.tick()
    assert len(phone.patches()) == before + 1, "on air and the old slot removed in one patch"
    assert phone.visible() == [ITEM_B] and phone.order()[-1] == ITEM_B
    assert phone.source(A) is None and phone.decoding() == {B}
    assert phone.controls == [(DEV, B, "play", None)]
    assert feed._devices[DEV].incoming is None, "no wait for a first frame: it is already there"


def test_a_changed_next_video_replaces_the_prepared_one(rig, files):
    feed, phone, clock, play = prepared_rig(rig, files)
    play("ao-thun", PLAYING, 58_000, duration=60_000)
    clock.now += 58
    feed.tick()
    phone.report(B, "active")
    feed.tick()
    feed._hub.upcoming = lambda: files["quan-jean"]  # the operator switched product
    clock.now += 0.6
    play("ao-thun", PLAYING, 58_600, duration=60_000)
    feed.tick()
    assert phone.source(B)["playlist"] == ["asset://sha-quan-jean"]
    removed = [e for e in phone.patches() if any(op["op"] == "source.remove" and op["source_id"] == B for op in e[2])]
    assert removed, "the old preparation is removed first, so no pause flag is carried over"
    assert phone.decoding() == {A, B}


def test_a_switch_before_the_prepared_frame_waits_for_it_without_restarting(rig, files):
    feed, phone, clock, play = prepared_rig(rig, files)
    play("ao-thun", PLAYING, 59_000, duration=60_000)
    clock.now += 59
    feed.tick()
    phone.controls.clear()
    play("vay-hoa", PLAYING, 0, duration=40_000)
    clock.now += 0.1
    feed.tick()
    assert phone.order()[0] == ITEM_B and ITEM_A in phone.visible(), "under the picture on air until it shows"
    assert not any(c[2] == "restart" for c in phone.controls)
    phone.report(B, "active")
    feed.tick()
    assert phone.visible() == [ITEM_B] and phone.decoding() == {B}


def test_a_refused_preparation_falls_back_to_a_cold_switch(rig, files):
    feed, phone, clock, play = prepared_rig(rig, files)
    phone.refuse_preload = True
    play("ao-thun", PLAYING, 58_000, duration=60_000)
    clock.now += 58
    feed.tick()
    assert phone.source(B) is None and phone.decoding() == {A}
    clock.now += 0.6
    play("ao-thun", PLAYING, 58_600, duration=60_000)
    feed.tick()
    assert sum(1 for e in phone.log if e[0] == "source.preload") == 1, "not asked again for that file"
    phone.refuse_preload = False
    play("vay-hoa", PLAYING, 0, duration=40_000)
    feed.tick()
    phone.report(B, "active")
    feed.tick()
    assert phone.visible() == [ITEM_B] and phone.decoding() == {B}


def test_reconnect_removes_a_slot_that_is_not_on_air(rig, files):
    feed, phone, clock, play = prepared_rig(rig, files)
    play("ao-thun", PLAYING, 58_000, duration=60_000)
    clock.now += 58
    feed.tick()
    assert phone.decoding() == {A, B}
    feed._hub.upcoming = lambda: None  # e.g. the session's last video: nothing comes next
    phone.connect()
    clock.now += 0.6
    feed.tick()
    assert phone.source(B) is None, "a leftover slot would hold a decoder"
    assert phone.decoding() == {A} and phone.visible() == [ITEM_A]
