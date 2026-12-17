"""Size advice computed in code: weight is required and picks the size; height picks between two sizes and, only when
the viewer asks, says long or short (PM 9-15 Dec 2026, with real comments; rules of sarae-ai-live-studio 0.1.100)."""
from __future__ import annotations

import pytest

from sarae_agent.studio.sizing import advice_for, advise, asks_length, asks_own_fit, parse_body, parse_measures

# The shop's chart: S 40-47.5kg 1m50-1m60, M 48-55.5kg 1m61-1m65, L 56-65kg 1m66-1m70.
CHART = [{"size": "S", "weight_min": 40, "weight_max": 47.5, "height_min": 150, "height_max": 160, "note": "quần dài 97 cm"},
         {"size": "M", "weight_min": 48, "weight_max": 55.5, "height_min": 161, "height_max": 165, "note": "quần dài 99 cm"},
         {"size": "L", "weight_min": 56, "weight_max": 65, "height_min": 166, "height_max": 170, "note": "quần dài 101 cm"}]
BY_WEIGHT = [{key: value for key, value in row.items() if not key.startswith("height")} for row in CHART]


@pytest.mark.parametrize("text, expected", [
    ("1m6 45kg mặc size gì b", (160, 45)), ("M6 50kg", (160, 50)), ("M52,44kg", (152, 44)), ("M50,56kg", (150, 56)),
    ("M56nang55kg", (156, 55)), ("63kg 1’58 mặc size gi e", (158, 63)), ("m65.68kg vừa ko shop ơi", (165, 68)),
    ("152..60kg", (152, 60)), ("165 năng 65 kg vừa sz l kg em", (165, 65)), ("chị 1 m53.50kg lấy sai mấy", (153, 50)),
    ("C cao 1m6-53 cân", (160, 53)), ("M 55 46kg", (155, 46)), ("50kg-m55 mặc sz gì ạ", (155, 50)),
    ("M59 nặng 52", (159, 52)), ("1m65 70k vừa k", (165, 70)), ("60kg 1.6", (160, 60)), ("45ki m50 ạ", (150, 45)),
    ("52 ky 1m6", (160, 52)), ("1m55, 55kf", (155, 55)), ("56 kg cao 158 chị muốn mặc sai vừa", (158, 56)),
    ("Em M53 ,47kg em nên mặc Size bao nhiêu ạ", (153, 47)), ("m52-46kg mặc suze gì ạ", (152, 46)),
    ("size M 50kg được không", (None, 50)), ("m6 47.8kg mặc sz nào", (160, 47.8)), ("1m55 52,5 kg", (155, 52.5)), ("Mk 54kg mac sz hi", (None, 54)), ("1m50 mặc bị dài k ạ", (150, None)),
    # prices and order notes are not a body
    ("đã săn 179k", (None, None)), ("Da san 177", (None, None)), ("139k", (None, None)), ("Mã 5 đi b", (None, None)),
])
def test_body_numbers_as_viewers_type_them(text, expected):
    assert parse_body(text) == expected


