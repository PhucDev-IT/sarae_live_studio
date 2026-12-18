"""Reply desk: comment filters, AI with the product on air, voice/comment branches and the confirm window."""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from sarae_agent.errors import AgentError
from sarae_agent.studio.replies import ChatReader, ReplyDesk, is_question, is_small_talk
from sarae_agent.studio.service import StudioError, StudioService
from sarae_agent.studio.speech import PriceReader
from studio_helpers import ACCOUNT, create_product


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local-app-data"))
    monkeypatch.delenv("SARAE_STUDIO_DATA_DIR", raising=False)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class FakeAI:
    def __init__(self, enabled=True, answer=None):
        self.enabled = enabled
        self.answer = answer or {"intent": "ASK_PRICE", "reply": "Dạ áo giá 389.000đ ạ", "needs_review": False,
                                 "reason": "giá", "usage": {"latency_ms": 5}}
        self.calls = []
        self.context = []

    def config(self):
        return {"config": {"enabled": self.enabled}}

    def reply(self, params, *, history=None, others=None, models=None, smart_size=False):
        self.calls.append(params)
        self.context.append({"history": history, "others": others, "models": models, "smart_size": smart_size})
        if isinstance(self.answer, Exception):
            raise self.answer
        return {**self.answer, "product_id": params.get("product_id"), "action_executed": False}


class FakeVoice:
    def __init__(self, error=None):
        self.calls, self.error = [], error

    def speak(self, text, voice, **kwargs):
        if self.error:
            raise self.error
        self.calls.append({"text": text, "voice": voice, **kwargs})
        return {"status": "queued", "position": 1}

    def status(self):
        return {"queued": len(self.calls)}

    def clear(self):
        self.calls.clear()

    def close(self):
        pass


class FakeTikTok:
    def __init__(self, status="CONFIRMED"):
        self.calls, self.status = [], status

    def chat_send(self, payload):
        self.calls.append(payload)
        return {"status": self.status, "mode": "DIRECT_REPLY", "error": None}


def make_live(product_id=None):
    """The LIVE layer as the desk sees it: the product the timeline has pinned now."""
    return SimpleNamespace(current_product_id=lambda: product_id, _live_session=lambda: None)


@pytest.fixture
def studio(tmp_path):
    instance = StudioService(data_dir=tmp_path / "studio")
    yield instance
    instance.close()


def desk_for(studio, *, ai=None, live=None, tiktok=None, speaker=None, clock=None, **settings):
    desk = ReplyDesk(studio, ai or FakeAI(), live or make_live(), tiktok or FakeTikTok(), voice=speaker or FakeVoice(),
                     clock=clock or Clock(), start_threads=False)
    desk._prices = PriceReader(FirstUnit())  # "ca" first, then rotates: predictable spoken text
    if settings:
        desk.configure(settings)
    return desk


class FirstUnit:
    def choice(self, options):
        return options[0]


def comment(text, username="lan.nguyen", msg_id="m1", nickname="Lan"):
    return {"comment": text, "username": username, "nickname": nickname, "msg_id": msg_id, "user_id": "u1"}


def error_code(operation) -> str:
    with pytest.raises(StudioError) as caught:
        operation()
    return caught.value.code


def test_question_heuristic():
    for text in ("giá bn shop", "50kg mặc size gì", "còn màu đen ko", "ship mấy ngày?", "1m58 45kg",
                 "giá: bao nhiu", "ib e", "tư vấn e với", "có ship cod hông", "còn size L k ạ", "áo này có không shop",
                 "quần dài bn ạ", "link đâu"):
        assert is_question(text), text
    for text in ("đẹp quá", "hello shop", "❤️❤️", "theo dõi shop", "xinh thế", "okk"):
        assert not is_question(text), text


# Real LIVE comments: Vietnamese viewers rarely type "?".
PRODUCT_QUESTIONS = ("quần bo ống ạ", "ống suông có chun ạ", "áo có túi", "chất nỉ hay cotton", "lên đơn cho em",
                     "em lấy 1 set", "màu xanh than", "quần có túi ko", "áo dày ko shop", "em 1m60", "size L",
                     "mẫu này ống đứng hay ống loe", "cạp chun", "có màu khác", "giặt máy được", "@vinhyen cho xem quần",
                     "quần dài bn ạ", "đẹp quá còn màu đen ko")
SMALL_TALK = ("đẹp quá", "xinh thế shop ơi", "hello shop", "chào em", "okkk", "follow shop rồi nha", "chúc shop đông khách",
              "❤️❤️", "hihihi", "dễ thương ghê", "đẹppp quáaa", "cảm ơn shop", "thả tim cho shop", "@lan.nguyen xinh quá",
              "hôm nay shop live đẹp thế", "yêu shop", "wow")


def test_only_small_talk_skips_the_ai():
    for text in PRODUCT_QUESTIONS:
        assert not is_small_talk(text), text
    for text in SMALL_TALK:
        assert is_small_talk(text), text


def test_product_questions_without_question_marks_reach_the_ai(studio):
    ai = FakeAI()
    desk = desk_for(studio, ai=ai)
    for n, text in enumerate(PRODUCT_QUESTIONS + SMALL_TALK):
        desk.ingest(comment(text, msg_id=f"q{n}", username=f"viewer{n}"), simulated=False)
    stages = {entry["comment"]: entry["stage"] for entry in desk.status()["entries"]}
    assert [t for t in PRODUCT_QUESTIONS if stages[t] != "queued"] == []
    assert [t for t in SMALL_TALK if stages[t] != "skipped"] == []


