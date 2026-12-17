"""Studio AI: facts, provider settings, protected keys, replies and scripts (fake providers, no network, no DPAPI)."""
from __future__ import annotations

import json

import pytest

from sarae_agent.studio.ai import StudioAI, redact
from sarae_agent.studio.service import StudioError, StudioService
from studio_helpers import create_product

KEY = "AIzaSyTESTKEY1234567890abcd"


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


class FakeProvider:
    def __init__(self, answer: dict | str | Exception):
        self.answer = answer
        self.calls = []

    def __call__(self, url, *, headers, body, timeout):
        self.calls.append({"url": url, "headers": headers, "body": body, "timeout": timeout})
        if isinstance(self.answer, Exception):
            raise self.answer
        text = self.answer if isinstance(self.answer, str) else json.dumps(self.answer, ensure_ascii=False)
        if "generativelanguage" in url:
            return {"candidates": [{"content": {"parts": [{"text": text}]}}],
                    "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 30}}
        return {"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": 100, "completion_tokens": 20}}


def ai_for(studio, answer, *, enabled=True, provider="gemini", key=True, **config):
    fake = FakeProvider(answer)
    ai = StudioAI(studio, post=fake, protect=lambda data: data[::-1], unprotect=lambda data: data[::-1])
    ai.configure({"provider": provider, "enabled": enabled, **config})
    if key and provider != "seller_brain":
        ai.set_key({"provider": provider, "api_key": KEY})
    return ai, fake


def error_code(operation) -> str:
    with pytest.raises(StudioError) as caught:
        operation()
    return caught.value.code


FACTS = {"sizes": [{"size": "m", "weight_min": 45, "weight_max": 55, "height_min": 150, "height_max": 165}],
         "colors": ["Trắng", "trắng", "Đen"], "material": " Linen   100% ", "shipping": "2-4 ngày",
         "notes": "", "extras": {"form": "rộng"}}


def test_product_facts_are_validated_normalized_and_kept_across_sync(studio):
    product = create_product(studio, "Áo linen", product_id=501)
    updated = studio.dispatch("studio.products.update", {"id": product["id"], "facts": FACTS})["product"]
    assert updated["facts"]["sizes"][0]["size"] == "M"
    assert updated["facts"]["colors"] == ["Trắng", "Đen"] and updated["facts"]["material"] == "Linen 100%"
    create_product(studio, "Áo linen mới", product_id=501)
    assert studio.dispatch("studio.products.list", {})["products"][0]["facts"] == updated["facts"]


@pytest.mark.parametrize("facts", [
    {"sizes": [{"size": "M", "weight_min": 60, "weight_max": 50}]}, {"sizes": [{"size": ""}]},
    {"sizes": [{"size": "M", "weight_min": 500}]}, {"colors": "đỏ"}, {"extras": {"Bad Key": "x"}},
    {"price": 1}, {"material": "x" * 201}, [],
])
def test_invalid_facts_are_rejected(studio, facts):
    product = create_product(studio)
    assert error_code(lambda: studio.dispatch("studio.products.update", {"id": product["id"], "facts": facts})) \
        == "VALIDATION_ERROR"
    assert studio.dispatch("studio.products.list", {})["products"][0]["facts"]["sizes"] == []


def test_config_defaults_switching_and_validation(studio):
    ai = StudioAI(studio, post=FakeProvider({}), protect=bytes, unprotect=bytes)
    assert ai.config()["config"]["provider"] == "gemini" and ai.config()["config"]["enabled"] is False
    config = ai.configure({"provider": "seller_brain"})["config"]
    assert config["model"] == "qwen3.5-9b-q4km" and config["base_url"] == "http://127.0.0.1:8830/v1"
    for bad in ({"base_url": "http://192.168.1.5:8830/v1"}, {"provider": "openai_compatible", "base_url": "http://api.x/v1"},
                {"provider": "gemini", "model": "../../files"}, {"provider": "nope"}, {"max_output_tokens": 10},
                {"temperature": 3}, {"enabled": "yes"}, {"api_key": KEY}):
        assert error_code(lambda: ai.configure(bad)) == "VALIDATION_ERROR"
    assert ai.config()["config"]["provider"] == "seller_brain"
    reopened = StudioAI(studio, post=FakeProvider({}), protect=bytes, unprotect=bytes)
    assert reopened.config()["config"] == config


