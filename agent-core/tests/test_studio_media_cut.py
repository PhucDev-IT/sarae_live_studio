"""Cutting parts out of a library video: the plan, marker/overlay moves, and real FFmpeg cuts."""
from __future__ import annotations

import shutil
import subprocess
import time

import pytest

from sarae_agent.studio import media_cut
from sarae_agent.studio.media_cut import Segment, kept_parts, removed_ranges, segments, shift_markers, shift_overlays, shift_time
from sarae_agent.studio.service import StudioError, StudioService


def test_ranges_are_clipped_sorted_and_merged():
    assert removed_ranges([{"start_ms": 5000, "end_ms": 7000}, {"start_ms": 1000, "end_ms": 2000},
                           {"start_ms": 1500, "end_ms": 3000}, {"start_ms": 9000, "end_ms": 99000}], 10000) \
        == [(1000, 3000), (5000, 7000), (9000, 10000)]
    for bad in ([], [{"start_ms": 3, "end_ms": 3}], [{"start_ms": -1, "end_ms": 3}], [{"start_ms": 1, "end_ms": True}],
                [{"start_ms": 1, "end_ms": 2, "x": 1}], [{"start_ms": 20000, "end_ms": 30000}]):
        with pytest.raises(StudioError):
            removed_ranges(bad, 10000)


def test_kept_parts_drop_slivers():
    assert kept_parts([(1000, 3000), (3050, 4000)], 10000) == [(0, 1000), (4000, 10000)]
    assert kept_parts([(0, 2000)], 10000) == [(2000, 10000)]
    assert media_cut.snap_to_keyframes([(0, 1000), (4100, 10000)], [0, 2000, 4000, 6000]) == [(0, 1000), (6000, 10000)]
    # No keyframe left in a part: it is dropped rather than keeping removed footage.
    assert media_cut.snap_to_keyframes([(0, 1000), (4100, 5000)], [0, 4000, 6000]) == [(0, 1000)]


def test_positions_move_with_the_cut():
    plan = segments([(0, 2000), (4000, 10000)])
    assert plan == [Segment(0, 2000, 0), Segment(4000, 10000, 2000)]
    assert [shift_time(t, plan) for t in (0, 1999, 2000, 3000, 4000, 5000, 10000)] == [0, 1999, 2000, 2000, 2000, 3000, 8000]
    assert shift_time(500, segments([(1000, 3000)])) == 0


def test_markers_keep_the_state_of_the_removed_part():
    plan = segments([(0, 2000), (4000, 10000)])
    markers = [{"at_ms": 1000, "action": "PIN_PRODUCT", "product_id": "a", "seq": 0},
               {"at_ms": 2500, "action": "PIN_PRODUCT", "product_id": "b", "seq": 1},
               {"at_ms": 3500, "action": "UNPIN_PRODUCT", "product_id": None, "seq": 2},
               {"at_ms": 6000, "action": "PIN_PRODUCT", "product_id": "c", "seq": 3}]
    assert shift_markers(markers, plan) == [
        {"at_ms": 1000, "action": "PIN_PRODUCT", "product_id": "a"},
        {"at_ms": 2000, "action": "UNPIN_PRODUCT", "product_id": None},
        {"at_ms": 4000, "action": "PIN_PRODUCT", "product_id": "c"}]
    # A marker in a removed tail is dropped.
    assert shift_markers([{"at_ms": 9500, "action": "UNPIN_PRODUCT"}], segments([(0, 9000)])) == []


def overlay(start, duration, animation=300):
    return {"id": 7, "media_id": "m", "start_ms": start, "duration_ms": duration,
            "animation_in": {"name": "fade", "duration_ms": animation},
            "animation_out": {"name": "fade", "duration_ms": animation}}


def test_overlays_shift_shrink_or_drop():
    plan = segments([(0, 2000), (4000, 10000)])
    kept, dropped = shift_overlays([overlay(5000, 2000), overlay(1000, 4000), overlay(2200, 1500)], plan)
    assert dropped == 1
    assert [(o["start_ms"], o["duration_ms"]) for o in kept] == [(3000, 2000), (1000, 2000)]
    assert "id" not in kept[0] and "media_id" not in kept[0]
    kept, _ = shift_overlays([overlay(1500, 2800, animation=500)], plan)
    assert kept[0]["duration_ms"] == 800
    assert kept[0]["animation_in"]["duration_ms"] + kept[0]["animation_out"]["duration_ms"] <= 800


# --- real FFmpeg ---------------------------------------------------------------------------------

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
                                  reason="FFmpeg/FFprobe are required for real cuts")


@pytest.fixture
def studio(tmp_path):
    instance = StudioService(tmp_path / "studio")
    try:
        yield instance
    finally:
        instance.close()


def make_video(path, seconds=10):
    subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", f"testsrc=size=320x240:rate=25:duration={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-c:v", "libx264", "-g", "25",
                    "-keyint_min", "25", "-sc_threshold", "0", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
                    str(path)], check=True)


def wait(studio):
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        job = studio.dispatch("studio.media.cut_status", {})["job"]
        if job["state"] != "running":
            return job
        time.sleep(0.1)
    raise AssertionError("cut did not finish")


def imported(studio, tmp_path):
    source = tmp_path / "nguồn.mp4"
    make_video(source)
    item = studio.dispatch("studio.media.import", {"source_path": str(source)})["media"]
    studio.dispatch("studio.media.markers.set", {"media_id": item["id"], "markers": [
        {"at_ms": 1000, "action": "UNPIN_PRODUCT"}, {"at_ms": 5000, "action": "UNPIN_PRODUCT"},
        {"at_ms": 8000, "action": "UNPIN_PRODUCT"}]})
    return item


