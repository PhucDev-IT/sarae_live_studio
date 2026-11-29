from sarae_agent.studio.viewer_name import keep_oi, soft_answer, speakable_name


def test_only_a_name_a_seller_would_say():
    called = {"Ngọc": "Ngọc", "Thu Hà": "Thu Hà", "lan": "Lan", "🌸Hoa🌸": "Hoa", "Phương.Linh": "Phương Linh",
              "Trần Thị Thu Hà": "Thu Hà", "Nguyễn Phúc": "Phúc", "Lê Na": "Na", "Hoàng Anh": "Hoàng Anh",
              "Nguyễn Anh": "Nguyễn Anh", "Mai Anh": "Mai Anh", "Hoa (Sài Gòn)": "Hoa"}
    for raw, name in called.items():
        assert speakable_name(raw) == name, raw
    for odd in ("xX_Killer_Xx", "béo 99", "user12345", "ミク", "bạn", "Shop Hoa", "KiLLer", "", None):
        assert speakable_name(odd) is None, odd


def test_the_soft_form_opens_on_a_lone_da_and_says_the_name_where_the_voice_comes_down():
    assert soft_answer("Mẫu này shop có màu trắng thôi ạ.", "Phúc") == "Dạ, mẫu này shop có màu trắng thôi Phúc ạ."
    assert soft_answer("Dạ mình 54kg mặc size M vừa nha.", "Lan") == "Dạ, mình 54kg mặc size M vừa nha Lan."
    assert soft_answer("Mình cao bao nhiêu vậy?", "Hà") == "Dạ, mình cao bao nhiêu vậy Hà?"
    assert soft_answer("Đà Nẵng mình khoảng 2 ngày. Giá 179k ạ.", "Phương") == \
        "Dạ, Đà Nẵng mình khoảng 2 ngày nha Phương. Giá 179k ạ."
    assert not soft_answer("Áo có màu đen ạ.", "Thu Hà").startswith("Dạ Thu Hà")      # "Dạ" never runs into the name


def test_oi_is_kept_for_some_answers_never_two_close_together():
    texts = ["Mẫu này có màu trắng thôi ạ.", "Size M vừa nha.", "Giá 179k ạ.", "Áo chất tơ voan ạ.",
             "Có màu đen và xám ạ.", "Đà Nẵng khoảng 2 ngày.", "Mình 52kg mặc size M nha.", "Đổi trong 7 ngày ạ."]
    calls = []
    for t in texts:
        oi = keep_oi(t, calls)
        assert not (oi and any(calls[-3:]))
        calls.append(oi)
    assert any(calls) and not all(calls)
