"""The owner's fixed lines, sent at once without an AI call (ported from sarae-ai-live-studio 7e85f5f and 9b99530).

Comment wording is real (lives 12 and 14 Dec 2026, set "set thể thao tập pilates"); the lines are this app's: they say
"shop", carry no name (the voice adds it, TikTok writes "@name") and point to "giỏ hàng" (no cart number here).
"""
from __future__ import annotations

import pytest

from sarae_agent.studio import quick_replies as Q


def V(color, size, price=289000, stock=37, sale_price=179000):
    return {"color": color, "size": size, "price": price, "stock": stock, "sale_price": sale_price}


CHART = {"sizes": [{"size": "S", "weight_min": 40, "weight_max": 50}, {"size": "M", "weight_min": 51, "weight_max": 55},
                   {"size": "L", "weight_min": 56, "weight_max": 63}]}
# one price for every option (289k list, 179k on the page); đen M and đỏ L sold out
SAME = [V("đen", "S"), V("đen", "M", stock=0), V("đen", "L"), V("đỏ", "S"), V("đỏ", "M"), V("đỏ", "L", stock=0)]
# page prices differ by size; đỏ S sold out
APART = [V("đen", "S", sale_price=159000), V("đen", "M"), V("đen", "L", 329000, sale_price=199000),
         V("đỏ", "S", sale_price=159000, stock=0), V("đỏ", "M")]


def product(variants=(), facts=None):
    return {"name": "set thể thao tập pilates", "category": "set bộ", "variants": list(variants),
            "facts": CHART if facts is None else facts}


# ------------------------------------------------------------------ the recorded presenter is asked to move
@pytest.mark.parametrize("text", ["Đứng xa xa xem với ạ", "Bạn kéo áo ở trong thấp xuông dc ko", "xoay lại",
                                  "lùi ra chút đi c", "c quay người lại xem với", "chị đi lại cho em xem với"])
def test_a_request_to_the_presenter_is_recognised(text):
    assert Q.host_action_request(text)
    assert Q.host_action_reply(text) in Q.HOST_ACTION_LINES


@pytest.mark.parametrize("text", ["cho em xem màu đỏ", "quay lại mẫu 2 đi", "C lùi ra e xem có dài k",
                                  "lùi ra xem size M dài không", "áo này mặc đi chơi được không", "xem mẫu 3"])
def test_other_requests_are_not_presenter_actions(text):
    assert not Q.host_action_request(text) and Q.host_action_reply(text) is None


def test_the_presenter_line_promises_nothing_and_changes_wording():
    first = Q.host_action_reply("Đứng xa xa xem với ạ")
    assert first == "Dạ, mình xem rõ dáng mặc trong video với hình ở giỏ hàng nha."
    assert Q.host_action_reply("xoay lại", [first]) != first          # not the same words twice in a row
    for line in Q.HOST_ACTION_LINES:                                    # live 12 Dec: "Mình lùi ra xa thêm ..." was said
        assert "lùi" not in line and "để" not in line


# ------------------------------------------------------------------ top and trousers in two sizes
@pytest.mark.parametrize("text", ["Muốn áo size s quần size m đc hog shop😂😂", "áo M quần L được không shop",
                                  "trên S dưới M được ko", "quần size l áo size m nha", "áo với quần lấy khác size dc k"])
def test_mixed_size_question_is_recognised(text):
    assert Q.mixed_size_question(text)


@pytest.mark.parametrize("text", ["áo size s quần size s", "sz s quần dài bnhieu shop", "size m mặc vừa không",
                                  "áo màu đen quần màu đỏ được không", "50kg mặc size gì", "áo sơ mi size M"])
def test_other_size_questions_are_not_mixed(text):
    assert not Q.mixed_size_question(text)


def test_without_variant_data_the_cart_is_where_to_choose():
    # owner 14 Dec 2026: "sold in one size" only when the synced variants show it
    assert Q.mixed_size_reply("Muốn áo size s quần size m đc hog shop😂😂", product()) == Q.MIXED_CART_LINE