@needs_ffmpeg
@pytest.mark.parametrize("mode", ["precise", "fast"])
def test_real_cut_replaces_the_video_and_moves_markers(studio, tmp_path, mode):
    item = imported(studio, tmp_path)
    changed = []
    studio.on_media_changed = changed.append
    started = studio.dispatch("studio.media.cut", {"id": item["id"], "mode": mode,
                                                   "remove": [{"start_ms": 2000, "end_ms": 4000}]})["job"]
    assert started["state"] == "running" and started["removed_ms"] == 2000
    job = wait(studio)
    assert job["state"] == "done", job
    assert changed == [item["id"]]
    media = studio.dispatch("studio.media.list", {})["media"][0]
    assert media["status"] == "ready" and media["sha256"] != item["sha256"] and not media["cutting"]
    # A stream copy keeps whole packets: the result may run ~0.2 s longer than asked.
    assert media["duration_seconds"] == pytest.approx(8.0, abs=0.3)
    markers = studio.dispatch("studio.media.markers.list", {"media_id": item["id"]})["markers"]
    assert [m["at_ms"] for m in markers] == [1000, 3000, 6000]
    library = list((studio.data_dir / "media").iterdir())
    assert [p.name for p in library] == [item["id"] + ".mp4"]
    assert not list((studio.data_dir / "imports").glob("upload-cut-*"))


@needs_ffmpeg
def test_fast_cut_starts_kept_parts_on_a_keyframe(studio, tmp_path):
    item = imported(studio, tmp_path)
    studio.dispatch("studio.media.cut", {"id": item["id"], "mode": "fast",
                                         "remove": [{"start_ms": 2000, "end_ms": 4300}]})
    assert wait(studio)["state"] == "done"
    media = studio.dispatch("studio.media.list", {})["media"][0]
    # The kept part asked from 4.3 s starts on the 5 s keyframe: 2 s + 5 s remain.
    assert media["duration_seconds"] == pytest.approx(7.0, abs=0.3)


@needs_ffmpeg
def test_guard_and_busy_refusals_leave_the_video_alone(studio, tmp_path):
    item = imported(studio, tmp_path)

    def guard(media_id, mode):
        raise StudioError("MEDIA_BUSY", "playing")

    studio.cut_guard = guard
    with pytest.raises(StudioError) as refused:
        studio.dispatch("studio.media.cut", {"id": item["id"], "remove": [{"start_ms": 0, "end_ms": 1000}]})
    assert refused.value.code == "MEDIA_BUSY"
    with pytest.raises(StudioError):
        studio.dispatch("studio.media.cut", {"id": item["id"], "remove": [{"start_ms": 0, "end_ms": 9500}]})
    assert studio.dispatch("studio.media.cut_status", {})["job"] is None
    assert studio.dispatch("studio.media.list", {})["media"][0]["sha256"] == item["sha256"]


@needs_ffmpeg
def test_publish_refused_while_live_keeps_the_original(studio, tmp_path):
    item = imported(studio, tmp_path)
    calls = []

    def guard(media_id, mode):
        calls.append(mode)
        if mode == "publish":
            raise StudioError("MEDIA_BUSY", "now on air")

    studio.cut_guard = guard
    studio.dispatch("studio.media.cut", {"id": item["id"], "mode": "fast", "remove": [{"start_ms": 2000, "end_ms": 4000}]})
    job = wait(studio)
    assert job["state"] == "failed" and job["code"] == "MEDIA_BUSY" and calls == ["fast", "publish"]
    media = studio.dispatch("studio.media.list", {})["media"][0]
    assert media["sha256"] == item["sha256"] and media["status"] == "ready"
    assert [p.name for p in (studio.data_dir / "media").iterdir()] == [item["id"] + ".mp4"]
    assert len(studio.dispatch("studio.media.markers.list", {"media_id": item["id"]})["markers"]) == 3


@needs_ffmpeg
def test_cancel_keeps_the_video(studio, tmp_path):
    item = imported(studio, tmp_path)
    studio.dispatch("studio.media.cut", {"id": item["id"], "mode": "precise", "remove": [{"start_ms": 2000, "end_ms": 4000}]})
    studio.dispatch("studio.media.cut_cancel", {})
    job = wait(studio)
    assert job["state"] == "cancelled"
    assert studio.dispatch("studio.media.list", {})["media"][0]["sha256"] == item["sha256"]
    assert [p.name for p in (studio.data_dir / "media").iterdir()] == [item["id"] + ".mp4"]


@needs_ffmpeg
def test_precise_cut_falls_back_to_the_cpu(studio, tmp_path, monkeypatch):
    item = imported(studio, tmp_path)
    # A graphics-card encoder that is listed but fails on this video.
    monkeypatch.setitem(media_cut.ENCODERS, "broken", (["-c:v", "no_such_encoder"], "yuv420p"))
    monkeypatch.setattr(media_cut, "_encoder", "broken")
    studio.dispatch("studio.media.cut", {"id": item["id"], "mode": "precise", "remove": [{"start_ms": 2000, "end_ms": 4000}]})
    job = wait(studio)
    assert job["state"] == "done" and job["encoder"] == "libx264"
    assert media_cut.video_encoder() == "libx264"


@needs_ffmpeg
def test_fast_cut_quotes_the_concat_list(studio, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    source = tmp_path / "it's.mp4"
    make_video(source)
    target = tmp_path / "out.mp4"
    media_cut.cut_fast(source, target, {"mov", "mp4"}, [(0, 2000), (4000, 10000)], work, media_cut.Runner(), lambda _: None)
    assert "it'\\''s.mp4" in (work / "parts.txt").read_text(encoding="utf-8")
    assert target.stat().st_size > 0