@pytest.mark.parametrize("height, weight, size, remark", [
    (148, 42, "S", "dai"),
    (145, 45, "S", "dai"),
    (152, 49, "M", "dai"),    # 1.5kg over S, 9cm short of M: never moved down a size (PM 9 Dec 2026)
    (150, 50, "M", "dai"),    # 2.5kg over S: stays M
    (172, 50, "M", "ngan"),   # taller than M by 7cm
    (175, 60, "L", "ngan"),   # taller than the whole chart: still L
    (160, 56, "L", "dai"),    # 0.5kg over M: L by weight
    (160, 55, "M", "dai"),
    (155, 55, "M", "dai"),    # 7.5kg over S, 6cm short of M
    (160, 47.8, "S", "vua"),  # chart gap 47.5-48: height chooses S
    (168, 55.7, "L", "vua"),  # chart gap 55.5-56: height chooses L
    (163, 52, "M", "vua"),
    (168, 54.5, "M", "ngan"), # taller and close to L: keeps M (a lean viewer would swim in L)
    (161, 49, "M", "vua"),
    (158, 48.5, "M", "dai"),  # 1kg over S, 3cm short of M: the weight's size
    (158, 49, "M", "dai"),
])
def test_weight_picks_the_size_and_height_adjusts_it(height, weight, size, remark):
    # PM 14 Dec 2026: the length only when the viewer asks about it
    result = advise(CHART, height, weight)
    assert result["size"] == size and "dan_them" not in result
    assert not any(word in result["cau_mau"] for word in ("dài", "lửng", "ngắn", "cao 1m"))
    assert advise(CHART, height, weight, length_asked=True)["dan_them"] == remark
    assert result["ly_do"].startswith(size + " · ")
    # Never the measurements: on LIVE they made the answer long (and cut off in the 100-character comment).
    assert "so_do" not in result


def test_the_reason_reads_at_a_glance():
    assert advise(CHART, 152, 49)["ly_do"] == "M · 49kg thuộc M · cao 1m52 thấp hơn M 9cm"
    assert advise(CHART, 150, 50)["ly_do"] == "M · 50kg thuộc M · cao 1m50 thấp hơn M 11cm"


def test_outside_the_chart_is_never_guessed():
    assert advise(CHART, 165, 66) == {"ngoai_bang": "nang_hon", "bang_den_kg": 65,
                                      "ly_do": "66kg nặng hơn bảng size (đến 65kg)",
                                      "cau_mau": "Mẫu này có size đến 65kg thôi ạ."}
    assert advise(CHART, 150, 38)["ngoai_bang"] == "nhe_hon" and advise(CHART, 150, 38)["bang_tu_kg"] == 40


def test_without_height_it_is_the_weight_only_advice():
    assert advise(CHART, None, 52) == {"size": "M", "ly_do": "M · 52kg thuộc M", "cau_mau": "Mình 52kg mặc size M nha."}
    assert advise(BY_WEIGHT, 150, 50) == {"size": "M", "ly_do": "M · 50kg thuộc M", "cau_mau": "Mình 50kg mặc size M nha."}
    both = advise(CHART, None, 47.8)
    assert both["size"] == ["S", "M"] and "thích ôm" in both["ly_do"]
    assert advise(CHART, 160, None) is None and advise(None, 160, 50) is None
    assert advise([{"size": "M", "weight_min": None, "weight_max": None}], 160, 50) is None


def test_a_length_question_always_gets_the_length():
    assert asks_length("1m55 52kg mặc có dài không") and not asks_length("52kg size gì")
    assert advise(CHART, 158, 52, length_asked=True)["dan_them"] == "dai"  # 3cm short: said because asked
    assert advise(CHART, 163, 52, length_asked=True)["dan_them"] == "vua"
    assert advise(CHART, 163, 52, length_asked=True)["cau_mau"] == (
        "Mình 52kg mặc size M nha. Mình cao 1m63 thì mặc độ dài vừa nha.")


def test_numbers_from_the_viewers_earlier_comment_count():
    history = [{"khach": "em 1m52 ạ", "shop": "Mình nặng bao nhiêu kg ạ?", "cung_mau_dang_live": True}]
    assert advice_for("49kg", history, CHART)["size"] == "M"
    # A comment about something else gets no size advice, even with a weight given before.
    assert advice_for("đã săn 179k", [{"khach": "52kg", "shop": "M", "cung_mau_dang_live": True}], CHART) is None
    # Another product's numbers are not reused.
    assert advice_for("49kg", [{**history[0], "cung_mau_dang_live": False}], CHART) == advise(CHART, None, 49)