def test_a_set_whose_variants_are_colour_by_size_says_one_size():
    variants = [{"color": "Đen", "size": "S"}, {"color": "Đỏ", "size": "M"}]
    assert Q.mixed_size_reply("Muốn áo size s quần size m đc hog shop😂😂", product(variants)) == Q.MIXED_SET_LINE
    assert Q.mixed_size_reply("áo S quần M được không", product(SAME)) == Q.MIXED_SET_LINE


def test_a_set_with_trousers_sold_apart_points_to_the_cart():
    variants = [{"color": "Cả set", "size": "S"}, {"color": "Mình quần", "size": "S"}]
    assert Q.mixed_size_reply("áo M quần L được không shop", product(variants)) == Q.MIXED_CART_LINE


def test_not_a_set_or_nothing_known_is_the_ais():
    assert Q.mixed_size_reply("áo M quần L được không shop", product(facts={})) is None
    shirt = {"name": "Áo sơ mi linen", "category": "áo", "variants": [], "facts": CHART}
    assert Q.mixed_size_reply("áo M quần L được không shop", shirt) is None


# ------------------------------------------------------------------ colour x size options: in stock or not
def _no_count(line):
    assert "37" not in line and "ba mươi bảy" not in line


@pytest.mark.parametrize("text, line", [
    ("màu đỏ size M còn không", "Dạ, màu đỏ size M shop còn hàng nha."),
    ("mau do size m con khong shop", "Dạ, màu đỏ size M shop còn hàng nha."),
    ("size M còn không", "Dạ, size M shop còn hàng nha."),
    ("màu đỏ còn không", "Dạ, màu đỏ shop còn size S, M nha."),
    ("còn hàng không shop", "Dạ, mẫu này shop còn hàng nha, mình chọn màu với size mình thích là được nha."),
])
def test_an_option_in_stock_is_said_in_stock(text, line):
    assert Q.variant_reply(text, product(SAME)) == ("stock", line)
    _no_count(line)


@pytest.mark.parametrize("text, line", [
    # owner 14 Dec: "hết rồi", never "hết hàng"; the same colour in other sizes first ...
    ("đen size M còn ko shop", "Dạ, màu đen size M shop hết rồi nha, màu đen còn size S, L đó."),
    ("đỏ L còn k", "Dạ, màu đỏ size L shop hết rồi nha, màu đỏ còn size S, M đó."),
])
def test_a_sold_out_option_suggests_one_in_stock(text, line):
    assert Q.variant_reply(text, product(SAME)) == ("stock", line)
    assert "hết hàng" not in line


def test_a_sold_out_option_suggests_another_colour_in_that_size_then_the_cart():
    variants = [V("đen", "M"), V("trắng", "M"), V("đỏ", "M", stock=0)]
    assert Q.variant_reply("màu đỏ size M còn không", product(variants)) == (
        "stock", "Dạ, màu đỏ size M shop hết rồi nha, size M còn màu đen, trắng đó.")
    variants = [V("đen", "S"), V("đỏ", "M", stock=0)]
    assert Q.variant_reply("màu đỏ size M còn không", product(variants)) == (
        "stock", "Dạ, màu đỏ size M shop hết rồi nha, mình xem màu size khác trong giỏ hàng nha.")


def test_unknown_stock_a_colour_it_does_not_come_in_or_another_question_is_the_ais():
    unknown = [V("đen", "S", stock=None), V("đỏ", "M", stock=None)]
    assert Q.variant_reply("màu đỏ size M còn không", product(unknown)) is None
    assert Q.variant_reply("màu vàng còn không", product(SAME)) is None
    assert Q.variant_reply("màu đỏ size M còn không, chất vải gì", product(SAME)) is None
    assert Q.variant_reply("bộ đồ size M còn không", product(SAME)) is not None       # "đồ" is not "đỏ"
    assert Q.variant_reply("màu đỏ size M còn không", product()) is None               # no variants synced


# ------------------------------------------------------------------ prices from the product page
def test_one_price_for_every_option_is_left_to_the_ai():
    assert Q.variant_reply("giá sao shop", product(SAME)) is None


