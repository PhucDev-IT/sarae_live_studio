from sarae_agent.studio.knowledge import allowed_money, keyword_span, qa_match, tidy_reply


def test_qa_phrase_matches_reordered_words_with_small_gaps():
    qa = [{"keywords": ["phai màu"], "answer": "Giặt riêng nha."}]
    assert qa_match("Màu đen có phai ra màu trắng k ạ", qa) == qa[0]
    assert qa_match("màu có bị phai không", qa) == qa[0]
    assert qa_match("phai áo này khá đẹp màu", qa) is None


def test_accented_phai_is_not_fading():
    qa = [{"keywords": ["phai màu"], "answer": "Giặt riêng nha."}]
    assert qa_match("màu này phải không", qa) is None                 # typed with accents: "phải" is not "phai"
    assert qa_match("mau nay co phai khong", qa) == qa[0]             # typed without: either way


# --- review 17 Dec 2026 ----------------------------------------------------------------------------------------------
def test_an_unaccented_keyword_matches_the_folded_comment_as_on_dev():
    # dev 7f17c26 folded both sides: a shop's "doi" answered "Shop có đổi được không"; the port had lost it
    qa = [{"keywords": ["doi"], "answer": "Đổi trả 7 ngày ạ."}]
    assert qa_match("Shop có đổi được không", qa) == qa[0]
    assert qa_match("có doi dc ko", qa) == qa[0]
    assert keyword_span("Shop có đổi được không", "doi") == (2,)


def test_an_unaccented_phrase_must_come_in_order():
    qa = [{"keywords": ["phai mau"], "answer": "Không phai màu ạ."}]
    assert qa_match("màu này phải không", qa) is None                 # "mau ... phai": the other order
    assert qa_match("áo có bị phai màu không", qa) == qa[0]
    assert qa_match("Màu đen có phai ra màu trắng k ạ", qa) == qa[0]  # in order, one word between
    assert qa_match("phai áo này khá đẹp màu", qa) is None            # too far apart


def test_shop_history_claims_go_but_answers_about_what_the_shop_has_stay():
    for kept in ("Shop không có size XXL đâu ạ, mình lấy XL rồi lên đơn nha.",
                 "Mẫu này shop không có màu đỏ, mình đặt đơn màu đen nha.",
                 "Shop không có bán lẻ quần, chỉ đơn bộ thôi ạ.",
                 "Dạ shop chưa có size 3XL, mình xem đơn giá trong giỏ nha.",
                 "Shop không có đơn tối thiểu, mua 1 cái shop cũng gửi nha."):
        assert tidy_reply(kept, set()) == (kept, []), kept
    for claim in ("Chưa có ai mua mẫu này đâu ạ.", "Shop chưa có đơn nào nhưng hàng đẹp lắm ạ.",
                  "Mẫu này chưa có đánh giá nào ạ.", "Chưa có khách nào phàn nàn ạ."):
        assert tidy_reply(claim, set()) == ("", [claim]), claim


def test_only_uncertainty_about_the_shop_or_product_is_dropped():
    viewer = "Mình chưa rõ cân nặng thì cho shop xin số cân nha."
    assert tidy_reply(viewer, set()) == (viewer, [])
    for text in ("Mẫu này shop chưa nắm được ạ.", "Phần này shop chưa rõ ạ.", "Mẫu này chưa xác định chất vải ạ."):
        assert tidy_reply(text, set()) == ("", [text]), text


def test_tidy_keeps_ordinary_sentences():
    for kept in ("Mẫu này shop có màu trắng thôi ạ.", "Dạ quần ống loe mình mang ra tiệm sửa cắt gấu được nha.",
                 "Shop kiểm tra kỹ từng đơn trước khi gửi ạ.", "Mình chưa đặt thì bấm giỏ hàng chọn size nha.",
                 "Dạ, mình xem rõ dáng mặc trong video với hình ở giỏ hàng nha."):
        assert tidy_reply(kept, set()) == (kept, []), kept


def test_a_price_rounded_to_the_thousand_is_the_price_on_the_page():
    allowed = allowed_money({"gia_ban": 317250, "bien_the": [{"gia_ban": 1_250_400}]})
    assert tidy_reply("Màu đen size M giá 317k nha.", allowed)[1] == []
    assert tidy_reply("Màu đen size M giá 317.250đ nha.", allowed)[1] == []
    assert tidy_reply("Size L giá 1.250.000đ nha.", allowed)[1] == []
    assert tidy_reply("Màu đen size M giá 318k nha.", allowed)[1] == ["Màu đen size M giá 318k nha."]
    assert tidy_reply("Giá 300k nha.", allowed)[1] == ["Giá 300k nha."]


def test_unknown_claim_and_dependent_sentence_are_dropped():
    text = "Shop sẽ kiểm tra lại. Nên mình chờ nhé. Mẫu có màu đen."
    assert tidy_reply(text, set()) == ("Mẫu có màu đen.", ["Shop sẽ kiểm tra lại.", "Nên mình chờ nhé."])


def test_cart_redirect_does_not_admit_shop_history_claim():
    text = "Shop chưa có đơn hàng cụ thể, mình bấm giỏ xem áo nha."
    assert tidy_reply(text, set()) == ("", [text])
    assert tidy_reply("Phần này mình bấm giỏ xem chi tiết nha.", set())[0]


def test_uncertain_admissions_are_removed():
    for text in ("Shop chưa có thông tin này.", "Phần này chưa rõ nha.", "Shop chưa xác nhận."):
        assert tidy_reply(text, set()) == ("", [text])


def test_missing_item_length_redirects_to_cart():
    from sarae_agent.studio.ai import reply_prompt
    system, _ = reply_prompt("quần dài bn", "Lan", None)
    rule = system.split("7. Hỏi về một món")[1].split("8.")[0]
    assert "không có số đo đó thì mời mình bấm giỏ hàng" in rule
    assert "needs_review = true" not in rule