def test_ai_saying_nothing_to_answer_hides_the_comment(studio):
    ai = FakeAI(answer={"intent": "OTHER", "reply": "", "needs_review": False, "reason": "khen sản phẩm",
                        "usage": {"latency_ms": 5}})
    desk = desk_for(studio, ai=ai, auto_voice=True)
    desk.ingest(comment("mặc lên nhìn sang ghê luôn á"), simulated=False)
    desk.answer(desk._entry(desk._queue.popleft()))
    entry = desk.status()["entries"][0]
    assert entry["stage"] == "skipped" and entry["reason"] == "AI: không cần trả lời (khen sản phẩm)"
    assert entry["auto"] == [] and desk.status()["stats"]["answered"] == 0
    # Obscene or spam still reaches the operator: empty reply WITH review.
    ai.answer = {**ai.answer, "needs_review": True, "reason": "spam"}
    desk.ingest(comment("vào link lừa đảo", msg_id="m2", username="spam"), simulated=False)
    desk.answer(desk._entry(desk._queue.popleft()))
    assert desk.status()["entries"][0]["stage"] == "review"


def test_operator_edit_is_saved_and_the_ai_text_never_goes_out(studio):
    clock, speaker, tiktok = Clock(), FakeVoice(), FakeTikTok()
    desk = desk_for(studio, clock=clock, speaker=speaker, tiktok=tiktok, auto_voice=True, confirm_seconds=5)
    studio.set_tiktok_account(ACCOUNT) if hasattr(studio, "set_tiktok_account") else None
    entry_id = desk.ingest(comment("quần dài bn ạ"), simulated=False)["id"]
    desk.answer(desk._entry(desk._queue.popleft()))
    assert desk.status()["entries"][0]["auto_in"] == 5
    # Starting to edit stops the countdown; saving keeps the operator's text.
    assert desk.hold({"id": entry_id})["entry"]["auto"] == []
    saved = desk.edit({"id": entry_id, "text": "Quần dài riêng 59.000đ nha chị"})["entry"]
    assert saved["reply"] == "Quần dài riêng 59.000đ nha chị" and saved["edited"] is True
    assert desk.status()["entries"][0]["reply"] == "Quần dài riêng 59.000đ nha chị"
    desk.speak({"id": entry_id})  # Đọc after saving: the saved text, not the AI's
    # The voice reads the price the seller's way; the saved reply keeps the digits.
    assert speaker.calls[-1]["text"] == "Quần dài riêng năm mươi chín ca nha chị"
    assert error_code(lambda: desk.edit({"id": entry_id, "text": "  "})) == "VALIDATION_ERROR"
    assert error_code(lambda: desk.edit({"id": entry_id})) == "VALIDATION_ERROR"


def test_a_late_ai_answer_does_not_overwrite_the_operator_text(studio):
    desk = desk_for(studio)
    entry_id = desk.ingest(comment("giá bao nhiêu"), simulated=False)["id"]
    entry = desk._entry(desk._queue.popleft())
    desk.edit({"id": entry_id, "text": "Dạ 109k nha"})  # written by hand while the AI was still thinking
    desk.answer(entry)
    assert desk.status()["entries"][0]["reply"] == "Dạ 109k nha"


def test_the_whole_feed_is_returned(studio):
    desk = desk_for(studio)
    for n in range(120):
        desk.ingest(comment(f"đẹp quá {n}", msg_id=f"m{n}", username=f"user{n}"), simulated=False)
    status = desk.status()
    assert len(status["entries"]) == 120 and status["stats"]["received"] == 120


def test_filters_before_ai(studio):
    studio.import_tiktok_snapshot({**ACCOUNT, "user_name": "shopviet"}, [])
    desk = desk_for(studio, ignored_usernames=["@Spam.Bot"])
    stages = [desk.ingest(comment(*args), simulated=False)["stage"] for args in (
        ("giá bao nhiêu", "shopviet", "a"), ("giá bao nhiêu", "spam.bot", "b"), ("đẹp quá", "hoa", "c"),
        ("❤️❤️❤️", "hoa", "d"), ("giá bao nhiêu", "hoa", "e"), ("giá bao nhiêu", "hoa", "f"))]
    assert stages == ["ignored", "ignored", "skipped", "skipped", "queued", "ignored"]
    # The same chat event delivered twice is not shown again.
    desk.ingest(comment("giá bao nhiêu", "mai", "e"), simulated=False)
    assert len(desk.status()["entries"]) == 6 and desk.status()["queued"] == 1


def test_ai_disabled_and_answer_all(studio):
    desk = desk_for(studio, ai=FakeAI(enabled=False))
    assert desk.ingest(comment("giá?"), simulated=False)["reason"] == "AI đang tắt."
    desk = desk_for(studio, answer_all=True)
    assert desk.ingest(comment("đẹp quá", msg_id="z"), simulated=False)["stage"] == "queued"


def test_answer_uses_product_on_air_and_schedules_auto_send(studio):
    product = create_product(studio, "Áo linen")
    clock, ai = Clock(), FakeAI()
    desk = desk_for(studio, ai=ai, live=make_live(product["id"]), clock=clock,
                    auto_voice=True, auto_comment=True, confirm_seconds=5)
    entry_id = desk.ingest(comment("giá bao nhiêu"), simulated=False)["id"]
    desk.answer(desk._entry(desk._queue.popleft()))
    assert ai.calls == [{"comment": "giá bao nhiêu", "username": "Lan", "product_id": product["id"]}]
    entry = desk.status()["entries"][0]
    assert entry["id"] == entry_id and entry["stage"] == "ready" and entry["reply"] == "Dạ áo giá 389.000đ ạ"
    assert entry["auto"] == ["voice", "comment"] and entry["auto_in"] == 5
    assert desk.cancel({"id": entry_id})["entry"]["auto"] == []