def test_keys_are_protected_write_only_and_deletable(studio):
    ai, _ = ai_for(studio, {})
    path = studio.data_dir / "secrets" / "ai-gemini.dpapi.json"
    stored = path.read_text(encoding="utf-8")
    assert KEY not in stored and json.loads(stored)["last4"] == KEY[-4:]
    view = json.dumps(ai.config())
    assert KEY not in view and ai.config()["keys"]["gemini"] == {"saved": True, "last4": "abcd"}
    assert error_code(lambda: ai.set_key({"provider": "seller_brain", "api_key": KEY})) == "VALIDATION_ERROR"
    assert error_code(lambda: ai.set_key({"provider": "gemini", "api_key": "has space key"})) == "VALIDATION_ERROR"
    ai.delete_key({"provider": "gemini"})
    assert not path.exists()
    assert error_code(lambda: ai.reply({"comment": "giá sao shop"})) == "AI_KEY_MISSING"


def test_reply_uses_product_context_and_sanitizes_output(studio):
    product = create_product(studio, "Áo linen", product_id=601, price_text="389.000₫", origin_price_text="459.000₫",
                             stock_num=0)
    studio.dispatch("studio.products.update", {"id": product["id"], "description": "Áo linen form rộng",
                                               "facts": FACTS})
    ai, fake = ai_for(studio, {"intent": "ASK_SIZE", "reply": "  Bạn 50kg   mặc size M nha ", "needs_review": False,
                               "reason": "bảng size"})
    result = ai.reply({"comment": "50kg 1m6 mặc size gì", "product_id": product["id"], "username": "lan"})
    assert result["intent"] == "ASK_SIZE" and result["reply"] == "Bạn 50kg mặc size M nha"
    assert result["action_executed"] is False and result["usage"]["input_tokens"] == 120
    call = fake.calls[0]
    assert call["headers"] == {"x-goog-api-key": KEY} and "gemini-3.5-flash-lite" in call["url"]
    data = json.loads(call["body"]["contents"][0]["parts"][0]["text"].removeprefix("DATA:\n"))
    assert data["PRODUCT"]["gia_ban"] == "389.000đ" and data["PRODUCT"]["gia_goc"] == "459.000đ"
    assert data["PRODUCT"]["ton_kho"] == "hết hàng" and data["PRODUCT"]["thong_tin"]["sizes"][0]["size"] == "M"
    assert "image_url" not in json.dumps(data) and data["COMMENT"] == "50kg 1m6 mặc size gì"


def test_unknown_intent_becomes_other_and_empty_small_talk_needs_no_review(studio):
    # An unknown intent falls back to OTHER; an empty OTHER reply is "không cần trả lời", not work for the operator.
    ai, _ = ai_for(studio, '```json\n{"intent": "HACK", "reply": "", "needs_review": false, "reason": "x"}\n```')
    result = ai.reply({"comment": "xin chào"})
    assert result["intent"] == "OTHER" and result["needs_review"] is False and result["product_id"] is None
    ai, _ = ai_for(studio, {"intent": "GREETING", "reply": "", "needs_review": False, "reason": ""})
    assert ai.reply({"comment": "chào cả nhà"})["needs_review"] is False


@pytest.mark.parametrize("intent", ["ASK_PRICE", "ASK_SIZE", "ORDER", "COMPLAINT"])
def test_empty_reply_to_a_product_question_needs_review(studio, intent):
    ai, _ = ai_for(studio, {"intent": intent, "reply": "", "needs_review": False, "reason": "thiếu giá"})
    result = ai.reply({"comment": "áo này bn"})
    assert result["intent"] == intent and result["reply"] == "" and result["needs_review"] is True


def test_reply_requires_enabled_ai_and_valid_input(studio):
    ai, fake = ai_for(studio, {}, enabled=False)
    assert error_code(lambda: ai.reply({"comment": "giá"})) == "AI_DISABLED"
    ai.configure({"enabled": True})
    for bad in ({"comment": ""}, {"comment": "x" * 1001}, {"comment": "a", "extra": 1}):
        assert error_code(lambda: ai.reply(bad)) == "VALIDATION_ERROR"
    assert fake.calls == []


