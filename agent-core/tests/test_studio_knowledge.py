"""Shop knowledge: validation, Q&A keyword hits (marked for the AI), money parsing and the light check on AI replies."""
from __future__ import annotations

import pytest

from sarae_agent.studio.knowledge import (DEFAULT, MAX_ANSWER, MAX_KEYWORDS, MAX_POLICY, MAX_QA, POLICY_FIELDS,
                                          allowed_money, fold, load_shop, money_values, qa_hits,
                                          qa_prompt_context,
                                          shop_prompt_context, tidy_reply, validate_shop)
from sarae_agent.studio.models import StudioError

EMPTY_POLICIES = {field: "" for field in POLICY_FIELDS}


def error_of(params) -> StudioError:
    with pytest.raises(StudioError) as caught:
        validate_shop(params)
    assert caught.value.code == "VALIDATION_ERROR"
    return caught.value


def test_fold_lowercases_strips_accents_and_punctuation():
    assert fold("Kiểm hàng được ko?") == "kiem hang duoc ko"
    assert fold("  ĐỔI   trả!!  ") == "doi tra"
    assert fold("???") == ""


# --- validate_shop ---------------------------------------------------------------------------

def test_validate_shop_defaults():
    assert validate_shop({}) == {"policies": EMPTY_POLICIES, "qa": []}
    assert validate_shop({"policies": {}, "qa": []}) == {"policies": EMPTY_POLICIES, "qa": []}
    assert validate_shop(DEFAULT) == {"policies": EMPTY_POLICIES, "qa": []}


def test_validate_shop_trims_whitespace():
    shop = validate_shop({"policies": {"shipping": "  Giao   2-4\nngày  ", "payment": "   "},
                          "qa": [{"keywords": ["  kiểm   hàng "], "answer": "  Được   kiểm\thàng ạ. "}]})
    assert shop["policies"] == {**EMPTY_POLICIES, "shipping": "Giao 2-4 ngày"}
    assert shop["qa"] == [{"keywords": ["kiểm hàng"], "answer": "Được kiểm hàng ạ."}]


def test_validate_shop_removes_duplicate_keywords_ignoring_accents_and_case():
    shop = validate_shop({"qa": [{"keywords": ["Kiểm hàng", "kiem hang", "KIỂM  HÀNG", "đồng kiểm", "dong kiem?"],
                                  "answer": "Có ạ"}]})
    assert shop["qa"][0]["keywords"] == ["Kiểm hàng", "đồng kiểm"]


def test_validate_shop_accepts_the_limits():
    shop = validate_shop({"policies": {field: "x" * MAX_POLICY for field in POLICY_FIELDS},
                          "qa": [{"keywords": [f"k{n}" for n in range(MAX_KEYWORDS)], "answer": "a" * MAX_ANSWER}] * MAX_QA})
    assert len(shop["qa"]) == MAX_QA and len(shop["qa"][0]["keywords"]) == MAX_KEYWORDS
    assert validate_shop({"qa": [{"keywords": ["x" * 40], "answer": "ok"}]})["qa"][0]["keywords"] == ["x" * 40]


@pytest.mark.parametrize("params,field", [
    (None, None), ([], None), ({"extra": 1}, None), ({"policies": {}, "qa": [], "x": 1}, None),
    ({"policies": {"warranty": "1 năm"}}, "policies"), ({"policies": "giao nhanh"}, "policies"),
    ({"policies": {"shipping": "x" * (MAX_POLICY + 1)}}, "policies.shipping"),
    ({"policies": {"returns": 7}}, "policies.returns"), ({"policies": {"other": "a\x00b"}}, "policies.other"),
    ({"qa": {}}, "qa"), ({"qa": [{"keywords": ["a"], "answer": "b"}] * (MAX_QA + 1)}, "qa"),
    ({"qa": ["kiểm hàng"]}, "qa"), ({"qa": [{"keywords": ["a"], "answer": "b", "id": 1}]}, "qa"),
    ({"qa": [{"keywords": [], "answer": "b"}]}, "qa"), ({"qa": [{"keywords": "ship", "answer": "b"}]}, "qa"),
    ({"qa": [{"keywords": [f"k{n}" for n in range(MAX_KEYWORDS + 1)], "answer": "b"}]}, "qa"),
    ({"qa": [{"keywords": ["???"], "answer": "b"}]}, "qa"), ({"qa": [{"keywords": ["x" * 41], "answer": "b"}]}, "qa"),
    ({"qa": [{"keywords": [1], "answer": "b"}]}, "qa"), ({"qa": [{"keywords": ["a"]}]}, "qa"),
    ({"qa": [{"keywords": ["a"], "answer": "   "}]}, "qa"), ({"qa": [{"keywords": ["a"], "answer": "b" * (MAX_ANSWER + 1)}]}, "qa"),
    ({"qa": [{"keywords": ["a"], "answer": "b\x00"}]}, "qa"),
])
def test_validate_shop_rejects_bad_input(params, field):
    error = error_of(params)
    if field is not None:
        assert error.details["field"] == field