def test_a_height_alone_asks_for_the_weight():
    # Live, 02/12: 'M7 muốn mặc s dc k' was answered 'Mình cao 1m70 mặc size L vừa nha.' from the height alone.
    advice = advice_for("M70 muốn mặc s dc k", None, CHART)
    assert advice == {"can_hoi_can_nang": True, "ly_do": "chỉ có chiều cao 1m70, cần cân nặng để tư vấn size",
                      "cau_mau": "Mình cho shop xin thêm cân nặng để shop tư vấn chính xác nha."}
    # "M7" alone may be 1m70 or mẫu 7 (sarae-ai-live-studio): no height is read, so no size or length claim; the AI asks
    assert advice_for("M7 muốn mặc s dc k", None, CHART) is None
    assert advice_for("1m65 e", None, CHART)["can_hoi_can_nang"] is True
    # PM 9 Dec 2026: the weight is required
    assert advice_for("m65 mặc được không", None, CHART)["can_hoi_can_nang"] is True
    # PM 14 Dec 2026: a length question with a height alone gets the length from the chart's heights, then the weight
    advice = advice_for("1m55 mặc có dài không", None, CHART)
    assert advice["can_hoi_can_nang"] is True and advice["cau_mau"] == (
        "Mình cao 1m55 thì size S độ dài vừa nha. Mình cho shop xin thêm cân nặng để shop tư vấn size chuẩn ạ.")
    # A length question with a height is answered from the chart (rule 7), not with a weight question.
    assert advice_for("Quần dài bn ạ, em 1m75 ạ", None, CHART) is None
    # Without heights or weights in the chart there is nothing to compute.
    assert advice_for("M7 muốn mặc s dc k", None, [{"size": "S"}]) is None


@pytest.mark.parametrize("text, wanted, verdict", [
    ("M7 55kg muốn mặc s dc k", "S", "nho_hon"), ("57kg m62 mặc L có được", "L", "vua"),
    ("1m6 50kg mặc L được không", "L", "lon_hon"), ("47.8kg lấy M được k", "M", "vua"),
])
def test_a_size_the_viewer_asks_about_is_compared_with_the_fit(text, wanted, verdict):
    advice = advice_for(text, None, CHART)
    assert advice["size_khach_hoi"] == wanted and advice["so_voi_size_vua"] == verdict


def test_a_height_after_m_is_not_an_asked_size():
    assert advice_for("sz m55 50kg", None, CHART).get("size_khach_hoi") is None


# ---------------------------------------------------------------- ported from sarae-ai-live-studio (11-15 Dec 2026)
# The comment wording is real (lives of 11, 12, 14 and 15 Dec 2026); the answers are the source's in this app's voice
# (the viewer is "mình", the host "shop", no name: the AI adds it).

# P021 as sold on 14 Dec 2026 (evening): S 42-50 kg / 1m50-1m59, M 51-56 kg / 1m59-1m63, L 55-62 kg / 1m64-1m67
CHART_1214 = [{"size": "S", "weight_min": 42, "weight_max": 50, "height_min": 150, "height_max": 159},
              {"size": "M", "weight_min": 51, "weight_max": 56, "height_min": 159, "height_max": 163},
              {"size": "L", "weight_min": 55, "weight_max": 62, "height_min": 164, "height_max": 167}]
# the shop's P021 of 12 Dec 2026
P021 = [{"size": "S", "weight_min": 40, "weight_max": 50, "height_min": 150, "height_max": 159},
        {"size": "M", "weight_min": 51, "weight_max": 55, "height_min": 160, "height_max": 163},
        {"size": "L", "weight_min": 56, "weight_max": 63, "height_min": 164, "height_max": 168}]
