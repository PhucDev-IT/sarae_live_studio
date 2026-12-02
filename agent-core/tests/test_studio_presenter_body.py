"""Presenter body for the AI ("chị cao bao nhiêu, mặc size gì"), reviewed answers never expire, held answers are logged."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from sarae_agent.studio.ai import model_prompt_context, reply_prompt
from sarae_agent.studio.service import StudioError, StudioService
from studio_helpers import ACCOUNT
from test_studio_replies import Clock, FakeAI, FakeTikTok, comment, desk_for


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local-app-data"))
    monkeypatch.delenv("SARAE_STUDIO_DATA_DIR", raising=False)


@pytest.fixture
def studio(tmp_path):
    instance = StudioService(data_dir=tmp_path / "studio")
    yield instance
    instance.close()


def media_row(studio, media_id="11111111-1111-4111-8111-111111111111"):
    with studio._storage.transaction() as connection:
        connection.execute("""INSERT INTO media(id, original_name, relative_path, size_bytes, sha256, mime_type, created_at)
                              VALUES (?, 'a.mp4', 'media/a.mp4', 1, ?, 'video/mp4', '2026-01-01')""", (media_id, "a" * 64))
    return media_id


def test_presenter_body_is_saved_and_validated(studio):
    presenter = studio.dispatch("studio.presenters.create", {"name": "Chị Lan", "height_cm": 160, "weight_kg": 48,
                                                             "measurements": " 84-62-88 "})["presenter"]
    assert (presenter["height_cm"], presenter["weight_kg"], presenter["measurements"]) == (160, 48.0, "84-62-88")
    updated = studio.dispatch("studio.presenters.update", {"id": presenter["id"], "weight_kg": None})["presenter"]
    assert updated["weight_kg"] is None and updated["height_cm"] == 160
    for bad in ({"height_cm": 60}, {"weight_kg": "48"}, {"weight_kg": True}):
        with pytest.raises(StudioError):
            studio.dispatch("studio.presenters.update", {"id": presenter["id"], **bad})


def test_models_on_air_carry_body_and_size_worn_in_the_video(studio):
    lan = studio.dispatch("studio.presenters.create", {"name": "Chị Lan", "height_cm": 160, "weight_kg": 48})["presenter"]
    media_id = media_row(studio)
    media = studio.dispatch("studio.media.update", {"id": media_id, "presenter_ids": [lan["id"]], "worn_size": " M "})["media"]
    assert media["worn_size"] == "M"
    models = studio.models_on_air(media_id)
    assert models == [{"name": "Chị Lan", "height_cm": 160, "weight_kg": 48.0, "measurements": "", "worn_size": "M"}]
    assert studio.models_on_air(None) == []
    assert model_prompt_context(models[0]) == {"ten": "Chị Lan", "chieu_cao": "1m60", "can_nang": "48kg",
                                               "size_dang_mac": "M"}
    system, user = reply_prompt("chị cao bao nhiêu", "", None, models=models)
    assert json.loads(user.removeprefix("DATA:\n"))["NGUOI_MAU"][0]["can_nang"] == "48kg"
    assert "NGUOI_MAU" in system and "NGUOI_MAU" not in reply_prompt("giá sao", "", None)[1]


def test_reply_desk_gives_the_ai_the_presenters_of_the_video_on_air(studio):
    lan = studio.dispatch("studio.presenters.create", {"name": "Chị Lan", "height_cm": 158})["presenter"]
    media_id = media_row(studio)
    studio.dispatch("studio.media.update", {"id": media_id, "presenter_ids": [lan["id"]]})
    ai = FakeAI()
    live = SimpleNamespace(current_product_id=lambda: None, current_media_id=lambda: media_id, _live_session=lambda: None)
    desk = desk_for(studio, ai=ai, live=live)
    desk.ingest(comment("chị cao bao nhiêu vậy"), simulated=False)
    desk.answer(desk._entry(desk._queue.popleft()))
    assert ai.context[0]["models"][0]["height_cm"] == 158


def test_a_reviewed_answer_sent_late_is_not_expired(studio):
    studio.import_tiktok_snapshot(ACCOUNT, [])
    clock, tiktok = Clock(), FakeTikTok()
    review = FakeAI(answer={"intent": "OTHER", "reply": "Dạ shop gửi sớm ạ", "needs_review": True, "reason": "",
                            "usage": None})
    desk = desk_for(studio, ai=review, tiktok=tiktok, clock=clock, max_age_seconds=60)
    entry_id = desk.ingest(comment("bao giờ giao vậy shop"), simulated=False)["id"]
    desk.answer(desk._entry(desk._queue.popleft()))
    clock.now += 600  # the operator took 10 minutes to edit and send
    entry = desk.speak({"id": entry_id})["entry"]
    assert entry["voice"]["status"] == "QUEUED"
    desk.send_comment({"id": entry_id})
    assert tiktok.calls[0]["ttl_seconds"] == 60


def test_answers_held_for_review_are_kept_in_the_session_log(studio):
    logged = []
    studio.record_live_event = lambda session_id, kind, product_id=None, detail=None: logged.append(detail)
    review = FakeAI(answer={"intent": "OTHER", "reply": "", "needs_review": True, "reason": "chưa có thông tin người mẫu",
                            "usage": None})
    live = SimpleNamespace(current_product_id=lambda: None, current_media_id=lambda: None,
                           _live_session=lambda: {"id": "s1"})
    desk = desk_for(studio, ai=review, live=live)
    desk.ingest(comment("chị nặng bao nhiêu"), simulated=False)
    desk.answer(desk._entry(desk._queue.popleft()))
    assert logged and logged[0]["stage"] == "review" and logged[0]["reason"] == "chưa có thông tin người mẫu"


def test_pre_order_mark_reaches_the_ai(studio):
    from sarae_agent.studio.ai import product_brief, product_prompt_context
    from studio_helpers import create_product
    product = create_product(studio)
    assert product["facts"].get("pre_order") is None  # in stock: facts unchanged
    saved = studio.dispatch("studio.products.update", {"id": product["id"], "facts": {"pre_order": True}})["product"]
    assert saved["facts"]["pre_order"] is True
    context = product_prompt_context(studio.product_context(product["id"]))
    assert context["hang_pre_order"] is True and "pre_order" not in context["thong_tin"]
    assert product_brief(studio.product_context(product["id"]), on_air_today=False)["hang_pre_order"] is True
    with pytest.raises(StudioError):
        studio.dispatch("studio.products.update", {"id": product["id"], "facts": {"pre_order": "yes"}})