def test_validate_shop_reports_the_bad_qa_index():
    error = error_of({"qa": [{"keywords": ["ship"], "answer": "ok"}, {"keywords": [], "answer": "ok"}]})
    assert error.details == {"field": "qa", "index": 1} and "Câu Q&A 2" in error.message


class FakeSettings:
    def __init__(self, value):
        self.value = value

    def get_setting(self, key, default):
        assert key == "shop"
        return dict(default) if self.value is None else self.value


def test_load_shop_falls_back_to_defaults_on_missing_or_broken_settings():
    assert load_shop(FakeSettings(None)) == {"policies": EMPTY_POLICIES, "qa": []}
    assert load_shop(FakeSettings({"policies": {"warranty": "x"}})) == {"policies": EMPTY_POLICIES, "qa": []}
    stored = {"policies": {"payment": "COD"}, "qa": []}
    assert load_shop(FakeSettings(stored))["policies"]["payment"] == "COD"


def test_shop_prompt_context_uses_labels_and_skips_empty_parts():
    assert shop_prompt_context({"policies": EMPTY_POLICIES, "qa": []}) is None
    context = shop_prompt_context({"policies": {**EMPTY_POLICIES, "returns": "Đổi trong 3 ngày"}, "qa": []})
    assert context == {"chinh_sach": {"đổi trả": "Đổi trong 3 ngày"}, "hoi_dap": None}
    context = shop_prompt_context({"policies": EMPTY_POLICIES, "qa": [{"keywords": ["ship"], "answer": "2-4 ngày"}]})
    assert context == {"chinh_sach": None, "hoi_dap": [{"tu_khoa": ["ship"], "tra_loi": "2-4 ngày"}]}


# --- qa_hits ---------------------------------------------------------------------------------

QA = [{"keywords": ["kiểm hàng"], "answer": "Bạn được kiểm hàng trước khi nhận ạ."},
      {"keywords": ["đổi", "size"], "answer": "Shop đổi size trong 3 ngày ạ."},
      {"keywords": ["ship", "cod"], "answer": "Shop ship COD toàn quốc ạ."},
      {"keywords": ["phải không", "màu gì"], "answer": "Có nâu và đỏ đô ạ."}]


def answers(comment, qa=QA):
    return [item["answer"] for item in qa_hits(comment, qa)]


@pytest.mark.parametrize("comment,expected", [
    ("Kiểm hàng được không shop?", [0]),
    ("kiem hang dc ko", [0]),
    ("KIỂM HÀNG ko", [0]),
    ("đổi màu được không", [1]),            # ONE keyword is enough: keywords are alternative ways to ask
    ("size M còn không", [1]),
    ("ship tỉnh không", [2]),
    ("có COD ko", [2]),
    ("MAU GI vay shop", [3]),               # accents and case ignored
    ("đổi size rồi kiểm hàng được không", [0, 1]),  # several entries, all hit, in their saved order
    # No word limit any more: the AI decides whether a long comment is that question.
    ("shop ơi cho mình hỏi là nếu nhận hàng rồi mà muốn kiểm hàng thì có được không ạ, mình ở xa", [0]),
    # keyword_span (0.4.4, owner 18 Dec 2026): up to two words may come between the keyword's words
    ("kiểm tra hàng được không", [0]),
    ("cho kiểm hết hàng ko", [0]),
])
def test_qa_hits_takes_any_one_keyword(comment, expected):
    assert answers(comment) == [QA[index]["answer"] for index in expected]


@pytest.mark.parametrize("comment", [
    "kiểmhàng",           # keywords are whole phrases
    "shipping",           # "ship" is not inside "shipping"
    "đổii màu",           # nor "đổi" inside "đổii"
    "kiểm xong rồi mới nhận hàng",  # too far apart
    "phải khônggg",       # "phải không" never ends inside a longer word
    "phaiii không",       # nor starts inside one
    "", "???",
])
def test_qa_hits_needs_whole_phrases(comment):
    assert qa_hits(comment, QA) == []