FLARED = {"product_name": "set thể thao tập pilates", "product_description": "Set bộ gồm áo croptop và quần dài ống loe."}
STRAIGHT = {"product_name": "set thể thao tập pilates", "product_description": "Set bộ gồm áo croptop và quần dài"}
# P031 váy dạ tweed (lives 14-15 Dec 2026): eo dưới 70 S, 70-76 M, 77-82 L
P031 = [{"size": "S", "weight_min": 40, "weight_max": 49, "height_min": 145, "height_max": 162, "bust_max": 85,
         "waist_max": 69},
        {"size": "M", "weight_min": 50, "weight_max": 58, "height_min": 148, "height_max": 166, "bust_max": 90,
         "waist_min": 70, "waist_max": 76},
        {"size": "L", "weight_min": 59, "weight_max": 65, "height_min": 150, "height_max": 170, "bust_max": 95,
         "waist_min": 77, "waist_max": 82}]
DRESS = {"product_name": "váy dạ tweed tiểu thư", "product_description": "chân váy chữ A xòe"}


def _thread(chart, *comments, **product):
    """The cau_mau for each comment of one viewer, each with the earlier ones as history."""
    history, said = [], []
    for comment in comments:
        advice = advice_for(comment, list(history), chart, **product)
        said.append(advice and advice.get("cau_mau"))
        history.append({"khach": comment, "shop": said[-1] or "", "cung_mau_dang_live": True})
    return said


# Live 11 Dec 2026: "M55kg53", "Kg53" were asked for the weight three times
@pytest.mark.parametrize("text, height, weight", [
    ("M55kg53", 155, 53), ("Kg53", None, 53), ("M55 kg53", 155, 53), ("kg 53", None, 53), ("1m55kg53", 155, 53),
    ("50 kg 158", 158, 50), ("m50kg 160", 160, 50),   # the kg after another number still belongs to that number
])
def test_kg_typed_before_the_number_is_the_weight(text, height, weight):
    assert parse_body(text) == (height, weight)


@pytest.mark.parametrize("text", ["M55kg53", "Kg53", "M55 kg53"])
def test_kg_before_the_number_gets_a_size_not_a_weight_question(text):
    assert _thread(CHART, text) == ["Mình 53kg mặc size M nha."]


@pytest.mark.parametrize("text", ["vải quần dày k c", "có bị lộ k nhit", "màu nào đẹp", "còn size M không",
                                  "size M giá bao nhiêu", "chất vải có nóng không", "quần dài không"])
def test_not_a_fit_question(text):
    assert not asks_own_fit(text)


@pytest.mark.parametrize("text", ["vậy mặc M được không", "size nào", "mặc có chật không", "có dài không", "vừa không",
                                  "lấy size gì", "s hay m", "tư vấn giúp em", "Sai L rộng ko ci",
                                  "Ao size l có bị rộng ko ci", "có bị rộng không ạ", "Size M có dài hơn k ạ"])
def test_a_fit_question(text):
    assert asks_own_fit(text)


def test_a_weight_said_earlier_answers_only_size_questions():
    """Live 11 Dec 2026: after "53kg SM m à s", "vải quần dày k c" and "có bị lộ k nhit" were both answered "cân nặng
    đó thì size M nha". Those are the AI's; a size question still uses 53 kg."""
    assert _thread(CHART, "53kg SM m à s", "vải quần dày k c", "có bị lộ k nhit", "vậy mặc S được không") == [
        "Mình 53kg mặc size M nha.", None, None, "Mình 53kg mặc size M nha. Size S thì sẽ chật hơn đó."]


# PM 14 Dec 2026: the length only when the viewer asks about it
@pytest.mark.parametrize("text, said", [
    ("m53 nặng 57 kg size j ạ", "Mình 57kg mặc size L nha."), ("M62-47kg ạ", "Mình 47kg mặc size S nha."),
    ("Cao m72 nặng 57kg mặc sz j b", "Mình 57kg mặc size L nha."),
])
def test_no_length_remark_unless_asked(text, said):
    assert _thread(CHART_1214, text, **FLARED) == [said]