def test_review_replies_are_never_sent_automatically(studio):
    ai = FakeAI(answer={"intent": "COMPLAINT", "reply": "Shop xin lỗi bạn", "needs_review": True, "reason": "",
                        "usage": None})
    desk = desk_for(studio, ai=ai, auto_voice=True, auto_comment=True)
    desk.ingest(comment("sao giao chậm vậy?"), simulated=False)
    desk.answer(desk._entry(desk._queue.popleft()))
    entry = desk.status()["entries"][0]
    assert entry["stage"] == "review" and entry["auto"] == [] and entry["auto_in"] is None


def test_simulated_comment_never_goes_to_tiktok(studio):
    tiktok = FakeTikTok()
    desk = desk_for(studio, tiktok=tiktok, auto_voice=True, auto_comment=True)
    entry_id = desk.simulate({"comment": "giá bao nhiêu shop?"})["entry"]["id"]
    desk.answer(desk._entry(desk._queue.popleft()))
    assert desk.status()["entries"][0]["auto"] == ["voice"]
    result = desk.send_comment({"id": entry_id})["entry"]
    assert result["comment_delivery"]["status"] == "FAILED" and tiktok.calls == []


def test_stale_questions_expire_before_ai(studio):
    clock, ai = Clock(), FakeAI()
    desk = desk_for(studio, ai=ai, clock=clock, max_age_seconds=30)
    desk.ingest(comment("giá?"), simulated=False)
    clock.now += 31
    desk.answer(desk._entry(desk._queue.popleft()))
    assert desk.status()["entries"][0]["stage"] == "expired" and ai.calls == []


def test_manual_voice_uses_settings_name_and_edited_text(studio):
    voice = FakeVoice()
    desk = desk_for(studio, speaker=voice, voice="vi-VN-NamMinhNeural", rate=10, duck_video=False)
    entry_id = desk.ingest(comment("giá?"), simulated=False)["id"]
    desk.answer(desk._entry(desk._queue.popleft()))
    result = desk.speak({"id": entry_id, "text": "  Dạ   389k ạ "})["entry"]
    assert result["stage"] == "done" and result["voice"]["status"] == "QUEUED" and result["reply"] == "Dạ 389k ạ"
    call = voice.calls[0]
    assert (call["voice"], call["rate"], call["duck"]) == ("vi-VN-NamMinhNeural", 10, False)
    # the name is either its own "Lan ơi," clip or inside the line where the voice comes down (viewer_name.py)
    assert (call["text"], call["intro"]) in (("Dạ ba trăm tám mươi chín ca ạ", "Lan ơi,"),
                                             ("Dạ, ba trăm tám mươi chín ca Lan ạ.", None),
                                             ("Dạ, ba trăm tám mươi chín ca Lan ạ", None))
    assert error_code(lambda: desk.speak({"id": entry_id, "text": ""})) == "VALIDATION_ERROR"


def test_voice_failure_is_reported_without_touching_comment(studio):
    desk = desk_for(studio, speaker=FakeVoice(AgentError("TTS_QUEUE_FULL", "Đang có 4 câu chờ đọc")))
    entry_id = desk.ingest(comment("giá?"), simulated=False)["id"]
    desk.answer(desk._entry(desk._queue.popleft()))
    entry = desk.speak({"id": entry_id})["entry"]
    assert entry["voice"] == {"status": "FAILED", "detail": "Đang có 4 câu chờ đọc"} and entry["comment_delivery"] is None


def test_comment_branch_sends_verified_account_and_pacing(studio):
    studio.import_tiktok_snapshot(ACCOUNT, [])
    tiktok = FakeTikTok()
    desk = desk_for(studio, tiktok=tiktok, comment_min_interval_seconds=10, comment_max_per_minute=3)
    entry_id = desk.ingest(comment("50kg mặc size gì", msg_id="tt-9"), simulated=False)["id"]
    desk.answer(desk._entry(desk._queue.popleft()))
    entry = desk.send_comment({"id": entry_id})["entry"]
    assert entry["comment_delivery"]["status"] == "CONFIRMED" and entry["stage"] == "done"
    payload = tiktok.calls[0]
    assert payload["expected_user_id"] == ACCOUNT["user_id"] and payload["text"] == "Dạ áo giá 389.000đ ạ"
    assert payload["target"]["msg_id"] == "tt-9" and payload["min_interval_seconds"] == 10
    assert payload["max_per_minute"] == 3


def test_comment_requires_a_verified_account(studio):
    tiktok = FakeTikTok()
    desk = desk_for(studio, tiktok=tiktok)
    entry_id = desk.ingest(comment("giá?"), simulated=False)["id"]
    desk.answer(desk._entry(desk._queue.popleft()))
    assert desk.send_comment({"id": entry_id})["entry"]["comment_delivery"]["status"] == "FAILED"
    assert tiktok.calls == []


@pytest.mark.parametrize("settings", [{"confirm_seconds": 99}, {"voice": "en-US"}, {"rate": 80},
                                      {"auto_voice": "yes"}, {"ignored_usernames": ["bad name!"]}, {"unknown": 1}])
def test_invalid_settings_are_rejected(studio, settings):
    desk = desk_for(studio)
    assert error_code(lambda: desk.configure(settings)) == "VALIDATION_ERROR"


def test_dismiss_removes_from_queue(studio):
    ai = FakeAI()
    desk = desk_for(studio, ai=ai)
    entry_id = desk.ingest(comment("giá?"), simulated=False)["id"]
    assert desk.dismiss({"id": entry_id})["entry"]["stage"] == "dismissed" and desk.status()["queued"] == 0
    assert error_code(lambda: desk.dismiss({"id": 999})) == "NOT_FOUND"