def test_the_asked_options_page_price():
    assert Q.variant_reply("màu đỏ size M giá bao nhiêu", product(SAME)) == (
        "price", "Dạ, màu đỏ size M giá gốc 289k còn 179k nha.")
    assert Q.variant_reply("màu đen size L giá bao nhiêu", product(APART)) == (
        "price", "Dạ, màu đen size L giá gốc 329k còn 199k nha.")


def test_prices_that_differ_are_a_range_counting_only_options_in_stock():
    assert Q.variant_reply("giá bao nhiêu", product(APART)) == ("price", "Dạ, mẫu này giá từ 159k đến 199k tùy size nha.")
    variants = [V("đen", "S", sale_price=159000, stock=0), V("đen", "M"), V("đen", "L", 329000, sale_price=199000)]
    assert Q.variant_reply("giá bao nhiêu", product(variants)) == (
        "price", "Dạ, mẫu này giá từ 179k đến 199k tùy size nha.")


def test_page_prices_are_said_to_the_thousand():
    variants = [V("đen", "S", 337000, sale_price=317250), V("đen", "M", 337000, sale_price=327000)]
    assert Q.variant_reply("size S giá sao", product(variants)) == ("price", "Dạ, size S giá gốc 337k còn 317k nha.")
    assert Q.price_words(1_200_000) == "1tr2" and Q.price_words(299_889) == "300k" and Q.rounded_thousand(317_499) == 317_000
    assert Q.price_words(1_250_000) == "1.250.000đ" and Q.price_words(2_000_000) == "2tr"     # as the source says it


def test_the_price_of_a_sold_out_option_suggests_one_in_stock():
    # asked the price (intent ASK_PRICE on the desk), answered with the stock: a sold-out option has no price to say
    assert Q.variant_reply("màu đỏ size S giá sao", product(APART)) == (
        "price", "Dạ, màu đỏ size S shop hết rồi nha, màu đỏ còn size M đó.")


def test_a_voucher_question_is_the_ais():
    # owner 14 Dec: a further TikTok voucher is never a number
    assert Q.variant_reply("size S có mã giảm giá không", product(APART)) is None


def test_mixed_set_uses_the_products_size_basis():
    waist = product(SAME)
    waist["facts"] = {**waist["facts"], "size_by": "waist"}
    line = Q.mixed_size_reply("áo S quần M được không", waist)
    assert "vòng eo" in line and "cân nặng" not in line
    waist["facts"]["size_by"] = "weight"
    assert Q.mixed_size_reply("áo S quần M được không", waist) == Q.MIXED_SET_LINE


# ------------------------------------------------------------------ review 17 Dec 2026: another product is the AI's
BLACK_WHITE_SET = {"name": "Set nỉ bộ đồ", "category": "", "facts": {},
                   "variants": [V("Đen", "S", stock=0), V("Đen", "M"), V("Trắng", "M")]}


@pytest.mark.parametrize("text", ["đầm trắng giá bao nhiêu", "giỏ 3 size M còn không", "mẫu 5 màu đen còn không",
                                  "váy đen còn không", "quần jean đen còn ko", "cái áo trắng lúc nãy còn không",
                                  "mã 2 size m còn ko", "áo khoác đen còn không", "set kia màu đen còn ko",
                                  "chất voan màu đen còn không", "hôm qua màu trắng còn không"])
def test_a_comment_naming_another_product_gets_no_instant_line(text):
    assert Q.about_another_product(text, BLACK_WHITE_SET)
    assert Q.variant_reply(text, BLACK_WHITE_SET) is None
    assert Q.mixed_size_reply(text, BLACK_WHITE_SET) is None


@pytest.mark.parametrize("text, line", [
    ("màu đen còn không", "Dạ, màu đen shop còn hàng nha."),
    ("bộ đồ màu trắng còn không", "Dạ, màu trắng shop còn hàng nha."),           # "bộ đồ" is the set on air
    ("set nỉ màu trắng còn không", "Dạ, màu trắng shop còn hàng nha."),          # its own fabric
])
def test_the_product_on_air_still_gets_its_line(text, line):
    assert not Q.about_another_product(text, BLACK_WHITE_SET)
    assert Q.variant_reply(text, BLACK_WHITE_SET) == ("stock", line)