# Asked, a length that is off gets a kind way out by garment (PM 15 Dec 2026), in its own sentence
@pytest.mark.parametrize("text, product, said", [
    ("m53 nặng 57 kg mặc có dài không", FLARED, "Mình 57kg mặc size L nha. Mình mang giày có đế là vừa đẹp nha."),
    ("m53 nặng 57 kg mặc có dài không", STRAIGHT, "Mình 57kg mặc size L nha. Mình lên lai chút là vừa nha."),
    ("1m62 47kg mặc có ngắn không", FLARED, "Mình 47kg mặc size S nha. Cần dài hơn thì có size M dài hơn chút nha."),
    ("Cao m72 nặng 57kg mặc có cộc không", FLARED,
     "Mình 57kg mặc size L nha. Quần mặc vào sẽ hơi lửng, tầm đến mắt cá nha."),
    ("1m55 47kg mặc có dài không", FLARED, "Mình 47kg mặc size S nha. Mình cao 1m55 thì mặc độ dài vừa nha."),
])
def test_a_length_asked_gets_the_way_out(text, product, said):
    assert _thread(CHART_1214, text, **product) == [said]


@pytest.mark.parametrize("comment, name, description, said", [
    ("1m70 62kg có ngắn không", "Váy dài công sở", "", "Mình 62kg mặc size L nha. Váy mặc vào sẽ hơi lửng chút nha."),
    ("1m70 62kg áo có ngắn không", "Set áo quần", "", "Mình 62kg mặc size L nha. Áo mặc vào sẽ ngắn hơn chút nha."),
    ("1m70 62kg có ngắn không", "Áo khoác dạ", "mặc với quần jean", "Mình 62kg mặc size L nha. Áo mặc vào sẽ ngắn hơn "
                                                                     "chút nha."),
    ("1m70 62kg có ngắn không", "Set thể thao", "", "Mình 62kg mặc size L nha. Mặc vào sẽ hơi lửng chút nha."),
    ("1m50 57kg có dài không", "Đầm suông", "", "Mình 57kg mặc size L nha. Mình lên lai chút là vừa nha."),
    ("1m50 57kg áo có dài không", "Áo sơ mi", "", "Mình 57kg mặc size L nha. Áo mặc vào sẽ hơi dài chút nha."),
])
def test_the_way_out_names_the_right_garment(comment, name, description, said):
    """A top or a skirt is never "tầm đến mắt cá"; past the longest size the honest "hơi lửng", never praise."""
    assert _thread(CHART_1214, comment, product_name=name, product_description=description) == [said]


@pytest.mark.parametrize("text, said", [
    ("M5 mặc có bị dài quá k c", "Mình cao 1m50 thì size S độ dài vừa nha."),
    ("1m59 mặc có dài không", "Mình cao 1m59 thì size S với size M độ dài đều vừa nha."),
    ("1m45 mặc có dài không", "Mình cao 1m45 thì mình mang giày có đế là vừa đẹp nha."),
])
def test_a_length_question_with_a_height_alone_is_answered_from_the_chart(text, said):
    assert _thread(CHART_1214, text, **FLARED) == [said + " Mình cho shop xin thêm cân nặng để shop tư vấn size chuẩn ạ."]


def test_a_height_alone_without_a_length_question_still_asks_the_weight():
    assert _thread(CHART_1214, "m65 mặc được không", **FLARED) == [
        "Mình cho shop xin thêm cân nặng để shop tư vấn chính xác nha."]


def test_a_length_follow_up_answers_that_size_not_the_earlier_answer_again():
    assert _thread(CHART_1214, "M62-47kg ạ", "Mặc m có dài không ạ", **FLARED) == [
        "Mình 47kg mặc size S nha.", "Mình cao 1m62 thì size M độ dài vừa, có điều sẽ rộng hơn size S đó."]
    assert _thread(CHART_1214, "M62-47kg ạ", "mặc có ngắn không", **FLARED) == [
        "Mình 47kg mặc size S nha.", "Mình cao 1m62 thì size S, cần dài hơn thì có size M dài hơn chút nha."]
    assert _thread(CHART_1214, "1m62 47kg mặc M có dài không", **FLARED) == [
        "Mình 47kg mặc size S nha. Mình cao 1m62 thì size M độ dài vừa, có điều sẽ rộng hơn size S đó."]