def test_seller_brain_uses_local_endpoint_schema_and_no_thinking(studio):
    ai, fake = ai_for(studio, {"intent": "GREETING", "reply": "Chào bạn", "needs_review": False, "reason": ""},
                      provider="seller_brain")
    ai.reply({"comment": "hello shop"})
    call = fake.calls[0]
    assert call["url"] == "http://127.0.0.1:8830/v1/chat/completions" and call["headers"] == {}
    assert call["body"]["chat_template_kwargs"] == {"enable_thinking": False}
    assert call["body"]["response_format"]["type"] == "json_schema"
    assert call["body"]["model"] == "qwen3.5-9b-q4km"


def test_openai_compatible_sends_bearer_key_to_https_endpoint(studio):
    ai, fake = ai_for(studio, {"intent": "GENERAL", "reply": "Dạ", "needs_review": False, "reason": ""},
                      provider="openai_compatible", model="gpt-test-mini", base_url="https://openrouter.ai/api/v1/")
    ai.reply({"comment": "shop ơi"})
    call = fake.calls[0]
    assert call["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert call["headers"] == {"Authorization": f"Bearer {KEY}"}
    assert call["body"]["response_format"] == {"type": "json_object"}


def test_provider_errors_are_redacted_and_counted(studio):
    ai, _ = ai_for(studio, RuntimeError(f"bad request for key {KEY} and sk-abcdef123456"))
    with pytest.raises(StudioError) as caught:
        ai.reply({"comment": "giá"})
    assert caught.value.code == "AI_PROVIDER_ERROR"
    assert KEY not in caught.value.message and "sk-abcdef123456" not in caught.value.message
    assert ai.config()["usage"]["errors"] == 1
    assert redact("AIzaSyAAAAAAAAAAAAAAAA", None) == "***"


@pytest.mark.parametrize("model", ["gpt-6-luna", "gpt-5-mini", "o3", "o4-mini"])
def test_official_openai_reasoning_models_use_supported_parameters(studio, model):
    ai, fake = ai_for(studio, {"intent": "GREETING", "reply": "Chào bạn", "needs_review": False, "reason": ""},
                      provider="openai_compatible", model=model)
    ai.reply({"comment": "hello"})
    body = fake.calls[0]["body"]
    assert body["max_completion_tokens"] == 300
    assert "max_tokens" not in body and "temperature" not in body
    assert body["response_format"] == {"type": "json_object"}


def test_official_openai_standard_model_keeps_temperature(studio):
    ai, fake = ai_for(studio, {"intent": "GREETING", "reply": "Chào bạn", "needs_review": False, "reason": ""},
                      provider="openai_compatible", model="gpt-4.1-mini", temperature=0.7)
    ai.reply({"comment": "hello"})
    assert fake.calls[0]["body"]["max_completion_tokens"] == 300
    assert fake.calls[0]["body"]["temperature"] == 0.7


def test_compatible_endpoint_keeps_its_token_and_temperature_contract(studio):
    ai, fake = ai_for(studio, {"intent": "GREETING", "reply": "Chào bạn", "needs_review": False, "reason": ""},
                      provider="openai_compatible", model="gpt-6-luna", base_url="https://gateway.example/v1")
    ai.reply({"comment": "hello"})
    body = fake.calls[0]["body"]
    assert body["max_tokens"] == 300 and body["temperature"] == 0.4
    assert "max_completion_tokens" not in body


@pytest.mark.parametrize("status,body", [
    (400, {"error": {"message": "Unsupported parameter for " + KEY, "param": "max_tokens", "code": "unsupported_parameter"}}),
    (422, {"error": "Invalid image"}), (400, []),
])
def test_http_bad_request_exposes_sanitized_provider_reason(monkeypatch, status, body):
    import httpx
    response = httpx.Response(status, json=body, request=httpx.Request("POST", "https://api.openai.com/v1/chat/completions"))
    class Client:
        def __init__(self, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def post(self, *args, **kwargs): return response
    monkeypatch.setattr(httpx, "Client", Client)
    with pytest.raises(StudioError) as caught:
        StudioAI._httpx_post("https://api.openai.com/v1/chat/completions", headers={"Authorization": "Bearer " + KEY}, body={}, timeout=1)
    assert caught.value.code == "AI_BAD_REQUEST"
    assert caught.value.details["status"] == status
    assert KEY not in caught.value.message and KEY not in json.dumps(caught.value.details)
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        assert caught.value.details["param"] == "max_tokens"
        assert "Unsupported parameter" in caught.value.message


def test_reply_prompt_sizes_by_weight_when_height_is_missing():
    from sarae_agent.studio.ai import reply_prompt
    system, _ = reply_prompt("50kg mặc size gì", "Lan", None)
    rule = system.split("5.")[1].split("6.")[0]
    # Weight alone is enough: no "need your height" and no operator review for it.
    assert "chỉ cho cân nặng" in rule and "không bắt hỏi chiều cao" in rule and "needs_review = false" in rule
    assert "ưu tiên cân nặng" in rule and "ngoài bảng size" in rule
    # Out of range: one short line, no "ngoài bảng size / không cam kết" tail; in range: "Mình 54kg mặc size M nha."
    # (the owner calls viewers "mình", never "bạn", 29 Nov)
    assert "Mẫu này có size đến 65kg thôi ạ." in rule and "KHÔNG thêm câu nào khác" in rule
    # owner 14 Dec 2026: "vừa" only answers a fit question
    assert "Mình 54kg mặc size M nha." in rule and "chỉ nói 'vừa' khi khách hỏi" in rule
    assert "vừa nha.'" not in rule


def test_reply_prompt_points_presenter_requests_to_the_video_and_the_cart():
    from sarae_agent.studio.ai import reply_prompt
    system, _ = reply_prompt("đứng xa xem quần đi", "Lan", None)
    rule = system.split("6c.")[1].split("7.")[0]
    # the recorded presenter cannot act: the owner's line, no promise, never "step back" to the viewer
    assert "video quay sẵn" in rule and "KHÔNG hứa làm" in rule and "giỏ hàng" in rule and "đứng xa" in rule
    # restored (review 17 Dec): asking to SEE the back / a close-up / a try-on names what was asked, then the pictures
    assert "mặt sau" in rule and "cận chất vải" in rule and "mặc thử" in rule and "nhắc đúng điều khách xin" in rule
    assert "độ dài" in rule and "needs_review = false" in rule and "needs_review = true" not in rule
    # "Lên mã 3 đi" asks for another product, not an action on air: the lineup answer (rule 11)
    assert "'lên mã 3 đi'" in rule and "quy tắc 11" in rule


def test_reply_prompt_carries_the_sources_missing_fact_order_and_keeps_review_for_delivery_and_presenters():
    from sarae_agent.studio.ai import reply_prompt
    system, _ = reply_prompt("có màu đen không", "Lan", None)
    missing = system.split("2. ")[1].split("2b.")[0]
    assert "mẫu này shop có màu trắng thôi ạ" in missing and "chưa nắm được" in missing
    assert missing.index("(1)") < missing.index("(2)") < missing.index("(3)") and "giỏ hàng" in missing.split("(3)")[1]
    assert "cắt gấu" in missing and "live nick khác" in missing and "không đẩy sang giỏ" in missing
    assert "KHÔNG thay quy tắc 10b và 12" in missing
    quality = system.split("2d.")[1].split("3.")[0]
    assert "Hỏi chất lượng" in quality and "không đẩy sang giỏ thay câu trả lời" in quality
    # nothing after the output instruction can override the numbered rules (10b / 12 still send to review)
    assert system.rstrip().endswith("reason (ngắn, nêu dữ kiện đã dùng hoặc còn thiếu).")
    assert "Quy tắc cập nhật" not in system
    assert "reply rỗng, needs_review = true, reason 'chưa có thời gian giao'" in system
    assert "needs_review = true, reason 'chưa có thông tin người mẫu" in system


def test_reply_prompt_length_rule_leaves_room_for_the_size_line_and_the_way_out():
    from sarae_agent.studio.ai import reply_prompt
    system, _ = reply_prompt("50kg mặc size gì", "Lan", None)
    rule = system.split("\n4. ")[1].split("4b.")[0]
    assert "tối đa 2 câu" in rule and "câu riêng" in rule
    assert "câu mẫu (cau_mau) của tư vấn size đọc nguyên văn, không tính vào giới hạn" in rule
    variants = system.split("4c.")[1].split("5.")[0]
    assert "'hết hàng'" in variants and "'shop hết rồi'" in variants and "317k" in variants



def test_a_weight_only_chart_hides_height_from_the_ai():
    from sarae_agent.studio.ai import product_prompt_context, reply_prompt
    product = {"name": "Set HELO", "price": 109000, "facts": {"colors": ["Xanh than"], "sizes": [
        {"size": "M", "weight_min": 40, "weight_max": 50, "height_min": None, "height_max": None, "note": ""},
        {"size": "L", "weight_min": 50, "weight_max": 58, "height_min": None, "height_max": None, "note": "form rộng"}]}}
    facts = product_prompt_context(product)["thong_tin"]
    assert facts["sizes"] == [{"size": "M", "weight_min": 40, "weight_max": 50},
                              {"size": "L", "weight_min": 50, "weight_max": 58, "note": "form rộng"}]
    assert facts["bang_size_chi_theo"] == ["cân nặng"] and facts["colors"] == ["Xanh than"]
    assert product["facts"]["sizes"][0]["height_min"] is None  # the stored product is untouched
    system, data = reply_prompt("1m60 48kg mặc size gì", "Lan", product)
    # a measurement the chart lacks (sarae-ai-live-studio): the weight answers, or the weight is asked; no remark on it
    assert "KHÔNG nhận xét số đo đó" in system and "chưa xác định" in system and "xin cân nặng" in system
    assert "height" not in data and "bang_size_chi_theo" in data
    # A chart with both measures keeps both; no chart leaves facts alone.
    both = {"sizes": [{"size": "M", "weight_min": 40, "weight_max": 50, "height_min": 150, "height_max": 160}]}
    assert product_prompt_context({"name": "x", "facts": both})["thong_tin"]["bang_size_chi_theo"] == ["cân nặng", "chiều cao"]
    assert product_prompt_context({"name": "x", "facts": {"colors": ["Đen"]}})["thong_tin"] == {"colors": ["Đen"]}


def test_reply_prompt_thanks_orders_and_never_promises_to_check_back():
    from sarae_agent.studio.ai import reply_prompt
    system, _ = reply_prompt("đã săn 109k", "Nguyễn Hà", None)
    assert "nói lịch sự rằng shop sẽ kiểm tra" not in system  # the old rule that produced the filler
    missing = system.split("2.")[1].split("2b.")[0]
    assert "giỏ hàng" in missing and "needs_review = false" in missing and "không hứa kiểm tra" in missing
    order = system.split("2b.")[1].split("3.")[0]
    assert "đã săn" in order and "đã đặt" in order and "cảm ơn" in order and "intent ORDER" in order
    assert "needs_review = false" in order and "không nhắc lại hay xác nhận giá" in order


def test_reply_prompt_reads_questions_without_question_marks():
    from sarae_agent.studio.ai import reply_prompt
    system, _ = reply_prompt("quần bo ống ạ", "Lan", None)
    rule = system.split("6b.")[1].split("7.")[0]
    assert "'quần bo ống ạ'" in rule and "phải trả lời" in rule and "needs_review = false" in rule


def test_reply_prompt_asks_back_on_ambiguous_questions_instead_of_guessing():
    from sarae_agent.studio.ai import reply_prompt
    system, data = reply_prompt("quần dài bn ạ", "Mẹ Cải Bắp", None)
    # A set sold only whole: "quần dài bn" is the trousers' length, answered at once. Sold separately too: the price
    # of the trousers alone, or ask back when it can still mean both.
    assert "'quần dài bn'" in system and "hỏi lại" in system and "giá cả set" in system
    rule = system.split("\n7. ")[1].split("\n8. ")[0]
    assert "chỉ bán cả set" in rule and "CHIỀU DÀI" in rule and "KHÔNG hỏi lại" in rule
    assert "Mình quần" in rule and "needs_review = false" in rule
    assert json.loads(data.removeprefix("DATA:\n"))["COMMENT"] == "quần dài bn ạ"


# --- shop knowledge, history, other products, light check ------------------------------------

def sent_data(fake, index=0) -> dict:
    """The DATA object the studio sent to the (fake) Gemini provider."""
    return json.loads(fake.calls[index]["body"]["contents"][0]["parts"][0]["text"].removeprefix("DATA:\n"))


SHOP = {"policies": {"shipping": "Giao 2-4 ngày, đơn từ 300k được gói quà", "inspection": "Được kiểm tra hàng trước khi nhận"},
        "qa": [{"keywords": ["kiểm hàng"], "answer": "Bạn được kiểm hàng trước khi nhận ạ."}]}


def test_shop_knowledge_is_saved_validated_and_reaches_the_prompt(studio):
    ai, fake = ai_for(studio, {"intent": "ASK_SHIPPING", "reply": "Đơn từ 300k shop gói quà ạ.", "needs_review": False,
                               "reason": "chính sách"})
    assert ai.shop() == {"policies": {"shipping": "", "returns": "", "inspection": "", "payment": "", "other": ""},
                         "qa": []}
    saved = ai.shop_save(SHOP)
    assert saved["policies"]["shipping"] == "Giao 2-4 ngày, đơn từ 300k được gói quà" and saved["policies"]["returns"] == ""
    assert ai.shop() == saved
    assert error_code(lambda: ai.shop({"x": 1})) == "VALIDATION_ERROR"
    assert error_code(lambda: ai.shop_save({"policies": {"warranty": "1 năm"}})) == "VALIDATION_ERROR"
    assert ai.shop() == saved  # a rejected save keeps the previous knowledge
    result = ai.reply({"comment": "ship sao shop"})
    shop = sent_data(fake)["SHOP"]
    assert shop["chinh_sach"] == {"giao hàng, phí ship": "Giao 2-4 ngày, đơn từ 300k được gói quà",
                                  "kiểm hàng khi nhận": "Được kiểm tra hàng trước khi nhận"}
    assert shop["hoi_dap"] == [{"tu_khoa": ["kiểm hàng"], "tra_loi": "Bạn được kiểm hàng trước khi nhận ạ."}]
    # 300k is in the shop's own words, so the reply quoting it is kept.
    assert result["reply"] == "Đơn từ 300k shop gói quà ạ." and result["needs_review"] is False


def test_free_shipping_is_never_saved_told_to_the_ai_or_said(studio):
    """PM 9 Dec 2026: the shop never promises free shipping; the fee depends on each viewer's TikTok account."""
    ai, fake = ai_for(studio, {"intent": "ASK_SHIPPING", "reply": "Shop freeship toàn quốc ạ. Giao 2-4 ngày nha.",
                               "needs_review": False, "reason": "chính sách"})
    with pytest.raises(StudioError) as caught:
        ai.shop_save({"policies": {"shipping": "Miễn phí vận chuyển. Giao 2-4 ngày"}})
    assert "Chính sách giao hàng, phí ship" in caught.value.message and "tùy tài khoản TikTok" in caught.value.message
    assert error_code(lambda: ai.shop_save({"qa": [{"keywords": ["ship"], "answer": "Shop bao ship ạ"}]})) \
        == "VALIDATION_ERROR"
    saved = ai.shop_save({"policies": {"shipping": "Phí ship thì tùy tài khoản TikTok của mỗi người, có tài khoản được "
                                                   "TikTok hỗ trợ phí ship. Giao 2-4 ngày"}})
    assert "TikTok hỗ trợ phí ship" in saved["policies"]["shipping"]
    # A shop saved before the rule: the promise is not given to the AI, and a reply saying it loses that sentence.
    from sarae_agent.studio.knowledge import SETTING_KEY as SHOP_KEY
    studio.set_setting(SHOP_KEY, {"policies": {"shipping": "Freeship toàn quốc. Giao 2-4 ngày"},
                                  "qa": [{"keywords": ["ship"], "answer": "Miễn phí ship ạ"}]})
    result = ai.reply({"comment": "ship sao shop"})
    shop = sent_data(fake)["SHOP"]
    assert shop["chinh_sach"] == {"giao hàng, phí ship": "Giao 2-4 ngày"} and shop["hoi_dap"] is None
    assert result["reply"] == "Giao 2-4 ngày nha." and "freeship" in result["reason"]


def test_empty_shop_and_no_history_leave_the_prompt_keys_out(studio):
    ai, fake = ai_for(studio, {"intent": "GREETING", "reply": "Chào bạn", "needs_review": False, "reason": ""})
    ai.reply({"comment": "hello"})
    data = sent_data(fake)
    assert "SHOP" not in data and "LICH_SU" not in data and "MAU_KHAC" not in data
    ai.shop_save({"policies": {"payment": "   "}, "qa": []})  # blank text is no knowledge
    ai.reply({"comment": "hello"})
    assert "SHOP" not in sent_data(fake, 1)


def test_history_and_other_products_reach_the_prompt(studio):
    from sarae_agent.studio.ai import product_brief
    ai, fake = ai_for(studio, {"intent": "ASK_SIZE", "reply": "Bạn 50kg mặc size M nha.", "needs_review": False,
                               "reason": "lịch sử"})
    history = [{"khach": "áo trắng còn không", "shop": "Còn bạn nha", "cung_mau_dang_live": True},
               {"khach": "mình 50kg", "shop": None, "cung_mau_dang_live": True}]
    others = [product_brief({"name": "Váy hoa", "price": 259000, "stock_num": 3, "facts": {"colors": ["Đỏ"]}},
                            on_air_today=False)]
    ai.reply({"comment": "vậy lấy size nào"}, history=history, others=others)
    data = sent_data(fake)
    assert data["LICH_SU"] == history and data["MAU_KHAC"] == others
    assert data["COMMENT"] == "vậy lấy size nào"
    system = fake.calls[0]["body"]["systemInstruction"]["parts"][0]["text"]
    assert "9. LICH_SU" in system and "10. SHOP.chinh_sach" in system and "11." in system and "MAU_KHAC" in system


def test_reply_prompt_keeps_shop_history_and_others_as_data_keys():
    from sarae_agent.studio.ai import reply_prompt
    _, data = reply_prompt("ship sao", "Lan", None, shop={"chinh_sach": {"thanh toán": "COD"}, "hoi_dap": None},
                           history=[{"khach": "a", "shop": "b", "cung_mau_dang_live": True}],
                           others=[{"ten": "Váy", "gia_ban": "259.000đ"}])
    data = json.loads(data.removeprefix("DATA:\n"))
    assert data["SHOP"]["chinh_sach"] == {"thanh toán": "COD"} and data["LICH_SU"][0]["khach"] == "a"
    assert data["MAU_KHAC"][0]["ten"] == "Váy"


def test_product_brief_shape():
    from sarae_agent.studio.ai import product_brief
    product = {"name": "Set HELO", "price": 109000, "origin_price": 159000, "stock_num": 0, "category": "Đồ bộ",
               "description": "Mô tả dài không đưa vào bản tóm tắt", "facts": {"colors": ["Xanh than", "Be"], "sizes": [
                   {"size": "M", "weight_min": 40, "weight_max": 50, "height_min": None, "height_max": None, "note": ""},
                   {"size": "L", "weight_min": 50, "weight_max": 58, "height_min": None, "height_max": None, "note": ""}]}}
    assert product_brief(product, on_air_today=True) == {
        "ten": "Set HELO", "gia_ban": "109.000đ", "ton_kho": "hết hàng", "mau": ["Xanh than", "Be"], "size": ["M", "L"],
        "co_trong_buoi_live_hom_nay": True}
    bare = product_brief({"name": "Áo", "price": None, "stock_num": None, "facts": {}}, on_air_today=False)
    assert bare == {"ten": "Áo", "gia_ban": None, "ton_kho": None, "mau": None, "size": None,
                    "co_trong_buoi_live_hom_nay": False}
    assert product_brief({"name": "Quần", "price": 99000, "stock_num": 4, "facts": None},
                         on_air_today=False)["ton_kho"] == "còn hàng"


def test_reply_drops_a_sentence_with_a_price_the_product_does_not_have(studio):
    product = create_product(studio, "Áo linen", product_id=701, price_text="389.000₫")
    studio.dispatch("studio.products.update", {"id": product["id"], "facts": FACTS})
    ai, _ = ai_for(studio, {"intent": "ASK_PRICE", "reply": "Áo giá 99k ạ. Size M hợp 50kg.", "needs_review": False,
                            "reason": "bảng size"})
    result = ai.reply({"comment": "giá sao 50kg mặc size gì", "product_id": product["id"]})
    assert result["reply"] == "Size M hợp 50kg." and result["needs_review"] is False
    assert result["reason"].startswith("bảng size · ") and "Áo giá 99k ạ." in result["reason"]


def test_reply_keeps_the_real_price_in_any_spelling(studio):
    product = create_product(studio, "Áo linen", product_id=702, price_text="389.000₫")
    ai, _ = ai_for(studio, {"intent": "ASK_PRICE", "reply": "Áo giá 389k ạ. Tức 389.000đ nha.", "needs_review": False,
                            "reason": "giá"})
    result = ai.reply({"comment": "giá sao", "product_id": product["id"]})
    assert result["reply"] == "Áo giá 389k ạ. Tức 389.000đ nha." and result["reason"] == "giá"


def test_reply_allows_prices_of_other_products(studio):
    from sarae_agent.studio.ai import product_brief
    ai, _ = ai_for(studio, {"intent": "GENERAL", "reply": "Váy hoa giá 259k ạ. Hôm nay shop LIVE mẫu khác nha.",
                            "needs_review": False, "reason": ""})
    others = [product_brief({"name": "Váy hoa", "price": 259000, "stock_num": 3, "facts": {}}, on_air_today=False)]
    assert ai.reply({"comment": "váy hoa bn"}, others=others)["reply"].startswith("Váy hoa giá 259k ạ.")
    assert ai.reply({"comment": "váy hoa bn"})["reply"] == "Hôm nay shop LIVE mẫu khác nha."


def test_reply_that_only_promises_to_check_back_goes_to_review(studio):
    ai, _ = ai_for(studio, {"intent": "ASK_STOCK", "reply": "Shop sẽ kiểm tra và phản hồi ngay ạ", "needs_review": False,
                            "reason": ""})
    result = ai.reply({"comment": "còn size L không"})
    assert result["reply"] == "" and result["needs_review"] is True
    assert result["reason"] == "Đã bỏ câu không có trong dữ liệu: Shop sẽ kiểm tra và phản hồi ngay ạ"
    # Even small talk that was emptied by the check goes to the operator: the model meant to say something.
    ai, _ = ai_for(studio, {"intent": "OTHER", "reply": "Shop báo lại sau nha.", "needs_review": False, "reason": ""})
    assert ai.reply({"comment": "ok shop"})["needs_review"] is True


def test_reply_prompt_reads_when_will_it_arrive_and_when_will_it_ship():
    from sarae_agent.studio.ai import reply_prompt
    system, _ = reply_prompt("Đặt nào có ạ", "", None)
    # "nào có" is "when will I get it", not "which size is left".
    assert "10b." in system and "'đặt nào có'" in system and "BAO GIỜ CÓ HÀNG" in system
    assert "'đặt miền nam/hà nội/sài gòn nào có'" in system
    # "nay đặt mai có đi hàng không" is about when the parcel leaves: answer that, never promise a day without data.
    assert "10c." in system and "'nay đặt mai có đi hàng không'" in system and "KHÔNG hứa ngày gửi cụ thể" in system


def test_smart_size_gives_the_ai_the_computed_size_and_the_seller_the_reason(studio):
    from test_studio_sizing import CHART
    product = create_product(studio, "Set nỉ", product_id=801)
    studio.dispatch("studio.products.update", {"id": product["id"], "facts": {"sizes": CHART}})
    ai, fake = ai_for(studio, {"intent": "ASK_SIZE", "reply": "Mình 49kg mặc size M nha.", "needs_review": False,
                               "reason": "bảng size"})
    result = ai.reply({"comment": "m52-49kg mặc size gì", "product_id": product["id"]}, smart_size=True)
    prompt = json.dumps(fake.calls[-1]["body"], ensure_ascii=False)
    assert "TU_VAN_SIZE" in prompt and "5b." in prompt
    # The seller's note never reaches the AI, so it can never be said on air.
    assert "thấp hơn M 9cm" not in prompt
    assert result["reason"] == "Size: M · 49kg thuộc M · cao 1m52 thấp hơn M 9cm · bảng size"
    # Switched off: the AI works from the chart alone, as before.
    result = ai.reply({"comment": "m52-49kg mặc size gì", "product_id": product["id"]})
    assert "TU_VAN_SIZE" not in json.dumps(fake.calls[-1]["body"], ensure_ascii=False).split("DATA:")[-1]
    assert result["reason"] == "bảng size"


def test_reply_drops_the_ai_opening_on_the_viewers_own_name(studio):
    # live 11 Dec 2026: "@Trần Phương Phương ơi, ..." (TikTok adds "@name", the voice calls the name itself)
    ai, _ = ai_for(studio, {"intent": "ASK_COLOR", "reply": "Phương ơi, mẫu này shop có màu trắng thôi ạ.",
                            "needs_review": False, "reason": ""})
    result = ai.reply({"comment": "có màu đen không", "username": "Trần Phương"})
    assert result["reply"] == "Mẫu này shop có màu trắng thôi ạ."
