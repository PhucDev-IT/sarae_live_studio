import pytest

from sarae_agent.studio.viewer_name import drop_own_call, keep_oi, names_viewer, soft_answer, speakable_name, vary_da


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


# --- ported from sarae-ai-live-studio 7408f7c / 7e85f5f (lives 10, 12 and 14 Dec 2026) -----------------------------

def test_a_nickname_written_as_a_sentence_says_only_the_name():
    # Live 10 Dec 2026: "Tui tên là Ngọc" was called "Là Ngọc ơi".
    assert speakable_name("Tui tên là Ngọc") == "Ngọc"
    assert speakable_name("Em là Hoa") == "Hoa"
    assert speakable_name("toi ten la Ngoc") == "Ngoc"


@pytest.mark.parametrize("nickname", ["Khi nào hết nghèo đổi tên 😳", "thống lĩnh loài bò", "ngân cái cân.",
                                      "Hồng Ánh của anh đây", "Mẹ bé Sữa", "em bình thường", "gái xinh vi en",
                                      "cuti ko ni"])
def test_phrases_and_odd_nicknames_are_not_called(nickname):
    # Live 14 Dec: "Khi nào hết nghèo đổi tên" was said "Đổi Tên"; the host says "Dạ, ..." instead.
    assert speakable_name(nickname) is None


@pytest.mark.parametrize("nickname, name", [
    ("THOA", "Thoa"), ("Thoa", "Thoa"), ("Tr Ng Hạnh Vy🙉", "Hạnh Vy"), ("Hạnh Vy", "Hạnh Vy"),
    ("Tâm Kẹo 🍬", "Tâm Kẹo"), ("Di Quyên", "Di Quyên"), ("Huyền vũ", "Huyền Vũ"), ("ngọc anh", "Ngọc Anh"),
    ("Trangg Anhh", "Trangg Anhh"), ("Linh Huỳn", "Linh Huỳn"), ("Em bé Min", "Bé Min"), ("Châm Châm 🐦", "Châm Châm"),
    ("Trần Thị Thu Hà", "Thu Hà"), ("Phương Thảo Nhi", "Thảo Nhi"), ("Chị Hạnh Vy", "Hạnh Vy"), ("Mẹ Bắp", "Mẹ Bắp"),
    ("Tui tên là Ngọc", "Ngọc"), ("mochi Yoga 😇", "Mochi Yoga"),
])
def test_real_names_are_still_called(nickname, name):
    assert speakable_name(nickname) == name


def test_the_name_is_said_once():
    # Live 11 Dec 2026: "Phương Nguyễn ơi, Phương Nguyễn cho em xin ..." - a body that names the viewer gets no call
    assert names_viewer("Phương cho em xin thêm cân nặng nha.", "Phương")
    assert not names_viewer("Mình cho em xin thêm cân nặng nha.", "Phương")
    assert not names_viewer("Phương Linh ơi", None)


def test_not_every_answer_opens_on_da():
    # Owner, live 14 Dec 2026: right after an answer that opened on "Dạ", the next goes straight to the answer.
    assert vary_da("Dạ, 47 cân thì size S nha.", ["Dạ, mẫu này còn màu đen nha."]) == "47 cân thì size S nha."
    assert vary_da("Dạ, 47 cân thì size S nha.", ["Size M vừa nha.", "Giá 179k ạ."]) == "Dạ, 47 cân thì size S nha."
    assert vary_da("Dạ, 47 cân thì size S nha.", None) == "Dạ, 47 cân thì size S nha."
    assert vary_da("Dạ có ạ, mẫu này có túi.", ["Dạ, còn hàng nha."]) == "Dạ có ạ, mẫu này có túi."     # an answer
    assert vary_da("Dạ, có ạ.", ["Dạ, còn hàng nha."]) == "Dạ, có ạ."                                  # too short
    assert soft_answer("Mẫu này shop có màu trắng thôi ạ.", "Phúc", ["Dạ, còn hàng nha."]) == \
        "Mẫu này shop có màu trắng thôi Phúc ạ."
    assert soft_answer("Mẫu này shop có màu trắng thôi ạ.", "Phúc", ["Còn hàng nha."]) == \
        "Dạ, mẫu này shop có màu trắng thôi Phúc ạ."


@pytest.mark.parametrize("text, nickname, kept", [
    # live 11 Dec 2026: "@Trần Phương Phương ơi, ..." - the app calls the name (voice) and TikTok writes "@name" (chat)
    ("Phương ơi, 53 cân thì size M nha.", "Trần Phương", "53 cân thì size M nha."),
    ("Dạ, Phương ơi, 53 cân thì size M nha.", "Trần Phương", "53 cân thì size M nha."),
    ("Bùn Ngủ ơi, set này có quần nha.", "Bùn Ngủ 😴", "Set này có quần nha."),
    ("Bé Sữa ơi, 58 cân thì size L nha.", "Mẹ bé Sữa 🍼❤️", "58 cân thì size L nha."),
    ("Thu Hà ơi, mẫu này còn màu đen nha.", "Trần Thị Thu Hà", "Mẫu này còn màu đen nha."),
    # not the viewer's own call: kept as written
    ("Đẹp lắm Lan Anh ơi, set chất umi nha.", "Lan Anh", "Đẹp lắm Lan Anh ơi, set chất umi nha."),
    ("Dạ, 55 cân thì size M nha.", "cobemuadong20225", "Dạ, 55 cân thì size M nha."),
    ("Size M thì cả nhà ơi mặc rộng nha.", "Lan", "Size M thì cả nhà ơi mặc rộng nha."),
    ("Lan ơi", "Lan", "Lan ơi"),
])
def test_the_ai_never_calls_the_viewer_itself(text, nickname, kept):
    assert drop_own_call(text, nickname) == kept


# --- review 17 Dec 2026: a name that is also a word ---------------------------------------------------------------
@pytest.mark.parametrize("name, answer", [("Mai", "Dạ, mai shop gửi đơn nha."), ("Hồng", "Dạ, mẫu này có màu hồng nha."),
                                          ("Nhung", "Dạ, set này chất nhung mềm nha."),
                                          ("An", "Dạ, chất vải an toàn cho da nha.")])
def test_a_name_that_is_also_a_word_is_still_called(name, answer):
    assert not names_viewer(answer, name)
    assert name in soft_answer(answer, name)
    assert names_viewer(f"{name} cho shop xin cân nặng nha.", name)