def test_live_1215_short_follow_up_answers_first():
    """Live 15 Dec 2026: "48 kg 1m65 mặc sz gì ạ" then "Có ngắn k ạ": the length first, kindly, short enough for the
    chat box."""
    said = _thread(P021, "48 kg 1m65 mặc sz gì ạ", "Có ngắn k ạ", **FLARED)
    assert said == ["Mình 48kg mặc size S nha.", "Mình cao 1m65 thì size S, cần dài hơn thì có size M dài hơn chút nha."]
    assert len(said[1]) < 100


def test_a_weight_after_a_height_uses_both():
    assert _thread(P021, "M72 nha b", "52kg", "mặc có ngắn không", **FLARED) == [
        "Mình cho shop xin thêm cân nặng để shop tư vấn chính xác nha.", "Mình 52kg mặc size M nha.",
        "Mình cao 1m72 thì size M, cần dài hơn thì có size L dài hơn chút nha."]


def test_a_request_to_move_is_not_answered_with_the_size_again():
    # "C lùi ra e xem có dài k": the AI handles the request to move; a length it can answer is answered
    assert _thread(P021, "52kg", "C lùi ra e xem có dài k", **FLARED) == ["Mình 52kg mặc size M nha.", None]
    assert _thread(P021, "1m55 52kg", "C lùi ra e xem có dài k", **FLARED)[1] == (
        "Mình cao 1m55 thì size M, mình mang giày có đế là vừa đẹp nha.")


# Owner, 14 Dec 2026: a weight inside a size's range is "vừa" in that size, nothing more
def test_a_wide_question_on_the_size_that_fits_says_it_fits():
    assert _thread(P021, "1m68 58 kg mặc size gi ci", "Sai L rộng ko ci", "Ao size l có bị rộng ko ci", **FLARED) == [
        "Mình 58kg mặc size L nha.", "Mình 58kg mặc size L là vừa nha.", "Mình 58kg mặc size L là vừa nha."]
    assert _thread(P021, "1m57 43kg có bị rộng không ạ", "có bị rộng không ạ", **FLARED) == [
        "Mình 43kg mặc size S là vừa nha.", "Mình 43kg mặc size S là vừa nha."]
    assert _thread(P021, "1m72 58kg size L có rộng không", **FLARED) == ["Mình 58kg mặc size L là vừa nha."]
    assert _thread(P021, "53kg size L có rộng không", **FLARED) == [
        "Mình 53kg mặc size M nha. Size L thì sẽ rộng hơn đó."]


def test_a_waist_or_hip_on_a_chart_without_it():
    assert _thread(P021, "M62 52kg eo 63 ạ") == ["Mình 52kg mặc size M nha."]       # never a waist claim
    assert _thread(P021, "48kg mặc size gì", "v3 90cm") == ["Mình 48kg mặc size S nha."] * 2
    for text in ("Eo 75 cm ạ", "eo 58 có măch vừa ko ạ"):
        assert _thread(P021, text) == ["Mình cho shop xin chiều cao cân nặng nha, shop tư vấn size liền cho."]


def test_a_weight_in_two_sizes_asks_the_height_when_the_heights_differ():
    advice = advice_for("55.5kg mặc size gì", None, CHART_1214)
    assert advice["size"] == ["M", "L"] and advice["can_hoi_chieu_cao"] is True
    assert advice["cau_mau"] == ("Mình 55.5kg thì nằm giữa size M với size L, mình cho shop xin chiều cao để shop tư vấn "
                                 "chuẩn hơn nha.")
    assert advice_for("1m60 55.5kg mặc size gì", None, CHART_1214)["size"] == "M"