def test_worker_threads_answer_and_auto_speak(studio):
    voice = FakeVoice()
    desk = ReplyDesk(studio, FakeAI(), make_live(), FakeTikTok(), voice=voice)
    desk._prices = PriceReader(FirstUnit())
    try:
        desk.configure({"auto_voice": True, "confirm_seconds": 0})
        desk.ingest(comment("giá bao nhiêu?"), simulated=False)
        deadline = time.monotonic() + 5
        while not voice.calls and time.monotonic() < deadline:
            time.sleep(0.05)
        assert voice.calls and voice.calls[0]["text"] == "Dạ áo giá ba trăm tám mươi chín ca ạ"
    finally:
        desk.close()


class FakeLiveClient:
    def __init__(self, unique_id):
        self.unique_id, self.handlers = unique_id, {}

    def on(self, event_type):
        def register(handler):
            self.handlers[event_type.__name__] = handler
            return handler
        return register

    async def connect(self):
        await self.handlers["ConnectEvent"](None)
        user = SimpleNamespace(unique_id="lan.nguyen", nickname="Lan", id=42)
        await self.handlers["CommentEvent"](SimpleNamespace(user=user, comment="giá nhiêu?",
                                                            common=SimpleNamespace(msg_id=777)))

    async def disconnect(self):
        pass


def test_chat_reader_delivers_comments_with_stable_ids():
    received, states = [], []
    reader = ChatReader(received.append, lambda: states.append(1), FakeLiveClient)
    reader.start("shopviet")
    deadline = time.monotonic() + 5
    reader.backoff = (60,)
    while (not received or reader.snapshot()["status"] in ("connecting", "connected")) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert received == [{"msg_id": "777", "username": "lan.nguyen", "nickname": "Lan", "user_id": "42",
                         "comment": "giá nhiêu?"}]
    # TikTok closed the chat while nobody pressed Stop: the reader connects again by itself.
    assert reader.snapshot()["status"] == "reconnecting" and reader.snapshot()["reconnects"] == 1
    reader.stop()
    assert reader.snapshot()["status"] == "idle"


class DroppingClient(FakeLiveClient):
    """Each connection delivers one comment, then TikTok drops it."""
    count = 0

    async def connect(self):
        DroppingClient.count += 1
        await self.handlers["ConnectEvent"](None)
        user = SimpleNamespace(unique_id="lan.nguyen", nickname="Lan", id=42)
        await self.handlers["CommentEvent"](SimpleNamespace(user=user, comment=f"câu {DroppingClient.count}?",
                                                            common=SimpleNamespace(msg_id=DroppingClient.count)))
        if DroppingClient.count >= 3:
            raise ConnectionError("network down")


def test_chat_reader_reconnects_after_drops_until_stopped():
    DroppingClient.count = 0
    received = []
    reader = ChatReader(received.append, lambda: None, DroppingClient)
    reader.backoff = (0,)
    reader.start("shopviet")
    deadline = time.monotonic() + 5
    while len(received) < 3 and time.monotonic() < deadline:
        time.sleep(0.02)
    reader.backoff = (60,)
    assert [r["comment"] for r in received[:3]] == ["câu 1?", "câu 2?", "câu 3?"]
    while reader.snapshot()["status"] != "reconnecting" and time.monotonic() < deadline:
        time.sleep(0.02)
    assert "network down" in reader.snapshot()["error"]
    # While it waits to reconnect it is still running: a second start is refused, Stop cancels the reconnect.
    with pytest.raises(StudioError):
        reader.start("other")
    reader.stop()
    time.sleep(0.1)
    assert reader.snapshot()["status"] == "idle"


class FakeReader:
    def __init__(self):
        self.state, self.started = "idle", []

    def snapshot(self):
        return {"username": "", "status": self.state, "error": ""}

    def start(self, username):
        self.started.append(username)
        self.state = "connected"

    def stop(self):
        self.state = "idle"


def test_chat_follows_the_live_session(studio):
    studio.import_tiktok_snapshot({**ACCOUNT, "user_name": "shopviet"}, [])
    live = make_live()
    live.session_listeners = []
    desk = desk_for(studio, live=live)
    desk.reader = FakeReader()
    assert live.session_listeners == [desk._on_session]
    desk._on_session({"id": "s"}, True)
    assert desk.reader.started == ["shopviet"] and desk.reader.state == "connected"
    desk._on_session({"id": "s"}, False)
    assert desk.reader.state == "idle"


def test_chat_started_by_hand_or_disabled_follow_is_left_alone(studio):
    studio.import_tiktok_snapshot({**ACCOUNT, "user_name": "shopviet"}, [])
    live = make_live()
    live.session_listeners = []
    desk = desk_for(studio, live=live, follow_session=False)
    desk.reader = FakeReader()
    desk._on_session({"id": "s"}, True)
    assert desk.reader.started == []
    desk.configure({"follow_session": True})
    desk.chat_start({})
    desk._on_session({"id": "s"}, False)
    assert desk.reader.state == "connected"  # the operator started it, so it keeps reading


# --- shop knowledge, viewer memory and lineup ------------------------------------------------
def save_qa(studio, *entries):
    from sarae_agent.studio.knowledge import SETTING_KEY, validate_shop
    studio.set_setting(SETTING_KEY, validate_shop({"qa": [{"keywords": k, "answer": a} for k, a in entries]}))


