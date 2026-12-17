"""Size advice computed in code from the viewer's body and the product's size chart (the rules of
sarae-ai-live-studio, PM 9-15 Dec 2026, taken from real lives).

* The weight is required and picks the size: a height alone gets the weight asked for, never a size. The height only
  picks between two sizes when the weight falls between them. No size is moved down for a short viewer just over a
  weight mark: a real host never did, and on loose tops and short skirts it only made the fit tight.
* The length is said only when the viewer asks about it ("có dài không", "có ngắn không", "cộc", "lửng", "lụt").
  Asked, a length that is off gets a kind way out, never "hơi ngắn / rộng hơn": too long -> "mình lên lai chút là vừa
  nha" (flared trousers: "mình mang giày có đế"); too short -> the next, longer size is offered, or past the longest
  size the honest "hơi lửng" (trousers: "tầm đến mắt cá"; a top: "ngắn hơn chút"). A length question with a height and
  no weight is answered from the chart's heights, then the weight is asked.
* The chart may list the waist and the bust. The weight still picks the size; a waist or bust bigger than that size's
  is only a kind note. A product the shop set to size by the waist (cloth that does not stretch, ``size_by =
  "waist"``) lets the viewer's waist decide; without a weight the waist picks the size on a chart that lists it.
* A weight or height said in the viewer's earlier comment answers only a question about her own size or fit, not
  "vải quần dày k" (live 11 Dec 2026).

The result carries ``cau_mau``: the size answer in the shop's words, which the AI says as it is (comparing ranges is
where models slip). ``ly_do`` is the seller's note and is never said.
"""
from __future__ import annotations

import re
import unicodedata

_UNIT = r"(?:kg|kí|ki|ký|ky|kf|kq|cân|can|c)(?![^\W\d_])"
# the unit typed first (real live 11 Dec 2026): "Kg53", "kg 53", "M55 kg53", "M55kg53" (1m55, 53 kg). Not after
# another number ("50 kg 158", "m50kg 160": that kg belongs to the number before it).
_UNIT_FIRST = (
    re.compile(r"(?:(?<![\w.,])(?<!\d\s)|(?<=m\d\s)|(?<=m\d\d\s))kg\s*(\d{2,3})(?:[.,](\d))?"
               r"(?!\d|[.,]\d|\s*(?:cm|k|tuổi|tuoi)(?![^\W\d_]))"),
    re.compile(r"(?:(?<=m\d)|(?<=m\d\d))kg(\d{2,3})(?:[.,](\d))?(?!\d|[.,]\d|\s*(?:cm|k|tuổi|tuoi)(?![^\W\d_]))"),
)
# body measures other than height and weight (read on the text without accents): "eo 73", "v2 70", "vòng 1 95". A
# number with a weight unit is the weight ("eo 52kg"). Bare "hông" is the Southern "không" ("có vừa hong 52kg ạ"), not
# the hip: only "vòng hông" is.
_NOT_KG = r"(?!\s*(?:kg|ki|ky|kf|kq|can|c)(?![^\W\d_]))"
_OTHER = (("bust", re.compile(r"\b(?:vong\s*1|v1|vong\s*nguc|nguc)\s*(?:khoang\s*)?(\d{2,3})(?!\d|[.,]\d)" + _NOT_KG)),
          ("waist", re.compile(r"\b(?:vong\s*2|v2|vong\s*eo|eo)\s*(?:khoang\s*)?(\d{2,3})(?!\d|[.,]\d)" + _NOT_KG)),
          ("hip", re.compile(r"\b(?:vong\s*3|v3|vong\s*mong|mong|vong\s*hong)\s*(?:khoang\s*)?(\d{2,3})(?!\d|[.,]\d)"
                             + _NOT_KG)))

# A comment (without accents) about the viewer's own size or fit, which her earlier weight / height answers: "vậy mặc
# L được không", "size nào", "có chật không", "mặc có dài không". Questions about the fabric, colour, price, stock or
# shipping are not (real live 11 Dec 2026: "vải quần dày k c" got "cân nặng đó thì size M").
_SIZE_WORD = r"(?:size|sz|sai|zai|siz)"
_SIZE_LABEL = r"(?:xxl|2xl|3xl|xl|xs|s|m|l)"
_NO = r"(?:khong|k|ko|kh|hk|hong|hem|khum|hok|ha|chu|ne)"
_LONG = r"(?<!quan )(?<!ao )(?<!tay )(?<!vay )(?<!dam )(?:dai|ngan|coc|lut)"     # not "quần dài" (long trousers)
_FIT_Q = re.compile(
    rf"\b{_SIZE_WORD}\s+(?:gi|nao|j|bao nhieu|bn|may|nho|lon|to)\b|\bco nao\b"
    rf"|\b(?:mac|lay|chon|dat)\s+(?:{_SIZE_WORD}|co\s+(?:nao|gi|j))\b"
    rf"|\b(?:mac|lay|chon|{_SIZE_WORD})\s*{_SIZE_LABEL}\b(?!\s?\d)"
    rf"|\b{_SIZE_LABEL}\s+(?:duoc|dc|vua|co vua|hop|chat|rong|om|ok|oke|on|thi sao)\b"
    rf"|\b{_SIZE_LABEL}\s+(?:hay|hoac|voi)\s+{_SIZE_LABEL}\b"
    rf"|\bmac\s+(?:duoc|dc|vua|sao|nao|gi|j|ok|oke|on|co\s+(?:vua|duoc|dc|ok|dai|ngan|chat|rong|kich|bi))\b"
    rf"|\b(?:co|bi|se|thi|hoi|qua)\s+(?:bi\s+)?(?:chat|rong|kich|om|dai|ngan|coc|lut|vua)\b"
    rf"|\b(?:chat|rong|kich|vua|{_LONG})\s+(?:{_NO}|qua)\b"
    rf"|\b(?:vua|chat|rong|kich|{_LONG})\s*\??\s*$"
    rf"|\btu van\b|\btv\s+(?:{_SIZE_WORD}|giup|dum|cho)\b")
