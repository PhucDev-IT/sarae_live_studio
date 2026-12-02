"""Every viewer comment of a LIVE session is kept with what Studio did with it, and exported as CSV for Excel."""
from __future__ import annotations

import csv
import io
from types import SimpleNamespace

import pytest

from sarae_agent.studio.chat_log import chat_filename
from sarae_agent.studio.service import StudioError, StudioService
from test_studio_presenter_body import media_row
from test_studio_replies import FakeAI, comment, desk_for


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local-app-data"))
    monkeypatch.delenv("SARAE_STUDIO_DATA_DIR", raising=False)


@pytest.fixture
def studio(tmp_path):
    instance = StudioService(data_dir=tmp_path / "studio")
    yield instance
    instance.close()


def session_desk(studio, ai=None):
    session = studio.save_live_session(None, {"title": "Phiên tối 2/12", "video_ids": [media_row(studio)]})
    live = SimpleNamespace(current_product_id=lambda: None, current_media_id=lambda: None,
                           _live_session=lambda: session)
    return session, desk_for(studio, ai=ai, live=live)


def exported(studio, session):
    result = studio.dispatch("studio.live.chat_export", {"id": session["id"]})
    assert result["csv"].startswith("﻿")
    return result, list(csv.reader(io.StringIO(result["csv"].lstrip("﻿"))))


def test_every_comment_is_kept_once_with_its_outcome(studio):
    review = FakeAI(answer={"intent": "OTHER", "reply": "", "needs_review": True, "reason": "chưa có thông tin người mẫu",
                            "usage": None})
    session, desk = session_desk(studio, review)
    desk.ingest(comment("đẹp quá", msg_id="a", username="hoa", nickname="Hoa"), simulated=False)
    desk.ingest(comment("chị nặng bao nhiêu", msg_id="b"), simulated=False)
    desk.answer(desk._entry(desk._queue.popleft()))
    result, rows = exported(studio, session)
    assert result["count"] == 2 and result["filename"] == "lich-su-chat-phien-toi-2-12.csv"
    header, small_talk, question = rows
    assert header[:5] == ["Thời gian", "Tên khách", "Username", "Bình luận", "Kết quả"]
    assert small_talk[1:5] == ["Hoa", "hoa", "đẹp quá", "Bỏ qua (không cần trả lời)"]
    # queued, then held for review: one row, updated
    assert question[3:5] == ["chị nặng bao nhiêu", "Chờ duyệt"] and question[7] == "chưa có thông tin người mẫu"


def test_sent_answer_updates_its_row(studio):
    session, desk = session_desk(studio)
    entry_id = desk.ingest(comment("giá sao shop"), simulated=False)["id"]
    desk.answer(desk._entry(desk._queue.popleft()))
    desk.speak({"id": entry_id})
    _, rows = exported(studio, session)
    assert len(rows) == 2
    assert rows[1][4:7] == ["Đã trả lời", "ASK_PRICE", "Dạ áo giá 389.000đ ạ"] and rows[1][8] == "Đã xếp hàng đọc"


def test_comments_without_a_live_session_are_not_kept_and_formulas_stay_text(studio):
    desk = desk_for(studio)  # chat read without a LIVE session
    desk.ingest(comment("giá?"), simulated=False)
    session, desk = session_desk(studio)
    desk.ingest(comment("=HYPERLINK(\"x\")", msg_id="z"), simulated=False)
    result, rows = exported(studio, session)
    assert result["count"] == 1 and rows[1][3] == "'=HYPERLINK(\"x\")"
    with pytest.raises(StudioError):
        studio.dispatch("studio.live.chat_export", {"id": "not-a-session"})


def test_filename_is_plain_ascii():
    assert chat_filename({"title": "Đồ bộ HELO – tối thứ 7!"}) == "lich-su-chat-do-bo-helo-toi-thu-7.csv"
    assert chat_filename({"title": "🌸🌸"}) == "lich-su-chat-phien-live.csv"
