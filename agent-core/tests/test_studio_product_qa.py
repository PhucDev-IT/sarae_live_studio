"""Per-product Q&A: validation and storage, the reply desk (Q&A never answers without the AI), the AI context with
the entries a comment hits marked "khop"."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from sarae_agent.studio import storage as storage_module
from sarae_agent.studio.ai import StudioAI, product_brief, product_prompt_context, reply_prompt
from sarae_agent.studio.knowledge import MAX_PRODUCT_QA, SETTING_KEY, validate_shop
from sarae_agent.studio.replies import ReplyDesk
from sarae_agent.studio.service import StudioError, StudioService
from studio_helpers import ACCOUNT, create_product, tiktok_row


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local-app-data"))
    monkeypatch.delenv("SARAE_STUDIO_DATA_DIR", raising=False)


@pytest.fixture
def studio(tmp_path):
    instance = StudioService(data_dir=tmp_path / "studio")
    try:
        yield instance
    finally:
        instance.close()


def error(operation) -> StudioError:
    with pytest.raises(StudioError) as caught:
        operation()
    return caught.value


def update(studio, product, **fields):
    return studio.dispatch("studio.products.update", {"id": product["id"], **fields})["product"]


def qa(*entries):
    return [{"keywords": keywords, "answer": answer} for keywords, answer in entries]


# --- validation and storage -------------------------------------------------------------------
def test_product_qa_is_validated_cleaned_and_listed(studio):
    product = create_product(studio, "Set linen")
    assert product["qa"] == []
    saved = update(studio, product, qa=[{"keywords": ["  chất  vải ", "Chất vải", "chat vai", "linen"],
                                         "answer": "  Dạ chất linen   mát ạ. "}])
    assert saved["qa"] == [{"keywords": ["chất vải", "linen"], "answer": "Dạ chất linen mát ạ."}]
    listed = studio.dispatch("studio.products.list", {})["products"][0]
    assert listed["qa"] == saved["qa"] and listed["description"] == ""  # only the Q&A changed
    assert studio.product_context(product["id"])["qa"] == saved["qa"]
    assert studio.product_qa(product["id"]) == saved["qa"]
    # Saved with the description and facts in one call, and cleared with an empty list.
    both = update(studio, product, description="Set đi biển", qa=[])
    assert both["qa"] == [] and both["description"] == "Set đi biển"


@pytest.mark.parametrize("bad", [
    "chất vải", [{"keywords": [], "answer": "Dạ"}], [{"keywords": ["a"] * 7, "answer": "Dạ"}],
    [{"keywords": ["x" * 41], "answer": "Dạ"}], [{"keywords": ["chất"], "answer": " "}],
    [{"keywords": ["chất"], "answer": "a" * 301}], [{"keywords": ["chất"], "answer": "Dạ", "extra": 1}],
    [{"keywords": ["chất"]}], [{"keywords": ["!!!"], "answer": "Dạ"}],
    qa(*[([f"câu {n}"], "Dạ") for n in range(MAX_PRODUCT_QA + 1)]),
])
def test_invalid_product_qa_is_refused(studio, bad):
    product = create_product(studio)
    assert error(lambda: update(studio, product, qa=bad)).code == "VALIDATION_ERROR"
    assert studio.product_qa(product["id"]) == []


def test_twenty_entries_are_allowed(studio):
    product = create_product(studio)
    assert len(update(studio, product, qa=qa(*[([f"câu {n}"], "Dạ") for n in range(MAX_PRODUCT_QA)]))["qa"]) == 20


@pytest.mark.parametrize("answer", ["Freeship cho mẫu này ạ.", "Mẫu này shop bao ship nha.", "Miễn phí vận chuyển ạ."])
def test_a_free_shipping_answer_is_refused_on_product_save(studio, answer):
    """PM 9 Dec 2026, as for the shop's Q&A: the shipping fee depends on each viewer's TikTok account."""
    product = create_product(studio)
    caught = error(lambda: update(studio, product, qa=qa((["chất"], "Dạ cotton ạ."), (["ship"], answer))))
    assert caught.code == "VALIDATION_ERROR" and caught.details == {"field": "qa"}
    assert caught.message.startswith("Câu Q&A 2:") and "TikTok" in caught.message
    assert studio.product_qa(product["id"]) == []


def test_update_needs_a_field_and_keeps_qa_across_tiktok_sync(studio):
    row = tiktok_row("Áo thun", product_id=777)
    studio.import_tiktok_snapshot(ACCOUNT, [row])
    product = studio.dispatch("studio.products.list", {})["products"][0]
    assert error(lambda: studio.dispatch("studio.products.update", {"id": product["id"]})).code == "VALIDATION_ERROR"
    update(studio, product, qa=qa((["chất"], "Dạ cotton ạ.")))
    studio.import_tiktok_snapshot(ACCOUNT, [{**row, "name": "Áo thun mới"}])
    again = studio.dispatch("studio.products.list", {})["products"][0]
    assert again["name"] == "Áo thun mới" and again["qa"] == qa((["chất"], "Dạ cotton ạ."))


def test_migration_12_gives_old_products_an_empty_qa(tmp_path, monkeypatch):
    root = tmp_path / "studio"
    with monkeypatch.context() as patch:  # a database of the previous version, with a product
        patch.setattr(storage_module, "MIGRATIONS", storage_module.MIGRATIONS[:11])
        old = StudioService(data_dir=root)
        product = create_product(old, "Áo cũ")
        assert product["qa"] == []  # a row without the column reads as no Q&A
        old.close()
    service = StudioService(data_dir=root)
    try:
        assert service.dispatch("studio.products.list", {})["products"][0]["qa"] == []
        assert update(service, product, qa=qa((["chất"], "Dạ cotton ạ.")))["qa"][0]["answer"] == "Dạ cotton ạ."
    finally:
        service.close()


def test_a_broken_qa_column_reads_as_none(studio):
    product = create_product(studio)
    for raw in ("not json", '{"a": 1}', '[{"keywords": "chất", "answer": 1}]'):
        studio._storage.connection.execute("UPDATE products SET qa = ? WHERE id = ?", (raw, product["id"]))
        assert studio.dispatch("studio.products.list", {})["products"][0]["qa"] == []
        assert studio.product_context(product["id"])["qa"] == [] and studio.product_qa(product["id"]) == []
    assert studio.product_qa("00000000-0000-4000-8000-000000000000") == []


# --- reply desk -----------------------------------------------------------------------------------
class FakeAI:
    def __init__(self, enabled=True):
        self.enabled, self.calls = enabled, []

    def config(self):
        return {"config": {"enabled": self.enabled}}

    def reply(self, params, **kwargs):
        self.calls.append(params)
        return {"intent": "OTHER", "reply": "Dạ AI trả lời ạ", "needs_review": False, "reason": "ai", "usage": None,
                "product_id": params.get("product_id"), "action_executed": False}


class FakeVoice:
    def speak(self, text, voice, **kwargs):
        return {"status": "queued", "position": 1}

    def status(self):
        return {}

    def clear(self):
        pass

    def close(self):
        pass


class FakeTikTok:
    def chat_send(self, payload):
        return {"status": "CONFIRMED", "mode": "DIRECT_REPLY", "error": None}


def desk_for(studio, *, ai, pinned):
    live = SimpleNamespace(current_product_id=lambda: pinned, _live_session=lambda: None)
    return ReplyDesk(studio, ai, live, FakeTikTok(), voice=FakeVoice(), clock=lambda: 1000.0, start_threads=False)


def ask(desk, text, msg_id="m1"):
    desk.ingest({"comment": text, "username": "lan" + msg_id, "nickname": "Lan", "msg_id": msg_id, "user_id": "u1"},
                simulated=False)
    entry = next(e for e in desk._entries if e["msg_id"] == msg_id)
    if desk._queue and desk._queue[0] == entry["id"]:
        desk.answer(desk._entry(desk._queue.popleft()))
    return entry


def save_shop_qa(studio, *entries):
    studio.set_setting(SETTING_KEY, validate_shop({"qa": qa(*entries)}))


@pytest.fixture
def two_products(studio):
    linen, thun = create_product(studio, "Set linen"), create_product(studio, "Áo thun")
    update(studio, linen, qa=qa((["chất"], "Dạ set linen chất linen tưng ạ."), (["giặt máy"], "Dạ giặt máy nhẹ ạ.")))
    update(studio, thun, qa=qa((["chất"], "Dạ áo cotton 100% ạ.")))
    save_shop_qa(studio, (["chất"], "Dạ chất vải ghi ở mô tả ạ."), (["kiểm hàng"], "Dạ được kiểm hàng ạ."))
    return linen, thun


def test_a_comment_hitting_a_qa_goes_to_the_ai(studio, two_products):
    # Phase 2 (17 Dec 2026): a keyword only points the AI at a ready answer; nothing is sent without the AI.
    linen, _ = two_products
    ai = FakeAI()
    desk = desk_for(studio, ai=ai, pinned=linen["id"])
    entry = ask(desk, "chất gì vậy shop")                       # the pinned product's Q&A
    assert entry["reply"] == "Dạ AI trả lời ạ" and entry["reason"] == "ai" and ai.calls[-1]["product_id"] == linen["id"]
    assert ask(desk, "kiểm hàng được ko", msg_id="m2")["reply"] == "Dạ AI trả lời ạ"   # the shop's Q&A
    assert ask(desk, "áo có túi không", msg_id="m3")["reply"] == "Dạ AI trả lời ạ"     # neither
    assert len(ai.calls) == 3
    desk = desk_for(studio, ai=ai, pinned=None)
    assert ask(desk, "chất gì", msg_id="m4")["reason"] == "ai" and len(ai.calls) == 4


def test_the_shipping_fee_line_keeps_its_precedence(studio, two_products):
    from sarae_agent.studio.knowledge import SHIP_FEE_REPLY
    linen, _ = two_products
    update(studio, linen, qa=qa((["phí ship"], "Dạ phí ship tùy tài khoản TikTok ạ, mẫu này nhẹ nha.")))
    ai = FakeAI()
    desk = desk_for(studio, ai=ai, pinned=linen["id"])
    entry = ask(desk, "phí ship bao nhiêu")
    assert entry["reply"] == SHIP_FEE_REPLY and entry["reason"] == "Phí ship: tùy tài khoản TikTok" and ai.calls == []


def test_with_the_ai_off_only_the_shipping_fee_question_is_answered(studio, two_products):
    from sarae_agent.studio.knowledge import SHIP_FEE_REPLY
    linen, _ = two_products
    ai = FakeAI(enabled=False)
    desk = desk_for(studio, ai=ai, pinned=linen["id"])
    for msg_id, text in (("m1", "giặt máy được ko"), ("m2", "kiểm hàng được không"), ("m3", "áo có túi không")):
        entry = ask(desk, text, msg_id=msg_id)                  # product Q&A, shop Q&A, nothing: all wait for the AI
        assert entry["stage"] == "skipped" and entry["reason"] == "AI đang tắt."
    entry = ask(desk, "phí ship bao nhiêu", msg_id="m4")
    assert entry["stage"] == "ready" and entry["reply"] == SHIP_FEE_REPLY and ai.calls == []


# --- AI context ----------------------------------------------------------------------------------
def test_product_qa_reaches_the_ai_without_free_shipping(studio):
    product = create_product(studio, "Set linen")
    update(studio, product, qa=qa((["chất"], "Dạ linen ạ."), (["combo"], "Combo 2 set 199k ạ.")))
    context = studio.product_context(product["id"])
    context["qa"].append({"keywords": ["ship"], "answer": "Freeship nha."})  # never given to the AI
    prompt = product_prompt_context(context)
    assert prompt["hoi_dap"] == [{"tu_khoa": ["chất"], "tra_loi": "Dạ linen ạ."},
                                 {"tu_khoa": ["combo"], "tra_loi": "Combo 2 set 199k ạ."}]
    assert "hoi_dap" not in product_brief(context, on_air_today=True)  # another product's answers stay out
    assert "hoi_dap" not in product_prompt_context(create_product(studio, "Áo trơn"))
    system, user = reply_prompt("chất gì", "", context)
    assert "PRODUCT.hoi_dap" in system and "khop = true" in system
    assert json.loads(user.removeprefix("DATA:\n"))["PRODUCT"]["hoi_dap"] == [
        {"tu_khoa": ["chất"], "tra_loi": "Dạ linen ạ.", "khop": True}, {"tu_khoa": ["combo"], "tra_loi": "Combo 2 set 199k ạ."}]


def gemini_ai(studio, answer, sent):
    """A StudioAI on Gemini whose requests are kept in ``sent`` (the DATA the AI read, parsed)."""
    def post(url, *, headers, body, timeout):
        sent.append(json.loads(body["contents"][0]["parts"][0]["text"].removeprefix("DATA:\n")))
        return {"candidates": [{"content": {"parts": [{"text": json.dumps(answer, ensure_ascii=False)}]}}],
                "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 1}}

    ai = StudioAI(studio, post=post, protect=lambda data: data[::-1], unprotect=lambda data: data[::-1])
    ai.configure({"provider": "gemini", "enabled": True})
    ai.set_key({"provider": "gemini", "api_key": "AIzaSyTESTKEY1234567890abcd"})
    return ai


def test_the_ai_sees_which_qa_the_comment_hits(studio, two_products):
    linen, thun = two_products
    save_shop_qa(studio, (["chất", "vải gì"], "Dạ chất vải ghi ở mô tả ạ."), (["kiểm hàng"], "Dạ được kiểm hàng ạ."),
                 (["phí ship"], "Dạ phí ship tùy tài khoản TikTok ạ."))
    sent = []
    ai = gemini_ai(studio, {"intent": "ASK_MATERIAL", "reply": "Dạ linen tưng ạ.", "needs_review": False, "reason": "qa"},
                   sent)
    others = [product_brief(studio.product_context(thun["id"]), on_air_today=True)]
    result = ai.reply({"comment": "Vải gì vậy shop, chất có nóng ko", "product_id": linen["id"]}, others=others)
    assert result["reply"] == "Dạ linen tưng ạ."
    data = sent[-1]
    # One keyword is enough ("chất" for the product; "vải gì" or "chất" for the shop); the rest stay unmarked.
    assert data["PRODUCT"]["hoi_dap"] == [{"tu_khoa": ["chất"], "tra_loi": "Dạ set linen chất linen tưng ạ.", "khop": True},
                                          {"tu_khoa": ["giặt máy"], "tra_loi": "Dạ giặt máy nhẹ ạ."}]
    assert [item.get("khop") for item in data["SHOP"]["hoi_dap"]] == [True, None, None]
    # The product not pinned: its Q&A never reaches the AI, even though "chất" is one of its keywords.
    assert "Dạ áo cotton 100% ạ." not in json.dumps(data, ensure_ascii=False) and data["MAU_KHAC"][0]["ten"] == "Áo thun"
    # A comment hitting nothing: no khop anywhere, the prompt reads as before.
    ai.reply({"comment": "áo có túi không", "product_id": linen["id"]})
    assert "khop" not in json.dumps(sent[-1]) and sent[-1]["PRODUCT"]["hoi_dap"] and sent[-1]["SHOP"]["hoi_dap"]
    # Nothing pinned: only the shop's Q&A, marked.
    ai.reply({"comment": "kiem hang dc ko"})
    assert sent[-1]["PRODUCT"] is None and [item.get("khop") for item in sent[-1]["SHOP"]["hoi_dap"]] == [None, True, None]


def test_a_price_written_in_the_product_qa_is_a_known_price(studio):
    product = create_product(studio, "Set linen", price_text="125.000₫")
    answer = {"intent": "ASK_PRICE", "reply": "Dạ combo 2 set 199k ạ. Mẫu kia 299k nha.", "needs_review": False,
              "reason": "giá"}

    def post(url, *, headers, body, timeout):
        return {"candidates": [{"content": {"parts": [{"text": json.dumps(answer, ensure_ascii=False)}]}}],
                "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 1}}

    ai = StudioAI(studio, post=post, protect=lambda data: data[::-1], unprotect=lambda data: data[::-1])
    ai.configure({"provider": "gemini", "enabled": True})
    ai.set_key({"provider": "gemini", "api_key": "AIzaSyTESTKEY1234567890abcd"})
    update(studio, product, qa=qa((["combo"], "Combo 2 set 199k ạ.")))
    result = ai.reply({"comment": "mua 2 set bn", "product_id": product["id"]})
    assert result["reply"] == "Dạ combo 2 set 199k ạ."  # 299k is in no data: dropped