def test_shop_qa_is_never_sent_without_the_ai(studio):
    """Phase 2 (17 Dec 2026): a keyword hit only marks the entry for the AI ("đỏ đô còn size M không" hits a colour
    entry yet asks about stock), so even one clear hit goes to the AI."""
    save_qa(studio, (["kiểm hàng"], "Dạ bạn được kiểm hàng trước khi nhận ạ."), (["ship"], "Giao 2-4 ngày ạ."))
    ai = FakeAI()
    desk = desk_for(studio, ai=ai, auto_voice=True)
    desk.ingest(comment("kiem hang duoc ko shop"), simulated=False)
    desk.answer(desk._entry(desk._queue.popleft()))
    entry = desk.status()["entries"][0]
    assert entry["stage"] == "ready" and entry["reply"] == "Dạ áo giá 389.000đ ạ"
    assert "Q&A" not in entry["reason"] and len(ai.calls) == 1
    desk.ingest(comment("ship có kiểm hàng không", msg_id="m2", username="b"), simulated=False)
    desk.answer(desk._entry(desk._queue.popleft()))
    assert len(ai.calls) == 2


@pytest.mark.parametrize("text", ["có freeship không shop", "fs k shop", "phí ship bao nhiêu", "mã freeship đâu",
                                  "đơn bao nhiêu thì được freeship", "ship mất phí không"])
def test_a_shipping_fee_question_gets_the_tiktok_account_line_at_once(studio, text):
    """PM 9 Dec 2026: never free shipping; the fee depends on each viewer's TikTok account. A shop Q&A promising free
    shipping (saved before the rule) is never said."""
    from sarae_agent.studio.knowledge import SETTING_KEY, SHIP_FEE_REPLY
    studio.set_setting(SETTING_KEY, {"policies": {}, "qa": [{"keywords": ["freeship"], "answer": "Freeship đơn từ 99k ạ."}]})
    ai = FakeAI()
    desk = desk_for(studio, ai=ai, auto_voice=True)
    desk.ingest(comment(text), simulated=False)
    desk.answer(desk._entry(desk._queue.popleft()))
    entry = desk.status()["entries"][0]
    assert entry["stage"] == "ready" and entry["reply"] == SHIP_FEE_REPLY and ai.calls == []


def test_a_delivery_time_question_is_not_the_fee_line(studio):
    ai = FakeAI()
    desk = desk_for(studio, ai=ai)
    desk.ingest(comment("ship mấy ngày shop"), simulated=False)
    desk.answer(desk._entry(desk._queue.popleft()))
    assert len(ai.calls) == 1


def test_with_the_ai_off_only_the_shipping_fee_question_is_taken(studio):
    """Q&A needs the AI now (the user accepted it, 17 Dec 2026); the fixed shipping-fee line does not."""
    from sarae_agent.studio.knowledge import SHIP_FEE_REPLY
    save_qa(studio, (["kiểm hàng"], "Dạ được kiểm hàng ạ."))
    ai = FakeAI(enabled=False)
    desk = desk_for(studio, ai=ai)
    desk.ingest(comment("kiểm hàng được không"), simulated=False)
    desk.ingest(comment("áo có túi không", msg_id="m2", username="b"), simulated=False)
    desk.ingest(comment("có freeship không shop", msg_id="m3", username="c"), simulated=False)
    entries = {e["comment"]: e for e in desk.status()["entries"]}
    assert {text: (e["stage"], e["reason"]) for text, e in entries.items()} == {
        "kiểm hàng được không": ("skipped", "AI đang tắt."), "áo có túi không": ("skipped", "AI đang tắt."),
        "có freeship không shop": ("queued", "")}
    desk.answer(desk._entry(desk._queue.popleft()))
    entry = desk.status()["entries"][0]
    assert entry["stage"] == "ready" and entry["reply"] == SHIP_FEE_REPLY and ai.calls == []


def test_the_ai_remembers_what_this_viewer_said(studio):
    ai = FakeAI(answer={"intent": "ASK_SIZE", "reply": "Dạ 52kg bạn mặc size L ạ", "needs_review": False,
                        "reason": "bảng size", "usage": {"latency_ms": 5}})
    clock = Clock()
    desk = desk_for(studio, ai=ai, clock=clock, live=make_live("p1"))
    desk.ingest(comment("em 52kg"), simulated=False)
    desk.answer(desk._entry(desk._queue.popleft()))
    desk.ingest(comment("đẹp", msg_id="x", username="other"), simulated=False)
    desk.ingest(comment("vậy lấy size nào", msg_id="m2"), simulated=False)
    desk.answer(desk._entry(desk._queue.popleft()))
    assert ai.context[0]["history"] is None
    assert ai.context[1]["history"] == [{"khach": "em 52kg", "shop": "Dạ 52kg bạn mặc size L ạ", "cung_mau_dang_live": True}]
    # Another viewer has no history; an old conversation is forgotten.
    desk.ingest(comment("size nào vừa", msg_id="m3", username="b"), simulated=False)
    desk.answer(desk._entry(desk._queue.popleft()))
    assert ai.context[2]["history"] is None
    clock.now += ReplyDesk.HISTORY_SECONDS + 1
    desk.configure({"max_age_seconds": 300})
    desk.ingest(comment("còn màu đen ko", msg_id="m4"), simulated=False)
    desk.answer(desk._entry(desk._queue.popleft()))
    assert ai.context[3]["history"] is None


def test_history_keeps_only_the_last_turns(studio):
    ai = FakeAI()
    desk = desk_for(studio, ai=ai)
    for n in range(ReplyDesk.HISTORY_TURNS + 2):
        desk.ingest(comment(f"câu hỏi số {n} giá sao", msg_id=f"m{n}"), simulated=False)
        desk.answer(desk._entry(desk._queue.popleft()))
    history = ai.context[-1]["history"]
    assert len(history) == ReplyDesk.HISTORY_TURNS  # the previous turns; the comment being answered is not one
    assert history[-1]["khach"] == f"câu hỏi số {ReplyDesk.HISTORY_TURNS} giá sao"