# P031 (PM 15 Dec 2026): the weight still picks the size; the waist and bust are kind notes; without a weight the waist
@pytest.mark.parametrize("text, said", [
    ("58kg eo 73 mặc size gì ạ", "Mình 58kg mặc size M nha."),
    ("eo 73 lấy size nào", "Eo 73 thì size M nha."),
    ("58 kg eo 65", "Mình 58kg mặc size M nha. Eo nhỏ hơn thì mình bóp eo lại chút là vừa nha."),
    ("52kg eo 80 lấy size gì", "Mình 52kg mặc size M nha. Phần eo mặc sẽ ôm hơn chút nha."),
    ("45kg v1 90", "Mình 45kg mặc size S nha. Phần ngực mặc sẽ ôm hơn chút nha."),
    ("eo 72 v1 95 mặc size gì", "Eo 72 vòng một 95 thì size L nha, eo rộng thì mình bóp eo lại chút là vừa nha."),
    ("Eo 85 có size không ạ", "Eo 85 thì mẫu này chưa có size vừa rồi, mình xem thêm mẫu khác trong giỏ nha."),
    ("eo 80", "Eo 80 thì size L nha."),
])
def test_a_chart_with_the_waist(text, said):
    assert _thread(P031, text, **DRESS) == [said]


# A product the shop set to size by the waist (cloth that does not stretch): the waist decides
@pytest.mark.parametrize("text, said", [
    ("58kg eo 73 mặc size gì ạ", "Mình 58kg eo 73 thì size M nha."),
    ("58 kg eo 65", "Eo 65 thì size S nha, mẫu này chọn size theo vòng eo."),
    ("52kg eo 69", "Eo 69 thì size S nha, mẫu này chọn size theo vòng eo."),
    ("68kg eo 78", "Eo 78 thì size L nha, mẫu này chọn size theo vòng eo."),
    ("58kg mặc size gì", "Mình 58kg mặc size M nha. Mình cho shop xin thêm vòng eo để shop tư vấn chuẩn hơn nha."),
    ("eo 72 v1 95 mặc size gì", "Eo 72 vòng một 95 thì size L nha, eo rộng thì mình bóp eo lại chút là vừa nha."),
])
def test_sized_by_the_waist(text, said):
    advice = advice_for(text, None, P031, size_by="waist", **DRESS)
    assert advice["cau_mau"] == said


def test_waist_and_bust_are_read_apart_from_height_and_weight():
    assert parse_measures("eo 72 v1 95") == {"height": None, "weight": None, "waist": 72, "bust": 95, "hip": None}
    assert parse_measures("1m6 50kg vòng eo 68") == {"height": 160, "weight": 50, "waist": 68, "bust": None, "hip": None}
    assert parse_body("eo 65") == (None, None)


def test_a_chart_without_the_waist_ignores_size_by_waist():
    by_weight = [{k: v for k, v in row.items() if not k.startswith("waist")} for row in P031]
    assert advice_for("58 kg eo 65", None, by_weight, size_by="waist")["cau_mau"] == "Mình 58kg mặc size M nha."


# ---------------------------------------------------------------- review fixes (17 Dec 2026)
WAIST_CHART = [{"size": "S", "weight_min": 40, "weight_max": 50, "height_min": 150, "height_max": 160, "waist_min": 60,
                "waist_max": 66},
               {"size": "M", "weight_min": 50, "weight_max": 57, "height_min": 155, "height_max": 165, "waist_min": 66,
                "waist_max": 72},
               {"size": "L", "weight_min": 57, "weight_max": 65, "height_min": 160, "height_max": 170, "waist_min": 72,
                "waist_max": 78}]