_NOT_FIT_Q = re.compile(
    rf"\b(?:vai|chat lieu|chat vai|chat luong|xuyen|co gian|phai mau|ra mau|gia|tien"
    rf"|con\s+(?:{_SIZE_WORD}|mau|hang|{_NO})|het\s+(?:{_SIZE_WORD}|hang)"
    rf"|dai\s*(?:bao nhieu|bn|bnhieu|may|nhieu|nhiu)|bao nhieu cm)\b")
# "lung" is "lửng"; "quần lưng cao" / "cạp lưng" (the waistband) and "quần lửng" (the garment) do not ask it
_ASKS_LENGTH = re.compile(r"\b(?:dai|ngan|coc|lut)\b|(?<!quan )(?<!cap )\blung\b")
# "Sai L rộng ko ci", "có bị rộng không ạ", "mặc vừa không" (lives 12/14 Dec 2026): the fit of the size the weight picks.
# Owner: a weight inside that size's range is "vừa", nothing more ("hơi rộng" is never added).
_ASKS_FIT = re.compile(r"\b(?:rong|chat|vua|kich|om)\b")
# "C lùi ra e xem có dài k", "xoay lại e xem": the host is asked to move. Never answered with only the size again from
# an earlier comment (live 11 Dec 2026); a length asked with it is answered.
_ASKS_MOVE = re.compile(r"\b(?:lui|xoay|quay)\s*(?:ra|lai|sau|nguoi|di|xa|ngang)?\b|\bdung\s+(?:xa|ra)\b"
                        r"|\bra\s+xa\b|\bcho\s+(?:(?:e|em|minh|chi|c|tui|toi)\s+)?xem\b")
_GARMENT_LENGTH = re.compile(r"\b(?:quan|ao|vay|dam|tay|ong)\s+dai\s*(?:bao nhieu|bn|bnhieu|may|nhieu)\b")
# the chart size the viewer asks about: "muốn mặc s dc k", "lấy M nha", "M có dài không", "S cao155 có bị dài quần"
# "m có 52kg", "m có size L không": that "m" is "mình", not size M; a size named with a size word wins
_ASKED_SIZE = (re.compile(rf"\b(?:mac|lay|size|sz|sai|zai|siz)\s*({_SIZE_LABEL})\b(?!\s?\d)"),
               re.compile(rf"\b({_SIZE_LABEL})\s+(?:so|duoc|dc|co|bi|thi|vua|rong|chat)\b"
                          r"(?<!\bm co)|\bm\s+co\b(?!\s+(?:\d|size|sz|sai|cao|can|nang|eo|vong|nguc))"),
               re.compile(r"^\s*(xxl|2xl|3xl|xl|xs|s|l)\s+(?=cao\s*\d)"))

ASK_WEIGHT = "Mình cho shop xin thêm cân nặng để shop tư vấn chính xác nha."
ASK_WAIST = " Mình cho shop xin thêm vòng eo để shop tư vấn chuẩn hơn nha."