def test_the_ai_sees_the_lineup_but_never_pins(studio):
    from studio_helpers import tiktok_row
    studio.import_tiktok_snapshot(ACCOUNT, [tiktok_row("Set bộ HELO", product_id=901, price_text="109.000₫"),
                                            tiktok_row("Áo trắng", product_id=902, price_text="89.000₫"),
                                            tiktok_row("Quần ống loe", product_id=903)])
    products = {p["name"]: p for p in studio.dispatch("studio.products.list", {})["products"]}
    on_air = products["Set bộ HELO"]["id"]
    # A product TikTok no longer lists stays in Studio but is never offered.
    studio.import_tiktok_snapshot(ACCOUNT, [tiktok_row("Set bộ HELO", product_id=901, price_text="109.000₫"),
                                            tiktok_row("Áo trắng", product_id=902, price_text="89.000₫")])
    ai = FakeAI()
    desk = desk_for(studio, ai=ai, live=make_live(on_air))
    desk.ingest(comment("mẫu áo trắng giá sao"), simulated=False)
    desk.answer(desk._entry(desk._queue.popleft()))
    others = ai.context[0]["others"]
    assert [o["ten"] for o in others] == ["Áo trắng"]
    assert others[0]["gia_ban"] == "89.000đ" and others[0]["co_trong_buoi_live_hom_nay"] is False
    assert ai.calls[0]["product_id"] == on_air


def test_lineup_puts_todays_pinned_products_first(studio):
    import sqlite3
    from studio_helpers import tiktok_row
    studio.import_tiktok_snapshot(ACCOUNT, [tiktok_row("Set bộ HELO", product_id=911), tiktok_row("Áo A", product_id=912),
                                            tiktok_row("Áo Z", product_id=913)])
    ids = {p["name"]: p["id"] for p in studio.dispatch("studio.products.list", {})["products"]}
    media_id = "00000000-0000-4000-8000-000000000009"
    connection = sqlite3.connect(studio.database_path)
    try:
        with connection:
            connection.execute("""INSERT INTO media(id, product_id, original_name, relative_path, size_bytes, sha256,
                mime_type, created_at) VALUES (?, NULL, 'a.mp4', 'a.mp4', 1, ?, 'video/mp4', 'now')""", (media_id, "0" * 64))
            connection.executemany("INSERT INTO media_markers(media_id, at_ms, action, product_id, seq) VALUES (?, ?, ?, ?, ?)",
                                   [(media_id, 0, "PIN_PRODUCT", ids["Set bộ HELO"], 0),
                                    (media_id, 5000, "PIN_PRODUCT", ids["Áo Z"], 1)])
    finally:
        connection.close()
    lineup = studio.lineup([media_id], exclude_id=ids["Set bộ HELO"])
    assert [p["name"] for p in lineup["session"]] == ["Áo Z"] and [p["name"] for p in lineup["others"]] == ["Áo A"]
    live = SimpleNamespace(current_product_id=lambda: ids["Set bộ HELO"], _live_session=lambda: {"video_ids": [media_id]})
    ai = FakeAI()
    desk = desk_for(studio, ai=ai, live=live)
    desk.ingest(comment("áo z còn không"), simulated=False)
    desk.answer(desk._entry(desk._queue.popleft()))
    assert [(o["ten"], o["co_trong_buoi_live_hom_nay"]) for o in ai.context[0]["others"]] == [("Áo Z", True), ("Áo A", False)]