def test_a_lineup_product_named_by_its_name_is_another_product():
    shirt = {**BLACK_WHITE_SET, "name": "Áo sơ mi linen"}
    assert Q.variant_reply("set nỉ cổ cao màu đen còn không", shirt, other_names=["Set nỉ cổ cao"]) is None
    assert Q.variant_reply("màu đen còn không", shirt, other_names=["Set nỉ cổ cao"]) is not None
    # the longest name wins: the product on air may contain a shorter lineup name
    assert not Q.about_another_product("set nỉ bộ đồ màu đen còn không", BLACK_WHITE_SET, ["Set nỉ"])


def test_trousers_with_a_shirt_on_air_are_another_product():
    shirt = {"name": "Áo sơ mi linen", "category": "áo", "facts": {}, "variants": [V("Đen", "M")]}
    assert Q.about_another_product("quần size M còn không", shirt)
    assert not Q.about_another_product("áo này mặc với quần gì", shirt)            # styling, not a trousers question


# ------------------------------------------------------------------ review 17 Dec 2026: not a stock question
@pytest.mark.parametrize("text", ["em còn không biết chọn size gì", "còn hàng không, vải dày không", "1m55 còn không",
                                  "m55 còn không", "xl còn không", "vàng còn không", "xanh còn không",
                                  "size xl còn không", "đen xl còn không", "M còn ko"])
def test_words_no_option_matches_leave_the_comment_to_the_ai(text):
    variants = [V("Đen", "S"), V("Đen", "M"), V("Xanh navy", "M")]
    assert Q.variant_reply(text, product(variants)) is None


def test_a_colour_and_size_that_exist_are_still_answered():
    variants = [V("Đen", "S"), V("Đen", "M"), V("Xanh navy", "M")]
    assert Q.variant_reply("xanh navy còn không", product(variants)) == ("stock", "Dạ, màu xanh navy shop còn hàng nha.")
    assert Q.variant_reply("còn size M không", product(variants)) == ("stock", "Dạ, size M shop còn màu đen, xanh navy nha.")


# ------------------------------------------------------------------ review 17 Dec 2026: "quay lại" is also "come back"
@pytest.mark.parametrize("text", ["em sẽ quay lại mua sau", "tối quay lại nha shop", "quay lại áo khoác",
                                  "giao ra xa được không", "mai quay lại chốt đơn nha", "quay lại cái áo trắng đi",
                                  "ngồi xuống xem có nhăn không"])
def test_coming_back_or_delivery_is_not_a_request_to_the_presenter(text):
    assert not Q.host_action_request(text) and Q.host_action_reply(text) is None


@pytest.mark.parametrize("text", ["quay lại cho em xem với", "c quay lưng xem với", "kéo váy xuống chút",
                                  "quay lại đi chị", "quay sau xem"])
def test_turning_for_the_camera_is_a_request_to_the_presenter(text):
    assert Q.host_action_request(text)


# ------------------------------------------------------------------ review 17 Dec 2026: a line said just before
def test_a_line_said_just_before_is_left_to_the_ai():
    first = Q.variant_reply("màu đen còn không", BLACK_WHITE_SET)
    assert first is not None
    assert Q.variant_reply("màu đen còn không", BLACK_WHITE_SET, used=[first[1]]) is None
    assert Q.mixed_size_reply("áo S quần M được không", product(SAME), used=[Q.MIXED_SET_LINE]) is None
    assert Q.host_action_reply("xoay lại", list(Q.HOST_ACTION_LINES)) is None


def test_odd_page_data_does_not_break_the_parser():
    odd = {"name": 5, "category": None, "facts": "x",
           "variants": [{"color": 12, "size": 38, "stock": 3, "price": 199000}, "junk", {"color": None, "size": "M"}]}
    # a size read as a number ("38") is still a size; nothing raises
    assert Q.variant_reply("size 38 giá bao nhiêu", odd) == ("price", "Dạ, size 38 giá 199k nha.")
    assert Q.variant_reply("size 38 còn không", odd) == ("stock", "Dạ, size 38 shop còn hàng nha.")
