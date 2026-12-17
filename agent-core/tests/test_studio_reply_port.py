from sarae_agent.studio.knowledge import qa_match, tidy_reply


def test_qa_phrase_matches_reordered_words_with_small_gaps():
    qa = [{"keywords": ["phai màu"], "answer": "Giặt riêng nha."}]
    assert qa_match("Màu đen có phai ra màu trắng k ạ", qa) == qa[0]
    assert qa_match("màu có bị phai không", qa) == qa[0]
    assert qa_match("phai áo này khá đẹp màu", qa) is None


def test_accented_phai_is_not_fading():
    qa = [{"keywords": ["phai"], "answer": "Giặt riêng nha."}]
    assert qa_match("phải không ạ", qa) is None
    assert qa_match("phai khong", qa) == qa[0]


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