SET_QA = [{"keywords": ["váy ngắn không"], "answer": "váy"}, {"keywords": ["còn hàng"], "answer": "còn"},
          {"keywords": ["màu đen"], "answer": "đen"}, {"keywords": ["kiem hang"], "answer": "kiểm"}]


@pytest.mark.parametrize("comment,expected", [
    ("váy này có ngắn không shop", ["váy"]),     # words in between, as viewers write
    ("còn mẫu này hàng không", ["còn"]),
    ("vay ngan khong", ["váy"]),                  # typed without accents: matches either way
    ("sao vậy shop ngắn không", []),              # typed with accents: "vậy" is not "váy"
    ("bao giờ đến màu nào", []),                  # nor "đến" "đen"
    ("Shop cho kiểm hàng không", ["kiểm"]),       # a keyword saved without accents matches accent-folded
])
def test_qa_hits_matches_as_the_old_app(comment, expected):
    assert answers(comment, SET_QA) == expected


def test_qa_hits_returns_the_saved_entries_and_handles_no_qa():
    assert qa_hits("kiểm hàng", []) == []
    assert qa_hits("kiểm hàng ok", QA)[0] is QA[0]


def test_qa_prompt_context_marks_only_hits_and_never_free_shipping():
    qa = QA + [{"keywords": ["phí vận chuyển"], "answer": "Shop freeship toàn quốc ạ."}]
    assert all("khop" not in item for item in qa_prompt_context(qa))          # no comment: as before
    assert all("khop" not in item for item in qa_prompt_context(qa, "áo đẹp quá"))
    context = qa_prompt_context(qa, "màu gì, phí vận chuyển bao nhiêu")
    assert [item.get("khop") for item in context] == [None, None, None, True]  # the free-shipping one is never there
    assert context[3] == {"tu_khoa": ["phải không", "màu gì"], "tra_loi": "Có nâu và đỏ đô ạ.", "khop": True}
    shop = shop_prompt_context({"policies": EMPTY_POLICIES, "qa": QA}, "kiem hang dc k")
    assert [item.get("khop") for item in shop["hoi_dap"]] == [True, None, None, None]


# --- money -----------------------------------------------------------------------------------

@pytest.mark.parametrize("text,values", [
    ("109k", {109000}), ("109K", {109000}), ("109.000đ", {109000}), ("109.000 ₫", {109000}), ("109,000đ", {109000}),
    ("109 nghìn", {109000}), ("109 ngàn", {109000}), ("109.000 VNĐ", {109000}), ("109000 đồng", {109000}),
    ("2tr", {2000000}), ("1.200.000đ", {1200000}), ("Áo 99k, quần 109.000đ", {99000, 109000}),
    ("50kg", set()), ("1m6", set()), ("1m60 48kg", set()), ("size M 45-55kg", set()), ("Còn 5 đôi", set()),
    ("giao 2-4 ngày", set()), ("giảm 50đ", set()), ("", set()),
])
def test_money_values(text, values):
    assert money_values(text) == values


def test_allowed_money_collects_numbers_and_amounts_in_text():
    allowed = allowed_money({"gia_ban": "389.000đ", "gia_goc": None, "ton_kho": "còn 4"}, None,
                            {"chinh_sach": {"giao hàng": "Freeship đơn từ 300k"}}, [{"gia_ban": "259.000đ"}], 109000, True)
    assert {389000, 300000, 259000, 109000} <= allowed
    assert 1 not in allowed  # booleans are not money
    assert allowed_money(None) == set()


# --- tidy_reply ------------------------------------------------------------------------------

def test_tidy_drops_an_unknown_price_and_keeps_the_rest():
    assert tidy_reply("Áo giá 99k ạ. Size M hợp 50kg.", {389000}) == ("Size M hợp 50kg.", ["Áo giá 99k ạ."])


@pytest.mark.parametrize("reply", ["Áo giá 109.000đ ạ.", "Áo giá 109k ạ!", "Áo 109 nghìn nha", "Giá 109.000 ₫ bạn nhé."])
def test_tidy_keeps_a_known_price_in_any_spelling(reply):
    assert tidy_reply(reply, {109000}) == (reply, [])


@pytest.mark.parametrize("reply", [
    "Shop sẽ kiểm tra và phản hồi ngay ạ", "Shop sẽ kiểm tra lại cho bạn nha.", "Em xin phép kiểm tra rồi báo bạn.",
    "Shop báo lại sau nha.", "Shop phản hồi bạn sớm nhé.", "Bạn chờ shop kiểm tra đơn nha.",
    "Shop check lại rồi báo bạn ạ.",
])
def test_tidy_drops_promises_to_check_back(reply):
    assert tidy_reply(reply, set()) == ("", [reply])


