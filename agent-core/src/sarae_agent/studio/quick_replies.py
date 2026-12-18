"""Fixed answers the reply desk gives at once, without an AI call (owner's decisions from the 12-14 Dec 2026 lives,
ported from sarae-ai-live-studio phase1 ``autonomous/core/fast_replies.py``).

- host_action_reply: "Đứng xa xa xem với ạ", "xoay lại", "kéo áo xuống": the presenter is a recorded video and can do
  nothing on request. The owner's line points to the video and the cart pictures, promises nothing and does not tell
  the viewer to step back (live 12 Dec: "Mình lùi ra xa thêm để xem rõ hơn nha").
- mixed_size_reply: "áo size s quần size m đc không": a set whose variants are colour x size is sold in one size; when
  the synced variants do not show it, the viewer is pointed to the size choice in the cart.
- variant_reply: "màu đỏ size M còn không", "size S giá sao": stock (in stock or not, never a count; a sold-out option
  gets the options still in stock) and the page price of the asked option, to the thousand, or a range.

Every line starts with "Dạ, " and carries no name: the voice adds the viewer's name (viewer_name.py) and TikTok puts
"@name" in the chat box. Anything else asked in the same comment leaves the whole comment to the AI, and so does a
comment about another product (``about_another_product``: a cart / "mã" number, "lúc nãy", a kind of clothing, a fabric
or a lineup product that is not the one on air): a fixed line would answer about the product on air.
A line said lately is not said again (``used``): the AI answers that time, as in the source.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Iterable

from .knowledge import fold

# --------------------------------------------------------------------------- what else a comment may ask
_PRICE = re.compile(
    r"\b(?:gia (?:bao nhieu|bn|nhieu|sao|the nao|nao|ca|ban|live|goc|la bao nhieu|hien tai|bay gio)"
    r"|bao nhieu (?:tien|vay|v|shop|a|day|ha)\b|bao nhieu\s*\??$|bn tien|nhieu tien|(?:cho|xin|hoi|bao) gia"
    r"|^gia\b|\bgia\s*\??$|sale|giam gia|khuyen mai|ma giam|ma (?:khuyen mai|sale|voucher|uu dai)"
    r"|co ma\b|voucher|uu dai|flash ?sale)(?!\w)")
_STOCK = re.compile(
    r"\b(?:con hang|het hang|con (?:size|sz|mau|ao|cai|khong|ko|k|hok|hong|hem|nua|nhieu|it|ne)\b"
    r"|con (?:xs|s|m|l|xl|xxl|2xl|3xl)\b|(?:size|sz) \w+ (?:con|het)\b|mau \w+ (?:con|het)\b|ton kho|so luong)")
_PROPERTY = re.compile(
    r"\b(?:(?:co|bi|hoi|vai|qua|it|day hay|ao|chat) mong\b|mong (?:khong|ko|k|hong|hem|qua|lam|vay|ha|hon)\b"
    r"|mong\s*\??$|xuyen thau|xuyen (?:khong|ko|k|hong)\b|bi xuyen|(?:co|bi) lo (?:khong|ko|k|hong|ao|noi|do|vong)"
    r"|lo (?:noi y|ao lot|do lot|ao trong|vong)|co gian|dan hoi|(?:de|hay|bi|co) nhan\b|nhan nheo"
    r"|nhan (?:khong|ko|k|hong)\b"
    r"|(?:mac|bi|hoi|de|co) nong\b|nong (?:khong|ko|k|hong|qua|lam)\b|bi (?:bi|hap) nhiet)(?!\w)")
_OTHER = re.compile(
    r"\b(?:chat (?:gi|lieu|vai|nao)|chat lieu|vai (?:gi|nao)|size nao|co size|co nhung size|may size|mau (?:gi|nao)"
    r"|may mau|co mau|bao nhieu (?:kg|ky|can|cm|tuoi)|can nang|\d+\s*(?:kg|ky|cm|m\d+)|\d?m\d+|cao \w+|phoi"
    r"|mac (?:di|voi)|giat|ship|giao|doi tra|doi hang|tra hang|form|dang ao|dai (?:khong|ko|bao)|rong (?:khong|ko)"
    r"|chuyen|cho xem|mau khac|san pham khac|thanh toan|cod"
    # review 17 Dec: "em còn không biết chọn size gì", "còn hàng không, vải dày không" are not stock questions
    r"|(?:size|sz|sai) (?:gi|may|nao|bao nhieu)|chon (?:size|sz|sai|mau)|(?:khong|ko|k|chua) biet"
    r"|day (?:khong|ko|k|hong|hem|qua|lam|vay|hay|dan|ha)|(?:vai|chat|ao|hoi|co|bi|qua|it|du) day)\b")
_SIZES = re.compile(r"\b(?:size|sz|con) (xs|s|m|l|xl|xxl|2xl|3xl)\b")
_COLOR = re.compile(r"\bmau (\w+)")


def _key(text: str) -> str:
    return fold(text or "")


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", str(text or ""))


def _pick(lines: Iterable[str], used: Iterable[str]) -> str | None:
    """The first wording not said lately; None when every one was (the AI answers that time, as in the source)."""
    seen = {_key(u) for u in used if u}
    return next((line for line in lines if _key(line) not in seen), None)


# --------------------------------------------------------------------------- the presenter is asked to move
_HOST_ACTION = re.compile(
    r"\b(?:dung (?:xa|ra|lui|gan|len|day|lai|thang|nghieng)|lui (?:ra|lai|xa|ve|sau)|lui\s*$|ra xa|xa xa|xa ra"
    r"|xoay(?: (?:lai|nguoi|ra|qua|sau|di|vong|ngang|nghieng))?|quay (?:lung|nguoi|ra sau|sau|ngang|nghieng|1 vong)"
    # "quay lại" is also "come back" ("em sẽ quay lại mua sau", "tối quay lại nha shop"): only a request to turn
    r"|quay (?:lai|qua) (?:(?:cho )?(?:em |e |minh |m |tui |toi |chung em |ca nha |moi nguoi )?xem|di\s*$|di (?:chi|c|em|e|ban|shop|a)\b)"
    r"|nghieng (?:nguoi|qua)|di (?:lai|qua lai|vai buoc|thu|1 vong)|ngoi (?:xuong|thu)|cui (?:xuong|nguoi)"
    r"|gio tay|dang tay|keo (?:ao|quan|vay|khoa|cap|lung|tay)|ven (?:ao|quan|vay|tay)|xan (?:ong|tay|quan)"
    r"|keo\b.{0,20}\b(?:xuong|len|thap|cao))\b")
_NOT_ONLY_ACTION = re.compile(r"\d|\b(?:mau|gio|sp|san pham|size|sz|sai|kg|ky|can nang|dai|ngan|chat|vai|gia|tien"
                              r"|ship|bao nhieu|bn|con"
                              # review 17 Dec: coming back to buy, delivery, another garment ("giao ra xa được không",
                              # "quay lại áo khoác", "tối quay lại nha shop")
                              r"|mua|dat|chot|don|toi|mai|giao|gui|nhan hang|lan sau|hom sau|bua sau"
                              r"|ao|quan|set|bo do|khoac|jean|so mi|croptop|polo|yem)\b")
HOST_ACTION_LINES = ("Dạ, mình xem rõ dáng mặc trong video với hình ở giỏ hàng nha.",
                     "Dạ, dáng mặc mình xem trong video với hình ở giỏ hàng cho rõ nha.")


def host_action_request(text: str) -> bool:
    """The viewer asks the presenter to do something on camera (step back, turn, pull the top down) and nothing else.
    "cho em xem màu đỏ" (a colour), "quay lại mẫu 2" (another product), "C lùi ra e xem có dài k" (a length) are not."""
    t = _key(text)
    if not _HOST_ACTION.search(t):
        return False
    rest = _HOST_ACTION.sub(" ", t)
    if _NOT_ONLY_ACTION.search(rest) or _PRICE.search(rest) or _STOCK.search(rest) or _PROPERTY.search(rest):
        return False
    # "váy" / "đầm" only with accents ("vậy", "đậm"), and not the one the request is about ("kéo váy xuống")
    skirts = len(re.findall(r"(?<!\w)(?:váy|đầm)(?!\w)", _nfc(text).lower()))
    return skirts <= sum(len(re.findall(r"\b(?:vay|dam)\b", m.group(0))) for m in _HOST_ACTION.finditer(t))


def host_action_reply(text: str, used: Iterable[str] = ()) -> str | None:
    return _pick(HOST_ACTION_LINES, used) if host_action_request(text) else None


# --------------------------------------------------------------------------- a comment about another product
# Ported from sarae-ai-live-studio (autonomous/context.py product_ref_for / names_other_kind / names_other_material, and
# loop.py at b8130c1: no instant line when the comment names another product). With a set on air, "đầm trắng giá bao
# nhiêu", "giỏ 3 size M còn không", "quần jean đen còn ko", "cái áo trắng lúc nãy còn không" were answered about the set.
# Studio products have no cart numbers or aliases here, so a number after "mẫu / mã / giỏ / sp" is always taken as
# another product; the AI (MAU_KHAC, rule 11) answers it.
_CART_NO = re.compile(r"\b(?:mau|ma|gio(?: hang)?|san pham|sp)\s*(?:so\s*)?\d{1,3}\b")
# "lúc nãy", "hôm qua", "mẫu kia": a product shown before. Unaccented "luc nay" may be "lúc này" (now): taken as before.
_EARLIER_ACCENTED = re.compile(r"(?<!\w)(?:lúc|hồi|khi|ban|bữa|vừa|mới) nãy(?!\w)")
_EARLIER = re.compile(r"\b(?:hom (?:qua|truoc|kia)|bua (?:truoc|qua)|(?:mau|cai|set|bo|ao|quan) (?:kia|truoc|cu)"
                      r"|vua (?:roi|nay)|live truoc|phien truoc)\b")
# Kinds of clothing a viewer may say instead of a product (source _KINDS_ANY). "váy" / "đầm" only with accents:
# unaccented they are "vậy" / "đậm".
_KINDS_ANY = ("set", "bo do", "chan vay", "so mi", "ao khoac", "ao thun", "ao len", "croptop", "ao polo",
              "quan short", "quan jean", "yem")
_KINDS_ACCENTED = ("váy", "đầm")
_KIND_SAME = ({"vay", "dam"}, {"set", "bo do", "do bo"})
_NOT_TROUSERS = re.compile(r"\bquan (?:tam|trong|he|ly|sat|diem|niem|ao)\b")
_ASKS_ABOUT = re.compile(r"\b(?:bao nhieu|bnhieu|bn|nhieu|nhiu|may|dai|ngan|gia|tien|size|sz|co|cm|phan|con|het)\b"
                         r"|\?\s*$")
# Common garment fabrics (source fabrics.py aliases). An alias with accents counts only in a comment typed with accents
# ("bông" is not "bóng"); a comment typed without accents is matched folded ("ni", "lua" may then be other words:
# the comment just goes to the AI).
_FABRICS = {
    "chiffon": ("tơ voan", "voan", "chiffon"), "cotton": ("cotton", "coton", "bông"),
    "linen": ("linen", "lanh", "vải lanh"), "dui": ("đũi", "dui"), "satin": ("satin", "phi bóng", "lụa"),
    "silk": ("tơ tằm", "lụa tơ tằm", "silk"), "polyester": ("polyester", "poly"), "cool_knit": ("thun lạnh",),
    "rib_knit": ("thun gân", "vải gân", "len gân"), "spandex": ("spandex", "elastane", "thun", "lycra"),
    "umi": ("umi",), "viscose": ("viscose", "rayon", "lụa lạnh"), "knit": ("len", "len tăm", "dệt kim", "knit"),
    "fleece": ("nỉ", "nỉ bông", "fleece"), "khaki": ("kaki", "khaki"),
    "denim": ("jean", "jeans", "denim", "vải bò", "quần bò"), "mesh": ("mesh", "lưới"), "lace": ("ren", "lace"),
    "velvet": ("nhung", "velvet"), "tweed": ("tweed",),
}


def _words(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", _nfc(text).lower()).split())


def _typed_plain(text: str) -> bool:
    low = _nfc(text).lower()
    return _key(low) == " ".join(re.sub(r"[^\w\s]", " ", low).split())


def _phrase(hay: str, needle: str) -> bool:
    return bool(needle) and re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", hay) is not None


def _kinds_in(text: str) -> set[str]:
    folded, low = _key(text), _words(text)
    found = {k for k in _KINDS_ANY if _phrase(folded, k)}
    found |= {_key(k) for k in _KINDS_ACCENTED if _phrase(low, k)}
    if "chan vay" in found:
        found.add("vay")
    return found


def _own_text(product: dict) -> str:
    facts = product.get("facts") if isinstance(product.get("facts"), dict) else {}
    return _key(f"{product.get('name') or ''} {product.get('category') or ''} {facts.get('material') or ''}")


def _fabrics_in(text: str, *, plain: bool | None = None) -> set[str]:
    """The fabrics a text names, longest alias first ("thun lạnh" is not also "thun")."""
    plain = _typed_plain(text) if plain is None else plain
    hay = _key(text) if plain else _words(text)
    found: set[str] = set()
    for alias, fid in sorted(((a, f) for f, names in _FABRICS.items() for a in names), key=lambda x: -len(x[0])):
        accented = _key(alias) != alias
        needle = alias if accented and not plain else _key(alias)
        if _phrase(hay, needle):
            found.add(fid)
            hay = re.sub(rf"(?<!\w){re.escape(needle)}(?!\w)", " ", hay)
    return found


def _asks_about_trousers(text: str) -> bool:
    """A question about trousers ("sz s quần dài bnhieu", "quan bn"): not "quan tâm", not "quán"."""
    low, folded = _words(text), _key(text)
    if not _typed_plain(text) and not _phrase(low, "quần"):
        return False
    if not re.search(r"\bquan\b", folded) or _NOT_TROUSERS.search(folded) or re.search(r"\bmac (?:voi|cung)\b", folded):
        return False
    return bool(_ASKS_ABOUT.search(folded))


def about_another_product(text: str, product: dict | None, other_names: Iterable[str] = ()) -> bool:
    """The comment is about a product other than ``product`` (the one on air): a cart / "mã" number, a product shown
    before ("lúc nãy", "hôm qua", "mẫu kia"), a kind of clothing the product on air is not ("váy", "quần jean", "áo
    khoác" with a set on air), a fabric it is not made of ("chất nỉ" with a voile shirt), trousers when it has none,
    or the name of another product of the lineup (``other_names``). A fixed line would answer about the wrong one."""
    t = _key(text)
    if _CART_NO.search(t) or _EARLIER.search(t) or _EARLIER_ACCENTED.search(_words(text)):
        return True
    if _typed_plain(text) and re.search(r"\b(?:luc|hoi|khi|ban) nay\b", t):
        return True
    if not product:
        return False
    own = _own_text(product)
    others = [n for n in (_key(n) for n in other_names if n) if len(n.split()) >= 2]
    named = [n for n in [_key(product.get("name") or ""), *others] if n and _phrase(t, n)]
    if named and max(named, key=len) != _key(product.get("name") or ""):
        return True
    asked = _kinds_in(text)
    for same in _KIND_SAME:
        if asked & same:
            asked |= same
    if asked and not any(_phrase(own, k) for k in asked):
        return True
    if _asks_about_trousers(text) and trousers_kind(product) is None:
        return True
    fabrics = _fabrics_in(text)
    return bool(fabrics) and not fabrics & _fabrics_in(own, plain=True)


# --------------------------------------------------------------------------- top and trousers in two sizes
_SZ = r"(xxl|2xl|3xl|xl|xs|s|m|l)"
_SZ_WORD = r"(?:(?:size|sz|sai|si|siz|co|mac|lay|bang) )?"
_TOP = r"(?:ao|tren)"
_BOTTOM = r"(?:quan|duoi|chan vay)"
_MIXED_PAIR = (re.compile(rf"\b{_TOP} {_SZ_WORD}{_SZ}\b.*?\b{_BOTTOM} {_SZ_WORD}{_SZ}\b"),
               re.compile(rf"\b{_BOTTOM} {_SZ_WORD}{_SZ}\b.*?\b{_TOP} {_SZ_WORD}{_SZ}\b"))
_MIXED_WORDS = re.compile(r"\b(?:khac (?:size|sz|sai)|(?:lech|mix|tach|phoi|chon rieng) (?:size|sz|sai))\b")
MIXED_SET_LINE = "Dạ, mẫu này shop bán theo set cùng size nha, mình chọn size theo cân nặng là được nha."
MIXED_CART_LINE = "Dạ, phần chọn size, mình xem trong giỏ hàng nha."
_PARTS = ("ao", "quan", "tren", "duoi", "vay")


def mixed_size_question(text: str) -> bool:
    """The viewer wants the top and the trousers in different sizes ("áo size s quần size m", "trên M dưới L")."""
    t = _key(text)
    for rx in _MIXED_PAIR:
        m = rx.search(t)
        if m and m.group(1) != m.group(2):
            return True
    return bool(_MIXED_WORDS.search(t) and re.search(rf"\b{_TOP}\b", t) and re.search(rf"\b{_BOTTOM}\b", t))


def _has(folded: str, word: str) -> bool:
    return f" {word} " in f" {folded} "


def _variants(product: dict | None) -> list[dict]:
    """The synced options, colour and size as text (a page read may give a number: "38")."""
    variants = (product or {}).get("variants") if isinstance(product, dict) else None
    return [{**v, **{k: str(v[k]) for k in ("color", "size") if v.get(k) not in (None, "")}}
            for v in variants or [] if isinstance(v, dict)] if isinstance(variants, list) else []


def _sizes_known(product: dict) -> bool:
    facts = product.get("facts") if isinstance(product.get("facts"), dict) else {}
    return bool(facts.get("sizes")) or any(v.get("size") for v in _variants(product))


def trousers_kind(product: dict | None) -> str | None:
    """'separate' when trousers are also sold alone (a variant "Mình quần"), 'trousers' for a trousers product, 'set'
    for a set ("set nỉ", "bộ đồ"), None for a product without trousers."""
    if not product:
        return None
    own = _key(f"{product.get('name') or ''} {product.get('category') or ''}")
    labels = _key(" ".join(f"{v.get('color') or ''} {v.get('size') or ''}" for v in _variants(product)))
    setlike = any(_has(own, k) for k in ("set", "bo do", "do bo"))
    if _has(labels, "quan"):
        return "separate"
    if _has(own, "quan") and not setlike and not any(_has(own, k) for k in ("ao", "vay", "dam")):
        return "trousers"
    return "set" if setlike or _has(own, "quan") else None


def sold_as_one_size_set(product: dict | None) -> bool | None:
    """True: the synced variants show a set sold whole in one size (colour x size); False: top / trousers are sold or
    sized apart, or no variants to tell; None: not a set, or no sizes known."""
    kind = trousers_kind(product)
    if kind == "separate":
        return False
    if kind != "set":
        return None
    variants = _variants(product)
    if not variants:
        # owner 14 Dec 2026: "sold in one size" only when the synced variants show it; not sure -> the cart
        return False if _sizes_known(product) else None
    labels = [_key(f"{v.get('color') or ''} {v.get('size') or ''}") for v in variants]
    return not any(_has(label, part) for label in labels for part in _PARTS)


def mixed_size_reply(text: str, product: dict | None, used: Iterable[str] = (),
                     other_names: Iterable[str] = ()) -> str | None:
    if product is None or not mixed_size_question(text) or about_another_product(text, product, other_names):
        return None
    whole = sold_as_one_size_set(product)
    if whole is None:
        return None
    if not whole:
        return _pick([MIXED_CART_LINE], used)
    facts = product.get("facts") if isinstance(product.get("facts"), dict) else {}
    return _pick([MIXED_SET_LINE.replace("cân nặng", "vòng eo")
                  if facts.get("size_by") == "waist" else MIXED_SET_LINE], used)


# --------------------------------------------------------------------------- colour x size options
# Owner, 14 Dec 2026: the product page's per-option price (after the shop's own voucher) is the price said, the list
# price is "giá gốc"; both to the thousand. Options in stock at different prices -> "từ X đến Y", never the cheapest as
# "the price". A further TikTok voucher is never a number. Stock is in stock or not, never a count; a sold-out option
# is "hết rồi" (not "hết hàng") and the viewer gets the options still in stock: the same colour in other sizes first,
# then the same size in other colours, else the cart.
_OFFER_WORDS = re.compile(r"\b(?:sale|giam gia|khuyen mai|ma giam|ma|voucher|uu dai|flash ?sale|co ma)\b")
_SIZE_WORD = r"(?:size|sz|sai|si|siz|co|con|lay|mac)"
IN_STOCK_LINE = "Dạ, {label} shop còn hàng nha."
IN_STOCK_COLOURS_LINE = "Dạ, {label} shop còn màu {others} nha."
IN_STOCK_SIZES_LINE = "Dạ, {label} shop còn size {others} nha."
ANY_IN_STOCK_LINE = "Dạ, mẫu này shop còn hàng nha, mình chọn màu với size mình thích là được nha."
OUT_SIZES_LINE = "Dạ, {label} shop hết rồi nha, {colour}còn size {others} đó."
OUT_COLOURS_LINE = "Dạ, {label} shop hết rồi nha, {size}còn màu {others} đó."
OUT_CART_LINE = "Dạ, {label} shop hết rồi nha, mình xem màu size khác trong giỏ hàng nha."
PRICE_LINE = "Dạ, {label} giá {amount} nha."
PRICE_FROM_LIST_LINE = "Dạ, {label} giá gốc {listed} còn {amount} nha."
RANGE_LINE = "Dạ, {label} giá từ {low} đến {high} tùy {what} nha."


def rounded_thousand(amount: int) -> int:
    """A price as the host says it: to the nearest thousand (half up). 317.250đ -> 317.000đ."""
    return (int(amount) + 500) // 1000 * 1000


def price_words(amount: int) -> str:
    """199000 -> '199k', 1200000 -> '1tr2', 1250000 -> '1.250.000đ' (the seller's way, as the source's
    format_price_display; the voice reads it, the chat keeps it)."""
    amount = rounded_thousand(amount)
    if amount >= 1_000_000:
        whole, rest = divmod(amount, 1_000_000)
        if rest == 0:
            return f"{whole}tr"
        if rest % 100_000 == 0:
            return f"{whole}tr{rest // 100_000}"
        return f"{amount:,}đ".replace(",", ".")
    return f"{amount // 1000}k"


def _stock(v: dict) -> bool | None:
    stock = v.get("stock")
    return None if not isinstance(stock, int) or isinstance(stock, bool) else stock > 0


def _same(a, b) -> bool:
    return a is not None and b is not None and _key(a) == _key(b)


def _size_key(size: str) -> str:
    return re.sub(r"^(?:size|sz) ", "", _key(size))


def _colour(c: str | None) -> str:
    return _nfc(c).lower().strip()


def _listing(values: Iterable[str], limit: int = 4) -> str:
    return ", ".join(list(dict.fromkeys(v for v in values if v))[:limit])


def _named_colours(text: str, colours: Iterable[str]) -> list[str]:
    """The variant colours the comment names. Accents count when the comment has them ("đỏ" is not "đồ" in "bộ đồ");
    the longest name wins ("xanh navy" over "xanh")."""
    low = _nfc(text).lower()
    plain = _key(low) == " ".join(low.split())
    words = lambda s: " ".join(re.sub(r"[^\w\s]", " ", _nfc(s).lower()).split())  # noqa: E731
    hay = _key(low) if plain else words(low)
    found: list[str] = []
    needles: list[str] = []
    for c in sorted({c for c in colours if c and len(_key(c)) >= 2}, key=len, reverse=True):
        needle = _key(c) if plain else words(c)
        if needle in needles or any(re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", n) for n in needles):
            continue
        if re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", hay):
            found.append(c)
            needles.append(needle)
    return found


def _named_sizes(text: str, sizes: Iterable[str], colours: Iterable[str]) -> list[str]:
    """Sizes after a size word ("size m", "còn M"), right after a named colour ("đỏ M"), or alone when they cannot be
    a word ("xl", "2xl"; never a lone "m", often "mình")."""
    t = _key(text)
    after = [_key(c) for c in colours]
    found = []
    for s in dict.fromkeys(x for x in sizes if x):
        k = _size_key(s)
        if not k:
            continue
        pats = [rf"\b{_SIZE_WORD} {re.escape(k)}\b", *(rf"\b{re.escape(c)} {re.escape(k)}\b" for c in after)]
        if len(k) >= 2 and not k.isdigit():
            pats.append(rf"\b{re.escape(k)}\b")
        if any(re.search(p, t) for p in pats):
            found.append(s)
    return found


# Colour words a viewer may ask about. A comment typed with accents is read with them ("đen" is not "đến", "hồng" is
# not "hông"); one typed without accents only by the words that cannot be anything else ("do", "hong", "be", "cam" can).
_COLOUR_WORDS = ("đen", "trắng", "đỏ", "xanh", "vàng", "hồng", "tím", "nâu", "be", "kem", "xám", "ghi", "cam", "bạc",
                 "rêu", "nude", "navy", "đô", "mận", "sữa", "ngà", "olive")
_COLOUR_WORDS_PLAIN = ("den", "trang", "xanh", "vang", "tim", "nau", "kem", "xam", "reu", "nude", "navy", "olive")
_SIZE_TOKEN = r"(?:xxs|xs|s|m|l|xl|xxl|xxxl|2xl|3xl|4xl|5xl)"
_LONG_SIZE = re.compile(r"\b(xxs|xs|xl|xxl|xxxl|2xl|3xl|4xl|5xl)\b")


def _unmatched_option(text: str, colours: list[str], sizes: list[str]) -> bool:
    """A colour or size word in the comment that none of the named variant options is: "xl còn không" with no XL,
    "vàng còn không" with no yellow, "xanh còn không" with only "xanh navy". The AI answers (it lists what there is)."""
    plain = _typed_plain(text)
    hay = _key(text) if plain else _words(text)
    for c in sorted((str(c) for c in colours), key=len, reverse=True):
        hay = re.sub(rf"(?<!\w){re.escape(_key(c) if plain else _words(c))}(?!\w)", " ", hay)
    if any(_phrase(hay, w) for w in (_COLOUR_WORDS_PLAIN if plain else _COLOUR_WORDS)):
        return True
    t = _key(text)
    asked = set(re.findall(rf"\b{_SIZE_WORD} ({_SIZE_TOKEN})\b", t)) | set(_LONG_SIZE.findall(t))
    asked |= set(re.findall(rf"^({_SIZE_TOKEN}) (?:con|het|gia|bao|bn)\b", t))
    for c in colours:
        asked |= set(re.findall(rf"\b{re.escape(_key(str(c)))} ({_SIZE_TOKEN})\b", t))
    named = {_size_key(str(s)) for s in sizes}
    return any(a not in named and not any(a in k.split() for k in named) for a in asked)


def _label(colours: list[str], sizes: list[str]) -> str:
    return " ".join(filter(None, [f"màu {_colour(colours[0])}" if colours else "",
                                  f"size {sizes[0]}" if sizes else ""]))


def _variant_question(text: str, product: dict) -> tuple[str, list[dict], list[str], list[str]] | None:
    variants = _variants(product)
    if not variants or trousers_kind(product) == "separate":
        return None                  # "Mình quần" options: top / trousers prices and stock are the AI's
    t = _key(text)
    if not t or _OTHER.search(t) or _PROPERTY.search(t) or mixed_size_question(text):
        return None
    price = bool(_PRICE.search(t)) and not _OFFER_WORDS.search(t)
    stock = bool(_STOCK.search(t))
    if price == stock:
        return None
    colours = _named_colours(text, [str(v["color"]) for v in variants if v.get("color")])
    sizes = _named_sizes(text, [str(v["size"]) for v in variants if v.get("size")], colours)
    if len(colours) > 1 or len(sizes) > 1 or _unmatched_option(text, colours, sizes):
        return None
    m = _COLOR.search(t)
    if m and not colours and m.group(1) not in ("nay", "kia", "nao", "gi", "khac"):
        return None                  # "màu vàng còn không": a colour it does not come in; the AI lists the colours
    m = _SIZES.search(t)
    if m and not sizes and m.group(1) not in {_size_key(v["size"]) for v in variants if v.get("size")}:
        return None
    return ("price" if price else "stock"), variants, colours, sizes


def _stock_line(variants: list[dict], colours: list[str], sizes: list[str]) -> str | None:
    if all(_stock(v) is None for v in variants):
        return None
    match = [v for v in variants if (not colours or _same(v.get("color"), colours[0]))
             and (not sizes or _same(v.get("size"), sizes[0]))]
    if not match:
        return None
    label = _label(colours, sizes)
    if not label:
        return ANY_IN_STOCK_LINE if any(_stock(v) for v in variants) else None
    if any(_stock(v) for v in match):
        if sizes and not colours:
            other = [_colour(v.get("color")) for v in match if _stock(v)]
            if len({_key(c) for c in other if c}) > 1 and len({_key(v["color"]) for v in match if v.get("color")}) > 1:
                return IN_STOCK_COLOURS_LINE.replace("{others}", _listing(other)).replace("{label}", label)
        if colours and not sizes:
            other = [v.get("size") for v in match if _stock(v)]
            if len({_key(s) for s in other if s}) > 1 and len({_key(v["size"]) for v in match if v.get("size")}) > 1:
                return IN_STOCK_SIZES_LINE.replace("{others}", _listing(other)).replace("{label}", label)
        return IN_STOCK_LINE.replace("{label}", label)
    if any(_stock(v) is None for v in match):
        return None                  # not known for every matching option: never said sold out on a guess
    if colours:
        other = [v.get("size") for v in variants if _same(v.get("color"), colours[0]) and _stock(v)
                 and not (sizes and _same(v.get("size"), sizes[0]))]
        if other:
            colour = f"màu {_colour(colours[0])} " if sizes else ""
            return (OUT_SIZES_LINE.replace("{colour}", colour).replace("{others}", _listing(other))
                    .replace("{label}", label))
    if sizes:
        other = [_colour(v.get("color")) for v in variants if _same(v.get("size"), sizes[0]) and _stock(v)
                 and not (colours and _same(v.get("color"), colours[0]))]
        if other:
            size = f"size {sizes[0]} " if colours else ""
            return (OUT_COLOURS_LINE.replace("{size}", size).replace("{others}", _listing(other))
                    .replace("{label}", label))
    if colours and not sizes:
        other = [_colour(v.get("color")) for v in variants if _stock(v) and not _same(v.get("color"), colours[0])]
        if other:
            return (OUT_COLOURS_LINE.replace("{size}", "").replace("{others}", _listing(other))
                    .replace("{label}", label))
    if sizes and not colours:
        other = [v.get("size") for v in variants if _stock(v) and not _same(v.get("size"), sizes[0])]
        if other:
            return (OUT_SIZES_LINE.replace("{colour}", "").replace("{others}", _listing(other))
                    .replace("{label}", label))
    return OUT_CART_LINE.replace("{label}", label)


def _money(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _price_line(variants: list[dict], colours: list[str], sizes: list[str]) -> str | None:
    """The page price of the asked option(s) (sale price, else list price), a range when the options in stock differ,
    or None: one price for every option with nothing named (the product's price is that price: the AI says it)."""
    match = [v for v in variants if (not colours or _same(v.get("color"), colours[0]))
             and (not sizes or _same(v.get("size"), sizes[0]))]
    if not match:
        return None
    live = [v for v in match if _stock(v) is not False]
    if not live:
        return _stock_line(variants, colours, sizes)      # the price of an option that is sold out
    pay = lambda v: rounded_thousand(_money(v.get("sale_price")) or _money(v.get("price")) or 0)  # noqa: E731
    priced = [v for v in live if pay(v)]
    prices = sorted({pay(v) for v in priced})
    if not prices:
        return None
    label = _label(colours, sizes)
    if len(prices) == 1:
        if not label:
            return None
        listed = {rounded_thousand(v["price"]) for v in priced if _money(v.get("price"))}
        high = next(iter(listed)) if len(listed) == 1 and all(_money(v.get("price")) for v in priced) else None
        if high is not None and high > prices[0]:
            line = PRICE_FROM_LIST_LINE.replace("{listed}", price_words(high))
        else:
            line = PRICE_LINE
        return line.replace("{label}", label).replace("{amount}", price_words(prices[0]))

    def differs(within: str) -> bool:
        groups: dict[str, set[int]] = {}
        for v in priced:
            groups.setdefault(_key(v.get(within) or ""), set()).add(pay(v))
        return any(len(g) > 1 for g in groups.values())
    by_size, by_colour = differs("color"), differs("size")
    what = "size" if by_size and not by_colour else "màu" if by_colour and not by_size else "màu với size"
    return (RANGE_LINE.replace("{label}", label or "mẫu này").replace("{what}", what)
            .replace("{low}", price_words(prices[0])).replace("{high}", price_words(prices[-1])))


def variant_reply(text: str, product: dict | None, used: Iterable[str] = (),
                  other_names: Iterable[str] = ()) -> tuple[str, str] | None:
    """('stock' | 'price', the line) for a comment asking only the stock or the price of a colour / size option of the
    product on air, from its synced variants; None leaves the comment to the AI (also a comment about another product,
    or a line said lately: ``used``)."""
    asked = _variant_question(text, product) if product else None
    if asked is None or about_another_product(text, product, other_names):
        return None
    intent, variants, colours, sizes = asked
    line = _stock_line(variants, colours, sizes) if intent == "stock" else _price_line(variants, colours, sizes)
    return (intent, line) if line and _pick([line], used) else None