@pytest.mark.parametrize("text, expected", [
    ("eo 70 52kg", {"waist": 70, "weight": 52}), ("v2 70 52kg", {"waist": 70, "weight": 52}),
    ("eo70 52kg ạ", {"waist": 70, "weight": 52}), ("eo 70 52c", {"waist": 70, "weight": 52}),
    ("eo 70-52kg", {"waist": 70, "weight": 52}), ("ngực 85 eo 66 52kg", {"bust": 85, "waist": 66, "weight": 52}),
    ("mông 90 52kg", {"hip": 90, "weight": 52}), ("v1 88 v2 70 52kg", {"bust": 88, "waist": 70, "weight": 52}),
    ("52kg eo 70", {"waist": 70, "weight": 52}), ("eo 52kg", {"weight": 52}),
    # bare "hong / hông" is the Southern "không", not the hip
    ("có vừa hong 52kg ạ", {"weight": 52}), ("mặc vừa hông 50kg", {"weight": 50}), ("mặc S được hong 48kg", {"weight": 48}),
    ("M hong 50kg", {"weight": 50}), ("vòng hông 90 52kg", {"hip": 90, "weight": 52}),
    ("1 mét 58 53kg", {"height": 158, "weight": 53}), ("170 60kg", {"height": 170, "weight": 60}),
    ("48 49kg", {"weight": 49}),
    # "m7" / "size m 5" alone are not heights; next to a weight they are
    ("M7 có dài k", {}), ("size m 5", {}), ("m7 52kg", {"height": 170, "weight": 52}), ("m5 mặc vừa k", {"height": 150}),
])
def test_review_measures_are_read_whatever_their_order(text, expected):
    found = {key: value for key, value in parse_measures(text).items() if value is not None}
    assert found == expected


def test_a_waist_before_the_weight_gives_the_same_answer_as_after_it():
    said = "Mình 52kg mặc size M nha. Eo nhỏ hơn thì mình bóp eo lại chút là vừa nha."
    assert advice_for("eo 62 52kg", None, WAIST_CHART)["cau_mau"] == said
    assert advice_for("52kg eo 62", None, WAIST_CHART)["cau_mau"] == said
    assert advice_for("eo 70 52kg", None, WAIST_CHART)["cau_mau"] == "Mình 52kg mặc size M nha."


def test_a_size_after_m_and_an_unclear_m_number_make_no_length_claim():
    assert advice_for("M7 có dài k", None, WAIST_CHART) is None
    assert advice_for("size m 5 có dài k", None, WAIST_CHART) is None


def test_fits_is_said_only_for_a_fit_question_without_a_note():
    assert advice_for("53kg ngực 100 mặc M được không", None, P031)["cau_mau"] == (
        "Mình 53kg mặc size M nha. Phần ngực mặc sẽ ôm hơn chút nha.")
    assert advice_for("45kg v1 90 có rộng không", None, P031)["cau_mau"] == (
        "Mình 45kg mặc size S nha. Phần ngực mặc sẽ ôm hơn chút nha.")
    assert advice_for("57kg m62 mặc L có được", None, CHART)["cau_mau"] == "Mình 57kg mặc size L nha."
    assert advice_for("1m68 58kg size L có rộng không", None, P021)["cau_mau"] == "Mình 58kg mặc size L là vừa nha."
    # "chất vải" is not "chật"
    assert advice_for("58kg chất vải mặc size L sao", None, P021)["cau_mau"] == "Mình 58kg mặc size L nha."


@pytest.mark.parametrize("text, asked", [("quần lưng cao không", False), ("quan lung cao ko", False),
                                         ("có lửng không", True), ("co lung ko", True), ("có dài không", True)])
def test_a_high_waist_is_not_a_length_question(text, asked):
    assert asks_length(text) is asked


@pytest.mark.parametrize("text, wanted", [("52kg m có size L không", "L"), ("m có 52kg mặc gì", None),
                                          ("52kg M có dài không", "M"), ("52kg mặc S được không", "S")])
def test_m_for_minh_is_not_size_m(text, wanted):
    assert advice_for(text, None, CHART).get("size_khach_hoi") == wanted