@pytest.mark.parametrize("reply", [
    "Bạn được kiểm tra hàng trước khi nhận ạ.", "Shop cho kiểm tra hàng trước khi nhận ạ.",
    "Bạn được đồng kiểm khi nhận hàng ạ.", "Size M hợp 45-55kg, cao 1m6 mặc vừa ạ.",
])
def test_tidy_keeps_legit_sentences(reply):
    assert tidy_reply(reply, set()) == (reply, [])


def test_tidy_mixed_reply_and_edge_cases():
    reply = "Bạn được kiểm tra hàng trước khi nhận ạ. Shop sẽ kiểm tra và phản hồi ngay ạ. Áo giá 109k nha."
    assert tidy_reply(reply, {109000}) == ("Bạn được kiểm tra hàng trước khi nhận ạ. Áo giá 109k nha.",
                                           ["Shop sẽ kiểm tra và phản hồi ngay ạ."])
    assert tidy_reply("", set()) == ("", [])
    # A decimal point inside a price does not split the sentence.
    assert tidy_reply("Áo giá 109.000đ. Size M hợp 50kg.", {109000}) == ("Áo giá 109.000đ. Size M hợp 50kg.", [])


@pytest.mark.parametrize("text,values", [("1,5tr", {1500000}), ("1.5tr", {1500000}), ("2,5k", {2500}),
                                         ("11.5tr", {11500000}), ("Áo giá 1,5 triệu", {1500000})])
def test_money_values_reads_decimal_amounts(text, values):
    assert money_values(text) == values


@pytest.mark.parametrize("reply", [
    "Shop kiểm tra kỹ từng đơn trước khi gửi ạ.", "Nhận hàng mình kiểm tra thoải mái nha.",
    "Bạn sẽ được kiểm tra hàng khi nhận ạ.", "Khi nhận bạn sẽ kiểm tra hàng rồi mới thanh toán nha.",
    "Mình sẽ kiểm tra hàng trước khi trả tiền nha.",
])
def test_tidy_keeps_inspection_policies(reply):
    assert tidy_reply(reply, set()) == (reply, [])


def test_tidy_keeps_a_decimal_price_from_the_data():
    assert tidy_reply("Áo giá 1,5tr ạ.", {1500000}) == ("Áo giá 1,5tr ạ.", [])


@pytest.mark.parametrize("text,values", [("99 cá", {99000}), ("109ca", {109000}), ("Ca này 2 người", set())])
def test_money_values_reads_the_sellers_word_for_thousand(text, values):
    assert money_values(text) == values


# --- free shipping (PM 9 Dec 2026) -------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["Shop freeship toàn quốc nha", "Miễn phí vận chuyển.", "giao hàng miễn phí", "free ship",
                                  "shop bao ship", "ship 0đ nha", "Shop hỗ trợ phí ship", "shop chịu phí ship luôn"])
def test_free_shipping_claims_are_found(text):
    from sarae_agent.studio.knowledge import free_shipping_claim
    assert free_shipping_claim(text)


@pytest.mark.parametrize("text", ["Phí ship thì tùy tài khoản TikTok của mỗi người nha, có tài khoản được TikTok hỗ trợ "
                                  "phí ship.", "shop báo phí ship khi chốt đơn", "Miền Bắc khoảng hai ngày nhận hàng",
                                  "size FS mặc vừa", "free size nha"])
def test_the_tiktok_account_line_and_other_texts_are_no_claim(text):
    from sarae_agent.studio.knowledge import free_shipping_claim
    assert free_shipping_claim(text) is None


@pytest.mark.parametrize("text, asks", [
    ("có freeship không shop", True), ("free ship ko", True), ("fs k shop", True), ("phí ship bao nhiêu", True),
    ("ship bao nhiêu tiền", True), ("có bao ship không", True), ("mã freeship đâu", True),
    ("chính sách vận chuyển sao", True), ("ship mất phí không", True), ("đơn bao nhiêu thì được freeship", True),
    ("ship mấy ngày", False), ("bao lâu nhận được hàng", False), ("áo bao nhiêu, freeship ko", False),
    ("freeship k shop 52kg mặc size gì", False), ("size M còn không", False)])
def test_shipping_fee_questions(text, asks):
    from sarae_agent.studio.knowledge import shipping_fee_question
    assert shipping_fee_question(text) is asks


def test_tidy_drops_a_free_shipping_promise():
    assert tidy_reply("Shop freeship toàn quốc ạ. Giao 2-4 ngày nha.", set()) == (
        "Giao 2-4 ngày nha.", ["Shop freeship toàn quốc ạ."])
