"""Size advice computed in code: weight is required and picks the size; height picks between two sizes and says long or
short (PM 9 Dec 2026, with real comments)."""
from __future__ import annotations

import pytest

from sarae_agent.studio.sizing import advice_for, advise, asks_length, parse_body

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
    (148, 42, "S", None),     # 2cm under the chart: not worth saying
    (145, 45, "S", "dai"),    # 5cm under: say it, kindly
    (152, 49, "M", "dai"),    # 1.5kg over S, 9cm short of M: never moved down a size (PM 9 Dec 2026)
    (150, 50, "M", "dai"),    # 2.5kg over S: stays M, a little long
    (172, 50, "M", "ngan"),   # taller than M by 7cm
    (175, 60, "L", "ngan"),   # taller than the whole chart: still L
    (160, 56, "L", "dai"),    # 0.5kg over M: L by weight, 6cm short of L said
    (160, 55, "M", None),     # 1cm short of M: no remark
    (155, 55, "M", "dai"),    # 7.5kg over S, 6cm short of M
    (160, 47.8, "S", None),   # chart gap 47.5-48: height chooses S
    (168, 55.7, "L", None),   # chart gap 55.5-56: height chooses L
    (163, 52, "M", None),
    (168, 54.5, "M", None),   # taller and close to L: keeps M (a lean viewer would swim in L)
    (161, 49, "M", None),     # short by 0, nothing to adjust
    (158, 48.5, "M", None),   # 1kg over S, 3cm short of M: the weight's size
    (158, 49, "M", None),
])
def test_weight_picks_the_size_and_height_adjusts_it(height, weight, size, remark):
    result = advise(CHART, height, weight)
    assert result["size"] == size and result.get("dan_them") == remark
    assert result["ly_do"].startswith(size + " · ")
    # Never the measurements: on LIVE they made the answer long (and cut off in the 100-character comment).
    assert "so_do" not in result


def test_the_reason_reads_at_a_glance():
    assert advise(CHART, 152, 49)["ly_do"] == "M · 49kg thuộc M · cao 1m52 thấp hơn M 9cm"
    assert advise(CHART, 150, 50)["ly_do"] == "M · 50kg thuộc M · cao 1m50 thấp hơn M 11cm"


def test_outside_the_chart_is_never_guessed():
    assert advise(CHART, 165, 66) == {"ngoai_bang": "nang_hon", "bang_den_kg": 65,
                                      "ly_do": "66kg nặng hơn bảng size (đến 65kg)"}
    assert advise(CHART, 150, 38)["ngoai_bang"] == "nhe_hon" and advise(CHART, 150, 38)["bang_tu_kg"] == 40


def test_without_height_it_is_the_weight_only_advice():
    assert advise(CHART, None, 52) == {"size": "M", "ly_do": "M · 52kg thuộc M"}
    assert advise(BY_WEIGHT, 150, 50) == {"size": "M", "ly_do": "M · 50kg thuộc M"}
    both = advise(CHART, None, 47.8)
    assert both["size"] == ["S", "M"] and "thích ôm" in both["ly_do"]
    assert advise(CHART, 160, None) is None and advise(None, 160, 50) is None
    assert advise([{"size": "M", "weight_min": None, "weight_max": None}], 160, 50) is None


def test_a_length_question_always_gets_the_length():
    assert asks_length("1m55 52kg mặc có dài không") and not asks_length("52kg size gì")
    assert advise(CHART, 158, 52, length_asked=True)["dan_them"] == "dai"  # 3cm short: said because asked
    assert advise(CHART, 163, 52, length_asked=True)["dan_them"] == "vua"


def test_numbers_from_the_viewers_earlier_comment_count():
    history = [{"khach": "em 1m52 ạ", "shop": "Mình nặng bao nhiêu kg ạ?", "cung_mau_dang_live": True}]
    assert advice_for("49kg", history, CHART)["size"] == "M"
    # A comment about something else gets no size advice, even with a weight given before.
    assert advice_for("đã săn 179k", [{"khach": "52kg", "shop": "M", "cung_mau_dang_live": True}], CHART) is None
    # Another product's numbers are not reused.
    assert advice_for("49kg", [{**history[0], "cung_mau_dang_live": False}], CHART) == advise(CHART, None, 49)


def test_a_height_alone_asks_for_the_weight():
    # Live, 02/12: 'M7 muốn mặc s dc k' was answered 'Mình cao 1m70 mặc size L vừa nha.' from the height alone.
    advice = advice_for("M7 muốn mặc s dc k", None, CHART)
    assert advice == {"can_hoi_can_nang": True, "ly_do": "chỉ có chiều cao 1m70, cần cân nặng để tư vấn size"}
    assert advice_for("1m65 e", None, CHART)["can_hoi_can_nang"] is True
    # PM 9 Dec 2026: the weight is required, also when the viewer asks whether it runs long
    assert advice_for("m65 mặc được không", None, CHART)["can_hoi_can_nang"] is True
    assert advice_for("1m55 mặc có dài không", None, CHART)["can_hoi_can_nang"] is True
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