def test_a_broken_lineup_never_blocks_the_reply(studio, monkeypatch):
    ai = FakeAI()
    desk = desk_for(studio, ai=ai)
    monkeypatch.setattr(studio, "lineup", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db")))
    desk.ingest(comment("giá sao shop"), simulated=False)
    desk.answer(desk._entry(desk._queue.popleft()))
    assert ai.context[0]["others"] is None and desk.status()["entries"][0]["stage"] == "ready"


def test_the_voice_says_prices_the_sellers_way_but_the_comment_keeps_digits(studio):
    studio.import_tiktok_snapshot({**ACCOUNT, "user_name": "shopviet"}, [])
    speaker, tiktok = FakeVoice(), FakeTikTok()
    desk = desk_for(studio, speaker=speaker, tiktok=tiktok, auto_voice=True, auto_comment=True, confirm_seconds=0)
    desk.ingest(comment("giá sao shop"), simulated=False)
    desk.answer(desk._entry(desk._queue.popleft()))
    entry = desk._entries[0]
    desk._speak(entry, entry["reply"])
    desk._comment(entry, entry["reply"])
    assert speaker.calls[0]["text"] == "Dạ áo giá ba trăm tám mươi chín ca ạ" and "nghìn" not in speaker.calls[0]["text"]
    assert tiktok.calls[0]["text"] == "Dạ áo giá 389.000đ ạ"


def test_the_desk_passes_the_smart_size_switch(studio):
    ai = FakeAI()
    desk = desk_for(studio, ai=ai)
    assert desk.settings()["smart_size"] is True
    desk.ingest(comment("m52 49kg mặc size gì"), simulated=False)
    desk.answer(desk._entry(desk._queue.popleft()))
    assert ai.context[-1]["smart_size"] is True
    desk.configure({"smart_size": False})
    desk.ingest(comment("m55 52kg mặc size nào", msg_id="m2"), simulated=False)
    desk.answer(desk._entry(desk._queue.popleft()))
    assert ai.context[-1]["smart_size"] is False


# --- names and openings (ported from sarae-ai-live-studio b576feb / cf4bb87, lives 11 and 14 Dec 2026) ----------------

def test_an_answer_that_names_the_viewer_gets_no_second_call(studio):
    # live 11 Dec 2026: "Phương Nguyễn ơi, Phương Nguyễn cho em xin ..."
    speaker = FakeVoice()
    ai = FakeAI(answer={"intent": "ASK_SIZE", "reply": "Phương cho shop xin thêm cân nặng để shop tư vấn nha.",
                        "needs_review": False, "reason": "", "usage": None})
    desk = desk_for(studio, ai=ai, speaker=speaker)
    for n in range(6):                       # whichever way keep_oi turns, the name is said once
        desk.ingest(comment("mặc size gì", username=f"p{n}", msg_id=f"p{n}", nickname="Phương"), simulated=False)
        desk.answer(desk._entry(desk._queue.popleft()))
        desk._speak(desk._entries[0], desk._entries[0]["reply"])
    for call in speaker.calls:
        assert call["intro"] is None and call["text"].count("Phương") == 1, call


def test_not_every_spoken_answer_opens_on_da(studio):
    # owner, live 14 Dec 2026: right after an answer that opened on "Dạ", the next one goes straight to the answer
    speaker = FakeVoice()
    ai = FakeAI(answer={"intent": "ASK_COLOR", "reply": "Dạ, mẫu này shop còn màu đen với trắng nha.",
                        "needs_review": False, "reason": "", "usage": None})
    desk = desk_for(studio, ai=ai, speaker=speaker)
    for n in range(2):                       # nicknames that are not called: no name to soften the line with
        desk.ingest(comment("còn màu gì", username=f"v{n}", msg_id=f"v{n}", nickname="thống lĩnh loài bò"),
                    simulated=False)
        desk.answer(desk._entry(desk._queue.popleft()))
        desk._speak(desk._entries[0], desk._entries[0]["reply"])
    assert [c["text"] for c in speaker.calls] == ["Dạ, mẫu này shop còn màu đen với trắng nha.",
                                                  "Mẫu này shop còn màu đen với trắng nha."]


def test_chat_rate_limit_retries_and_counts_success_only(studio):
    studio.import_tiktok_snapshot(ACCOUNT, [])
    sender = FakeTikTok("RATE_LIMITED")
    desk = desk_for(studio, tiktok=sender)
    pending = []
    desk._later = lambda delay, action: pending.append((delay, action))
    entry_id = desk.ingest(comment("giá?"), simulated=False)["id"]
    desk.answer(desk._entry(desk._queue.popleft()))
    desk.send_comment({"id": entry_id})
    assert len(sender.calls) == 1 and pending[0][0] == 8.5
    assert desk.stats["failed"] == 0
    sender.status = "CONFIRMED"
    pending.pop()[1]()
    assert len(sender.calls) == 2 and desk.stats["commented"] == 1
    assert desk.stats["failed"] == 0


def _rate_limited_desk(studio, clock=None):
    studio.import_tiktok_snapshot(ACCOUNT, [])
    sender = FakeTikTok("RATE_LIMITED")
    desk = desk_for(studio, tiktok=sender, clock=clock)
    pending = []
    desk._later = lambda delay, action: pending.append(action)
    entry_id = desk.ingest(comment("giá?"), simulated=False)["id"]
    desk.answer(desk._entry(desk._queue.popleft()))
    desk.send_comment({"id": entry_id})
    assert len(sender.calls) == 1 and len(pending) == 1
    return desk, sender, pending, entry_id


def test_chat_retry_does_not_send_after_the_deadline_and_counts_it(studio):
    clock = Clock()
    desk, sender, pending, entry_id = _rate_limited_desk(studio, clock)
    clock.now += 10000
    sender.status = "CONFIRMED"
    pending.pop()()
    assert len(sender.calls) == 1
    assert desk._entry(entry_id)["comment_delivery"]["status"] == "EXPIRED"
    assert desk.stats["failed"] == 1 and desk.stats["commented"] == 0        # never posted: counted once


def test_chat_retry_does_not_send_after_the_desk_closed(studio):
    desk, sender, pending, entry_id = _rate_limited_desk(studio)
    desk.close()
    sender.status = "CONFIRMED"
    pending.pop()()
    assert len(sender.calls) == 1 and desk.stats["commented"] == 0


# --- review 17 Dec 2026: an operator action since the first try voids the waiting retry -----------------------------
def test_a_dismissed_card_is_never_posted_by_a_waiting_retry(studio):
    desk, sender, pending, entry_id = _rate_limited_desk(studio)
    desk.dismiss({"id": entry_id})
    sender.status = "CONFIRMED"
    pending.pop()()
    entry = desk._entry(entry_id)
    assert len(sender.calls) == 1 and entry["stage"] == "dismissed"
    assert entry["comment_delivery"]["status"] == "CANCELLED" and desk.stats["commented"] == 0


@pytest.mark.parametrize("action", ["edit", "hold"])
def test_an_edited_or_held_answer_is_not_posted_with_its_old_text(studio, action):
    desk, sender, pending, entry_id = _rate_limited_desk(studio)
    if action == "edit":
        desk.edit({"id": entry_id, "text": "Câu đã sửa nha."})
    else:
        desk.hold({"id": entry_id})
    sender.status = "CONFIRMED"
    pending.pop()()
    entry = desk._entry(entry_id)
    assert len(sender.calls) == 1 and entry["comment_delivery"]["status"] == "CANCELLED"
    assert desk.stats["commented"] == 0 and desk.stats["failed"] == 0
    desk.send_comment({"id": entry_id})                       # the operator's own "Gửi" posts the text on the card
    assert sender.calls[-1]["text"] == entry["reply"] and entry["comment_delivery"]["status"] == "CONFIRMED"
    assert "send_token" not in desk._public(entry) and "retry_waiting" not in desk._public(entry)


def test_a_second_send_press_is_one_chain_and_keeps_the_posted_status(studio):
    desk, sender, pending, entry_id = _rate_limited_desk(studio)
    sender.status = "CONFIRMED"
    desk.send_comment({"id": entry_id})                       # pressed again while the first retry waits
    sender.status = "DUPLICATE"
    pending.pop()()                                           # the first press's retry: void
    entry = desk._entry(entry_id)
    assert len(sender.calls) == 2 and entry["comment_delivery"]["status"] == "CONFIRMED"
    assert desk.stats["commented"] == 1 and desk.stats["failed"] == 0
    desk.send_comment({"id": entry_id})                       # pressed once more after it was posted
    assert entry["comment_delivery"]["status"] == "CONFIRMED" and desk.stats["failed"] == 0


# --- review 17 Dec 2026: the instant lines on the desk ---------------------------------------------------------------
def _set_on_air(studio):
    product = create_product(studio, "Set nỉ bộ đồ")
    studio.set_setting("product_detail:" + product["id"], {"product_id": product["tiktok_product_id"], "variants": [
        {"color": "Đen", "size": "M", "stock": 5, "price": 250000, "sale_price": 189000},
        {"color": "Trắng", "size": "M", "stock": 5, "price": 250000, "sale_price": 189000}]})
    return product


def _answered(desk, text, **who):
    desk.ingest(comment(text, msg_id=text, username=who.get("username", text[:20].replace(" ", ""))), simulated=False)
    desk.answer(desk._entry(desk._queue.popleft()))
    return desk.status()["entries"][0]


def test_the_desk_answers_a_variant_question_at_once_without_the_ai(studio):
    product = _set_on_air(studio)
    ai = FakeAI()
    desk = desk_for(studio, ai=ai, live=make_live(product["id"]))
    entry = _answered(desk, "màu đen còn không")
    assert entry["reply"] == "Dạ, màu đen shop còn hàng nha." and entry["intent"] == "ASK_STOCK" and ai.calls == []


@pytest.mark.parametrize("text", ["váy đen còn không", "giỏ 3 size M còn không", "cái áo trắng lúc nãy còn không"])
def test_the_desk_leaves_a_comment_about_another_product_to_the_ai(studio, text):
    product = _set_on_air(studio)
    ai = FakeAI()
    desk = desk_for(studio, ai=ai, live=make_live(product["id"]))
    _answered(desk, text)
    assert len(ai.calls) == 1 and ai.calls[0]["comment"] == text


def test_the_shipping_line_comes_first_and_a_qa_hit_goes_to_the_ai_before_the_instant_lines(studio):
    # 18 Dec 2026 (owner): a comment that hits a Q&A entry is left to the AI (which sees the hit marked), never to a
    # fixed quick line. Q&A is never sent from keywords alone.
    from sarae_agent.studio.knowledge import SHIP_FEE_REPLY
    product = _set_on_air(studio)
    save_qa(studio, (["còn hàng"], "Dạ mẫu nào shop lên LIVE cũng còn hàng ạ."))
    ai = FakeAI()
    desk = desk_for(studio, ai=ai, live=make_live(product["id"]))
    assert _answered(desk, "xoay lại phí ship bao nhiêu")["reply"] == SHIP_FEE_REPLY and ai.calls == []
    entry = _answered(desk, "còn hàng không shop")
    assert len(ai.calls) == 1 and entry["intent"] != "ASK_STOCK"
    assert entry["reply"] != "Dạ mẫu nào shop lên LIVE cũng còn hàng ạ."


def test_the_pinned_products_qa_hit_also_goes_to_the_ai_before_the_instant_lines(studio):
    product = _set_on_air(studio)
    studio.dispatch("studio.products.update", {"id": product["id"], "qa": [
        {"keywords": ["còn hàng"], "answer": "Dạ mẫu này còn đủ size nha."}]})
    ai = FakeAI()
    desk = desk_for(studio, ai=ai, live=make_live(product["id"]))
    _answered(desk, "còn hàng không shop")
    assert len(ai.calls) == 1
    # a comment hitting no Q&A still gets the instant stock line, no AI call
    assert _answered(desk, "màu đen còn không")["intent"] == "ASK_STOCK" and len(ai.calls) == 1


def test_a_request_to_the_presenter_is_answered_while_the_ai_is_off(studio):
    from sarae_agent.studio.quick_replies import HOST_ACTION_LINES
    ai = FakeAI(enabled=False)
    desk = desk_for(studio, ai=ai)
    first, second = _answered(desk, "xoay lại"), _answered(desk, "đứng xa xa xem với")
    assert {first["reply"], second["reply"]} == set(HOST_ACTION_LINES) and first["stage"] == "ready"
    # both wordings said just now: nothing to answer with while the AI is off, never an AI call or a failed card
    third = _answered(desk, "lùi ra chút đi c")
    assert third["stage"] == "skipped" and third["reason"] == "AI đang tắt." and ai.calls == []
    assert desk.ingest(comment("em sẽ quay lại mua sau", msg_id="later"), simulated=False)["reason"] == "AI đang tắt."


def test_a_broken_instant_line_never_costs_the_ai_reply(studio, monkeypatch):
    from sarae_agent.studio import replies as replies_module
    product = _set_on_air(studio)
    ai = FakeAI()
    desk = desk_for(studio, ai=ai, live=make_live(product["id"]))
    monkeypatch.setattr(replies_module, "variant_reply", lambda *a, **k: 1 / 0)
    entry = _answered(desk, "màu đen còn không")
    assert len(ai.calls) == 1 and entry["reply"] == "Dạ áo giá 389.000đ ạ"