def _fold(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def _base(ch: str) -> str:
    return "d" if ch == "đ" else unicodedata.normalize("NFD", ch)[0]


def _plain(text: str) -> str:
    """``_fold`` without accents, character for character (an offset in one is the same in the other)."""
    return "".join(_base(ch) for ch in _fold(text))


def _unit_first(text: str) -> str:
    """'kg53' -> ' 53kg ', 'M55kg53' -> 'm55 53kg ' (the shape the weight patterns read)."""
    for pattern in _UNIT_FIRST:
        text = pattern.sub(lambda m: f" {m.group(1)}{'.' + m.group(2) if m.group(2) else ''}kg ", text)
    return text


def parse_measures(text: str) -> dict:
    """Height (cm), weight (kg), waist, bust and hip (cm) written the way viewers type them. A number that is not
    clearly one of them is left alone."""
    t = re.sub(r"(?<!\d)1\s*m[eé]t\s*(\d{1,2})(?!\d)", r"1m\1", _unit_first(_fold(text)))   # "1 mét 58"
    plain = "".join(_base(ch) for ch in t)
    found: dict = {"height": None, "weight": None, "waist": None, "bust": None, "hip": None}
    spans: list[tuple[int, int]] = []
    for kind, pattern in _OTHER:
        for match in pattern.finditer(plain):
            if any(match.start() < b and a < match.end() for a, b in spans):
                continue
            if found[kind] is None:
                found[kind] = float(match.group(1))
            spans.append(match.span())
    # the waist / bust / hip are blanked out (offsets kept), so "eo 70 52kg" never reads "70 52kg" as one weight and
    # the answer does not depend on the order ("52kg eo 70")
    for a, b in spans:
        t = t[:a] + " " * (b - a) + t[b:]
    found["height"], found["weight"] = _height_weight(t, [])
    return found


def parse_body(text: str) -> tuple[int | None, float | None]:
    """Height (cm) and weight (kg): 'M52,44kg', '1m6 50kg', '1’58', 'cao 162', 'M56nang55kg', '1 m53.50kg', '50kg-m55',
    'M55kg53', 'Kg53'. A waist or bust ('eo 65') is never read as either."""
    found = parse_measures(text)
    return found["height"], found["weight"]


def _height_weight(t: str, spans: list[tuple[int, int]]) -> tuple[int | None, float | None]:
    height = weight = None

    def free(match: re.Match) -> bool:
        return all(match.end() <= a or match.start() >= b for a, b in spans)

    def take_height(match: re.Match, digits: str) -> None:
        nonlocal height
        value = 100 + int(digits.ljust(2, "0")) if len(digits) <= 2 else int(digits)
        if height is None and 130 <= value <= 199:
            height = value
            spans.append(match.span())

    # 1m6, 1m60, 1 m 50, 1’58, 1.6 (not 1.6kg / 1.6tr); "cao1m55" has no word break before the 1
    for match in re.finditer(r"(?<!\d)1\s*(?:m|[’'.,])\s*(\d{1,2})(?![\d])(?!\s*(?:kg|k\b|tr|triệu|cân))", t):
        if free(match):
            take_height(match, match.group(1))
    # cao 162 / cao155 / 158 cm
    for match in re.finditer(r"(?:cao\s*(\d{3})(?!\d))|(?:(?<!\d)(\d{3})\s*cm)", t):
        if free(match):
            take_height(match, match.group(1) or match.group(2))
    # m52, M 55, -m55: 'm' then 2 digits that are not a weight ('size M 50kg' is a size and a weight). One digit is
    # read next to a weight ('M6 50kg'); alone only m4-m6 typed with no space and not after a size word ('m5 mặc vừa
    # k' is 1m50, PM 4 Dec 2026): 'M7 có dài k' may be 1m70 or mẫu 7, 'size m 5' is a size (sarae-ai-live-studio).
    has_weight = bool(re.search(r"(?<!\d)\d{2,3}(?:[.,]\d)?\s*" + _UNIT + r"|(?:nặng|nang|năng)\s*\d{2}", t))
    pattern = (r"(?<![^\W\d_])m\s?(\d{1,2})(?![\d])" if has_weight else
               r"(?<![^\W\d_])m\s?([3-9]\d)(?![\d])|(?<![^\W\d_])(?<!size )(?<!sz )(?<!sai )m([4-6])(?![\w.,])")
    for match in re.finditer(r"(?:" + pattern + r")(?!\s*" + _UNIT + ")", t):
        if free(match):
            take_height(match, match.group(1) or match.group(2))
    # weight with a unit: 44kg, 45ki, 52 ky, 62 cân, 48 49kg (the larger), 55kf; "170 60kg" is a height and a weight
    for match in re.finditer(r"(?<!\d)(\d{2,3}(?:[.,]\d)?)\s*(?:-?\s*(\d{2,3})\s*)?" + _UNIT, t):
        first, second = float(match.group(1).replace(",", ".")), match.group(2)
        span = match.span() if not second or 25 <= first <= float(second) else (match.start(2), match.end())
        if all(span[1] <= a or span[0] >= b for a, b in spans):
            value = float((second or match.group(1)).replace(",", "."))
            if weight is None and 25 <= value <= 150:
                weight = value
                spans.append(span)
    # nặng 57 / nang55
    if weight is None:
        match = re.search(r"(?:nặng|nang|năng)\s*(\d{2,3})(?!\d)", t)
        if match and free(match) and 25 <= int(match.group(1)) <= 150:
            weight = float(match.group(1))
            spans.append(match.span())
    if height is not None and weight is None:
        # '1m6-53', 'M62 57', '152..60kg' handled above; with a height given, a bare 2-digit number is the weight,
        # also '70k' (with a height, not a price).
        for match in re.finditer(r"(?<![\d.,])(\d{2})(?:k(?![^\W\d_]))?(?![\d.,]\d)", t):
            if free(match) and 30 <= int(match.group(1)) <= 120:
                weight = float(match.group(1))
                break
    if weight is not None and height is None:
        # '165 năng 65 kg', '152..60kg': a bare 3-digit number next to a weight is the height.
        for match in re.finditer(r"(?<![\d.,])(1[3-9]\d)(?![\d])(?!\s*(?:k|tr|đ|d\b|nghìn|ngàn))", t):
            if free(match):
                take_height(match, match.group(1))
                break
    return height, weight


def _words(pattern: re.Pattern, text: str, *, not_said: tuple[str, ...]) -> bool:
    """``pattern`` found in ``text`` without accents, except where the viewer typed one of ``not_said`` with its
    accents ("lưng" is not "lửng", "chất" is not "chật")."""
    folded = _fold(text)
    return any(folded[m.start():m.end()] not in not_said for m in pattern.finditer(_plain(text)))


def asks_length(text: str) -> bool:
    return _words(_ASKS_LENGTH, text, not_said=("lưng",))


def asks_own_fit(text: str) -> bool:
    """The comment asks about the viewer's own size or fit (see ``_FIT_Q``)."""
    plain = _plain(text)
    return bool(_FIT_Q.search(plain)) and not _NOT_FIT_Q.search(plain)


def _asks_garment_length(text: str) -> bool:
    """'quần dài bn', 'áo dài bao nhiêu': the garment's length in the chart, not whether it runs long on the viewer."""
    return bool(_GARMENT_LENGTH.search(_plain(text)))


def _number(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _kg(value: float) -> str:
    return f"{value:g}kg"


def _cm(value: float) -> str:
    return f"1m{int(value) - 100:02d}" if 100 <= value < 200 else f"{value:g}cm"


def _span(row: dict, name: str, *, open_ends: bool):
    """(low, high) of a chart column; None when the row has none; False when it is invalid."""
    low, high = _number(row.get(f"{name}_min")), _number(row.get(f"{name}_max"))
    if low is None and high is None:
        return None
    if (low is None or high is None) and not open_ends:
        return None
    if low is not None and high is not None and low > high:
        return False
    return (low, high)


def _chart(sizes) -> list[dict] | None:
    """The chart's rows (weight and height ranges; the waist and the bust may have an open end: 'eo dưới 70'), sorted by
    weight (or by waist on a chart without weights); None when a row is invalid."""
    rows = []
    for row in sizes if isinstance(sizes, list) else []:
        if not isinstance(row, dict) or not str(row.get("size") or "").strip():
            return None
        item = {"size": str(row["size"]).strip(), "note": str(row.get("note") or "").strip() or None}
        for name, key, open_ends in (("weight", "w", False), ("height", "h", False), ("waist", "waist", True),
                                     ("bust", "bust", True)):
            value = _span(row, name, open_ends=open_ends)
            if value is False:
                return None
            item[key] = value
        rows.append(item)
    if not rows:
        return None
    if all(r["w"] for r in rows):
        rows.sort(key=lambda r: r["w"])
    elif all(r["waist"] for r in rows):
        rows.sort(key=lambda r: (r["waist"][0] or 0, r["waist"][1] or 0))
    return rows


def _rows(sizes) -> list[dict] | None:
    """The chart sorted by weight, when every row has a weight range; otherwise None (nothing safe to compute)."""
    rows = _chart(sizes)
    return rows if rows and all(r["w"] for r in rows) else None


def _in(span, value) -> bool:
    return bool(span) and (span[0] is None or value >= span[0]) and (span[1] is None or value <= span[1])


def garment_of(comment: str = "", name: str = "", description: str = "") -> dict:
    """What the length words are about (PM 15 Dec 2026): the garment the viewer names, then the product's name (an
    'Áo khoác' stays a top), then its description ('set thể thao' says nothing; 'quần ống loe' in it does). A top or
    a skirt is never 'tầm đến mắt cá'; a set of a top and a skirt has no trousers."""
    asked, own_name = _plain(comment), _plain(name)
    own = _plain(f"{name} {description}")
    named = own_name if re.search(r"\b(?:quan|vay|dam|ao)\b", own_name) else own
    top_named = bool(re.search(r"\b(?:ao|tay)\b", asked))
    skirt_named = re.search(r"\b(vay|dam)\b", asked)
    has_trousers = bool(re.search(r"\bquan\b", named)) or bool(re.search(r"\bquan\b", asked))
    own_skirt = None if has_trousers else re.search(r"\b(vay|dam)\b", named)
    trousers = has_trousers and not top_named and not skirt_named
    skirt = None if top_named or trousers else (skirt_named or own_skirt)
    bottoms = trousers or skirt is not None
    top = top_named or (not bottoms and bool(re.search(r"\bao\b", own_name)) and not has_trousers and not own_skirt)
    return {"trousers": trousers, "flared": trousers and "ong loe" in own, "top": top,
            "skirt": ("đầm" if skirt.group(1) == "dam" else "váy") if skirt else None, "bottoms": bottoms}


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


class _Length:
    """How each size's length sits on the viewer's height, and what to say about it."""

    def __init__(self, rows: list[dict], height: float | None, garment: dict | None):
        self.rows, self.height = rows, height
        self.labels = [r["size"] for r in rows]
        self.garment = garment or garment_of()

    def span(self, size: str):
        return next((r["h"] for r in self.rows if r["size"] == size), None)

    def runs(self, size: str) -> int | None:
        """-1: the size runs long for the viewer's height, 1: short, 0: the length fits; None: nothing to say."""
        h = self.span(size)
        if self.height is None or h is None:
            return None
        return -1 if self.height < h[0] else (1 if self.height > h[1] else 0)

    def way_out(self, size: str, sign: int) -> str:
        """A length that runs long (-1) or short (1) in ``size``, said kindly: a clause without its full stop. Never
        "hơi ngắn / hơi dài / rộng hơn" (the viewer hesitates and does not buy), only the way out; no praise where there
        is none; only the chart's own sizes and general wear advice, never a shop service."""
        g = self.garment
        if sign < 0:
            if g["flared"]:                         # flared trousers: a sole, not a shorter hem
                return "mình mang giày có đế là vừa đẹp nha"
            if g["bottoms"]:
                return "mình lên lai chút là vừa nha"
            return "áo mặc vào sẽ hơi dài chút nha" if g["top"] else "mặc vào sẽ hơi dài chút nha"
        i = self.labels.index(size) if size in self.labels else -1
        nxt = self.labels[i + 1] if 0 <= i < len(self.labels) - 1 else None
        if nxt and self.span(nxt) and self.span(size) and self.span(nxt)[1] > self.span(size)[1]:
            # an offer, not advice: "lấy size M" would advise a size the weight does not pick
            return f"cần dài hơn thì có size {nxt} dài hơn chút nha"
        if g["trousers"]:
            return "quần mặc vào sẽ hơi lửng, tầm đến mắt cá nha"
        if g["skirt"]:
            return f"{g['skirt']} mặc vào sẽ hơi lửng chút nha"
        if g["top"]:
            return "áo mặc vào sẽ ngắn hơn chút nha"
        return "mặc vào sẽ hơi lửng chút nha"      # the garment is not known: no word for it

    def remark(self, size: str) -> str:
        """The length of ``size`` for a viewer who asked about it: ' Mình cao 1m55 thì mặc độ dài vừa nha.' or the way
        out in a sentence of its own; '' when there is nothing to say."""
        sign = self.runs(size)
        if sign is None:
            return ""
        if not sign:
            return f" Mình cao {_cm(self.height)} thì mặc độ dài vừa nha."
        return f" {_cap(self.way_out(size, sign))}."

    def of_size(self, size: str, fit: str) -> str:
        """'thì size M độ dài vừa, có điều sẽ rộng hơn size S đó.': the clause after 'Mình cao 1m62 '."""
        sign = self.runs(size)
        if sign:
            return f"thì size {size}, {self.way_out(size, sign)}."
        if size != fit and size in self.labels and fit in self.labels:
            wider = "rộng" if self.labels.index(size) > self.labels.index(fit) else "chật"
            return f"thì size {size} độ dài vừa, có điều sẽ {wider} hơn size {fit} đó."
        return f"thì size {size} độ dài vừa nha."

    def from_height(self, asked: str | None) -> str | None:
        """A length question with a height and no weight, from the chart's heights ("Mình cao 1m50 thì size S độ dài
        vừa nha."); None when a row has no height or the height falls between two rows (the weight decides)."""
        if self.height is None or not all(self.span(s) for s in self.labels):
            return None
        lead = f"Mình cao {_cm(self.height)}"
        if asked in self.labels:
            sign = self.runs(asked)
            return (f"{lead} thì size {asked} độ dài vừa nha." if not sign
                    else f"{lead} thì size {asked}, {self.way_out(asked, sign)}.")
        fits = [s for s in self.labels if self.span(s)[0] <= self.height <= self.span(s)[1]]
        if fits:
            return f"{lead} thì size {' với size '.join(fits)} độ dài {'đều ' if len(fits) > 1 else ''}vừa nha."
        if self.height < min(self.span(s)[0] for s in self.labels):
            return f"{lead} thì {self.way_out(self.labels[0], -1)}."
        if self.height > max(self.span(s)[1] for s in self.labels):
            return f"{lead} thì {self.way_out(self.labels[-1], 1)}."
        return None


def _notes(row: dict, waist: float | None, bust: float | None) -> str:
    """The weight picked ``row``; a waist or bust bigger than that size's is said kindly, a smaller waist gets the way
    out (taken in). PM 15 Dec 2026: weight first, the waist and bust are only notes."""
    out = ""
    for key, part, given in (("waist", "eo", waist), ("bust", "ngực", bust)):
        limits = row.get(key)
        if given is None or not limits:
            continue
        if limits[1] is not None and given > limits[1]:
            out += f" Phần {part} mặc sẽ ôm hơn chút nha."
        elif key == "waist" and limits[0] is not None and given < limits[0]:
            out += " Eo nhỏ hơn thì mình bóp eo lại chút là vừa nha."
    return out


def _by_waist(rows: list[dict], height, weight, waist: float, bust, *, length: _Length, length_asked: bool,
              asked: str | None) -> dict | None:
    """The waist picks the size (a product sized by the waist, or no weight on a chart that lists it). A bust too big
    for that size takes the bigger size the bust fits and the waist is taken in ("V1 95 eo 72 thì L, bóp eo lại");
    past the biggest waist the honest no. Real lives 14-15 Dec 2026, váy dạ tweed."""
    say = f"Eo {waist:g}"
    candidates = [r for r in rows if _in(r["waist"], waist)]
    if bust is not None and len(candidates) == 1:
        busts = [r for r in rows if r["bust"] and _in(r["bust"], bust)]
        if not _in(candidates[0]["bust"], bust) and len(busts) == 1 and rows.index(busts[0]) > rows.index(candidates[0]):
            s = busts[0]["size"]
            return {"size": s, "chon_theo": "vong_eo",
                    "ly_do": f"{s} · eo {waist:g} thuộc {candidates[0]['size']}, ngực {bust:g} cần {s}",
                    "cau_mau": f"{say} vòng một {bust:g} thì size {s} nha, eo rộng thì mình bóp eo lại chút là vừa nha."}
    if not candidates:
        lows = [r["waist"][0] for r in rows]
        highs = [r["waist"][1] for r in rows]
        if None not in highs and waist > max(highs):
            return {"ngoai_bang": "eo_lon_hon", "ly_do": f"eo {waist:g} lớn hơn bảng size (đến {max(highs):g})",
                    "cau_mau": f"{say} thì mẫu này chưa có size vừa rồi, mình xem thêm mẫu khác trong giỏ nha."}
        if None not in lows and waist < min(lows):
            return {"ngoai_bang": "eo_nho_hon", "ly_do": f"eo {waist:g} nhỏ hơn bảng size (từ {min(lows):g})",
                    "cau_mau": f"{say} thì nhỏ hơn bảng size của mẫu này, mua về mình bóp eo lại chút nha."}
        below = [r for r in rows if r["waist"][1] is not None and r["waist"][1] < waist]
        above = [r for r in rows if r["waist"][0] is not None and r["waist"][0] > waist]
        if below and above:
            x, y = below[-1]["size"], above[0]["size"]
            return {"size": [x, y], "chon_theo": "vong_eo", "ly_do": f"eo {waist:g} giữa {x} và {y}",
                    "cau_mau": f"{say} thì nằm giữa size {x} với size {y}, mình thích mặc ôm hay mặc rộng thì nói "
                               "shop nha."}
        return None
    given = {"w": weight, "h": height, "bust": bust}
    filtered = [r for r in candidates if all(v is None or not r[k] or _in(r[k], v) for k, v in given.items())]
    differs = []
    if not filtered:
        filtered = candidates
        differs = [k for k, v in given.items() if v is not None and not any(not r[k] or _in(r[k], v) for r in candidates)]
    if len(filtered) > 1:
        x, y = filtered[0]["size"], filtered[1]["size"]
        return {"size": [x, y], "chon_theo": "vong_eo", "ly_do": f"eo {waist:g} thuộc cả {x} và {y}",
                "cau_mau": f"{say} thì nằm giữa size {x} với size {y}, thích mặc ôm thì tham khảo size {x}, "
                           f"thích rộng rãi thì tham khảo size {y} nha."}
    s = filtered[0]["size"]
    result = {"size": s, "chon_theo": "vong_eo", "ly_do": f"{s} · eo {waist:g} thuộc {s}"}
    if "w" in differs:                                # sized by the waist: the weight would say another size
        line = f"{say} thì size {s} nha, mẫu này chọn size theo vòng eo."
        result["ly_do"] += f" · {_kg(weight)} không thuộc {s}"
    elif weight is not None:
        line = f"Mình {_kg(weight)} eo {waist:g} thì size {s} nha."
    else:
        line = f"{say} thì size {s} nha."
    if asked and asked != s and asked in length.labels:
        line += f" Size {asked} thì sẽ {'chật' if length.labels.index(asked) < length.labels.index(s) else 'rộng'} hơn đó."
    if length_asked and set(differs) <= {"h"}:
        line += length.remark(s)
    result["cau_mau"] = line
    return result


def _size_line(result: dict, s: str, weight: float, *, fit_asked: bool = False, notes: str = "") -> str:
    """'Mình 52kg mặc size M nha.'; asked whether it fits ('Sai L rộng ko', 'mặc L được không'): 'Mình 58kg mặc size L
    là vừa nha.'; another size asked: 'Mình 53kg mặc size M nha. Size L thì sẽ rộng hơn đó.' (lives 12/14 Dec 2026)."""
    verdict, wanted = result.get("so_voi_size_vua"), result.get("size_khach_hoi")
    if fit_asked and not notes and verdict in ("vua", None):
        # owner 14 Dec 2026: "vừa" answers a fit question only, and not before a note that it is tight somewhere
        return f"Mình {_kg(weight)} mặc size {s} là vừa nha."
    line = f"Mình {_kg(weight)} mặc size {s} nha."
    if verdict in ("nho_hon", "lon_hon"):
        line += f" Size {wanted} thì sẽ {'chật' if verdict == 'nho_hon' else 'rộng'} hơn đó."
    return line


def _compare(result: dict, rows: list[dict], wanted: str | None) -> dict:
    """'mặc S được không': the answer is about S, compared with the size that fits."""
    if not wanted or not result.get("size"):
        return result
    labels = [row["size"].casefold() for row in rows]
    if wanted.casefold() not in labels:
        return result
    fit = result["size"] if isinstance(result["size"], list) else [result["size"]]
    place = [labels.index(size.casefold()) for size in fit]
    at = labels.index(wanted.casefold())
    result["size_khach_hoi"] = wanted
    result["so_voi_size_vua"] = "vua" if min(place) <= at <= max(place) else "nho_hon" if at < min(place) else "lon_hon"
    result["ly_do"] += f" · khách hỏi {wanted}: " + {"vua": "vừa", "nho_hon": "nhỏ hơn",
                                                   "lon_hon": "lớn hơn"}[result["so_voi_size_vua"]]
    return result


def advise(sizes, height: float | None, weight: float | None, *, length_asked: bool = False,
           waist: float | None = None, bust: float | None = None, size_by: str = "weight", asked: str | None = None,
           garment: dict | None = None, from_earlier: bool = False, fit_asked: bool = False,
           move_asked: bool = False) -> dict | None:
    """The size for this viewer, or None when the chart or the numbers are not enough to compute it safely.

    Result: size (or sizes for a choice), cau_mau (the answer to say), dan_them ('dai' / 'ngan' / 'vua', only when the
    length is asked), ngoai_bang ('nang_hon' / 'nhe_hon' with the chart's limit, 'eo_lon_hon' / 'eo_nho_hon'),
    chon_theo 'vong_eo' when the waist picked the size, size_khach_hoi / so_voi_size_vua for an asked size, and ly_do
    for the seller (never said to the viewer). No measurements of the clothes: said on LIVE they made the answer long.
    """
    chart = _chart(sizes)
    if not chart:
        return None
    length = _Length(chart, height, garment)
    waist_chart = all(r["waist"] for r in chart)
    if waist is not None and waist_chart and (weight is None or size_by == "waist"):
        return _by_waist(chart, height, weight, waist, bust, length=length, length_asked=length_asked, asked=asked)
    rows = _rows(sizes)
    if not rows or weight is None:
        return None
    if weight > rows[-1]["w"][1]:
        top = rows[-1]["w"][1]
        return {"ngoai_bang": "nang_hon", "bang_den_kg": top, "ly_do": f"{_kg(weight)} nặng hơn bảng size (đến {_kg(top)})",
                "cau_mau": f"Mẫu này có size đến {_kg(top)} thôi ạ."}
    if weight < rows[0]["w"][0]:
        low = rows[0]["w"][0]
        return {"ngoai_bang": "nhe_hon", "bang_tu_kg": low, "ly_do": f"{_kg(weight)} nhẹ hơn bảng size (từ {_kg(low)})",
                "cau_mau": f"Mẫu này có size từ {_kg(low)} thôi ạ."}
    use_height = height is not None and all(row["h"] for row in rows)
    fits = [i for i, row in enumerate(rows) if row["w"][0] <= weight <= row["w"][1]]
    if not fits:  # between two sizes: the chart has a gap there
        upper = next(i for i, row in enumerate(rows) if row["w"][0] > weight)
        fits = [upper - 1, upper]
    # sized by the waist and only a weight given: the weight's size, and the waist asked for
    ask_waist = ASK_WAIST if size_by == "waist" and waist_chart and waist is None else ""
    if len(fits) > 1:
        small, big = fits[0], fits[-1]
        others = {"waist": waist, "bust": bust}
        tie = [i for i in (small, big) if any(v is not None and rows[i][k] for k, v in others.items())
               and all(v is None or not rows[i][k] or _in(rows[i][k], v) for k, v in others.items())]
        if use_height:
            index = small if height <= rows[small]["h"][1] else big
            why = (f"{_kg(weight)} giữa {rows[small]['size']} và {rows[big]['size']}, cao {_cm(height)} "
                   f"hợp {rows[index]['size']}")
        elif len(tie) == 1:                           # the waist or bust breaks the tie between the weight's sizes
            index = tie[0]
            why = f"{_kg(weight)} giữa {rows[small]['size']} và {rows[big]['size']}, số đo hợp {rows[index]['size']}"
        else:
            x, y = rows[small]["size"], rows[big]["size"]
            result = {"size": [x, y], "ly_do": f"{_kg(weight)} nằm giữa {x} và {y}: nhỏ nếu thích ôm, lớn nếu thích rộng",
                      "cau_mau": f"Mình {_kg(weight)} mặc {x} hoặc {y} đều được, thích rộng thì lấy {y} nha.{ask_waist}"}
            both = all(rows[i]["w"][0] <= weight <= rows[i]["w"][1] for i in (small, big))
            if both and height is None and rows[small]["h"] and rows[big]["h"] and rows[small]["h"] != rows[big]["h"]:
                # the weight is in two sizes and their heights differ: the height picks, so it is asked for
                result["can_hoi_chieu_cao"] = True
                result["cau_mau"] = (f"Mình {_kg(weight)} thì nằm giữa size {x} với size {y}, mình cho shop xin chiều "
                                     "cao để shop tư vấn chuẩn hơn nha.")
            return _compare(result, rows, asked)
    else:
        index = fits[0]
        why = f"{_kg(weight)} thuộc {rows[index]['size']}"
    row = rows[index]
    s = row["size"]
    result = {"size": s}
    sign = length.runs(s) if use_height else None
    if sign is not None and length_asked:
        result["dan_them"] = "dai" if sign < 0 else "ngan" if sign > 0 else "vua"
    if sign:
        off = row["h"][0] - height if sign < 0 else height - row["h"][1]
        why += f" · cao {_cm(height)} {'thấp' if sign < 0 else 'cao'} hơn {s} {off:g}cm"
    result["ly_do"] = f"{s} · {why}"
    _compare(result, rows, asked)
    target = asked if length_asked and asked in length.labels else s
    if length_asked and use_height and length.runs(target) is not None and (target != s or from_earlier):
        # "Mặc m có dài không" after "M62-47kg" (live 14 Dec 2026): that size's length, not the earlier answer again;
        # a follow-up about the length gets its answer first ("Có ngắn k ạ", live 15 Dec 2026)
        head = "" if from_earlier else f"Mình {_kg(weight)} mặc size {s} nha. "
        result["cau_mau"] = f"{head}Mình cao {_cm(height)} {length.of_size(target, s)}"
        return result
    if move_asked and from_earlier:
        return None                  # only the size again: the AI answers the request to move (rule 6c)
    notes = _notes(row, waist, bust)
    line = _size_line(result, s, weight, fit_asked=fit_asked, notes=notes) + notes
    if length_asked:
        if use_height:
            line += length.remark(s)
        elif height is None and any(r["h"] for r in rows) and not notes:
            line += " Mình cho shop xin chiều cao để shop xem độ dài cho chuẩn nha."
    result["cau_mau"] = line + ask_waist
    return result


def advice_for(comment: str, history: list[dict] | None, sizes, *, size_by: str | None = None,
               product_name: str = "", product_description: str = "") -> dict | None:
    """Advice for this comment, taking a height or weight the same viewer gave in an earlier comment on this product.

    ``size_by``: 'waist' when the shop set the product to size by the waist; anything else is the weight."""
    size_by = "waist" if size_by == "waist" else "weight"
    found = parse_measures(comment)
    height, weight, waist, bust = found["height"], found["weight"], found["waist"], found["bust"]
    own = any(value is not None for value in found.values())
    if not own and (re.search(r"\d", comment) or not asks_own_fit(comment)):
        # 'đã săn 179k', 'vải quần dày k c': not about her size, even if this viewer gave a weight before
        return None
    for turn in reversed(history or []):
        if height is not None and weight is not None:
            break
        if not isinstance(turn, dict) or not turn.get("cung_mau_dang_live", True):
            continue
        h, w = parse_body(str(turn.get("khach") or ""))
        height = height if height is not None else h
        weight = weight if weight is not None else w
    chart = _chart(sizes)
    if not chart:
        return None
    rows = _rows(sizes)
    length_asked = asks_length(comment)
    wanted = asked_size(comment, chart)
    waist_led = waist is not None and all(r["waist"] for r in chart) and (weight is None or size_by == "waist")
    garment = garment_of(comment, product_name, product_description)
    if not waist_led and weight is None and height is None and any(found[k] is not None for k in ("waist", "bust", "hip")):
        # "Eo 75 cm ạ" on a chart without the waist (live 14 Dec 2026): ask for what the chart uses, no waist claim.
        # A product sized by the waist also asks the waist (real hosts: "chiều cao, cân nặng, eo", 15 Dec 2026).
        if not rows:
            return None
        words = "chiều cao cân nặng" if all(r["h"] for r in rows) else "cân nặng"
        if size_by == "waist" and all(r["waist"] for r in chart):
            words += " với vòng eo"
        return {"can_hoi_can_nang": True, "ly_do": "bảng size không dùng số đo khách gửi, cần cân nặng",
                "cau_mau": f"Mình cho shop xin {words} nha, shop tư vấn size liền cho."}
    if rows and not waist_led and weight is None and height is not None and not _asks_garment_length(comment):
        # Weight picks the size: from a height alone ('M7 muốn mặc s dc k') the AI once chose L by height. Ask instead
        # (PM 9 Dec 2026); a length question is answered from the chart's heights first (PM 14 Dec 2026). A garment's
        # length ('quần dài bn, em 1m75') is a chart question, not size advice: the AI answers it from the chart.
        advice = {"can_hoi_can_nang": True, "ly_do": f"chỉ có chiều cao {_cm(height)}, cần cân nặng để tư vấn size",
                  "cau_mau": ASK_WEIGHT}
        line = _Length(rows, height, garment).from_height(wanted) if length_asked else None
        if line:
            advice["cau_mau"] = f"{line} Mình cho shop xin thêm cân nặng để shop tư vấn size chuẩn ạ."
        return advice
    plain = _plain(comment)
    return advise(sizes, height, weight, length_asked=length_asked, waist=waist, bust=bust, size_by=size_by,
                  asked=wanted, garment=garment, from_earlier=found["height"] is None and found["weight"] is None,
                  fit_asked=_words(_ASKS_FIT, comment, not_said=("chất",)), move_asked=bool(_ASKS_MOVE.search(plain)))


def asked_size(comment: str, rows: list[dict] | None) -> str | None:
    """The chart size the viewer asks about: 'muốn mặc s dc k', 'mặc L có được', 'lấy M nha', 'M có dài không'."""
    plain = _plain(comment)
    match = next((m for m in (p.search(plain) for p in _ASKED_SIZE) if m), None)
    if not match or not rows:
        return None
    label = next((g for g in match.groups() if g), "m")      # the bare "m co" alternative has no group
    return next((row["size"] for row in rows if row["size"].casefold() == label), None)
