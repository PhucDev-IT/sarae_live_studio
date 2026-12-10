"""Size advice computed in code from the viewer's height and weight and the product's size chart.

The weight is required and picks the size (PM 9 Dec 2026, as in sarae-ai-live-studio): a height alone gets the weight
asked for, never a size. The height only picks between two sizes when the weight falls between them, and a height well
outside the size gets one gentle remark ("hơi dài", "hơi lửng"). No size is moved down for a short viewer just over a
weight mark: a real host never did, and on loose tops and short skirts it only made the fit tight. The AI only says the
result: comparing ranges is where models slip.
"""
from __future__ import annotations

import re
import unicodedata

# Only a height at least this far outside the advised size gets a remark; a few cm is not worth saying on air.
REMARK_CM = 5

_UNIT = r"(?:kg|kí|ki|ký|ky|kf|kq|cân|can|c)(?![^\W\d_])"
SIZE_TALK = re.compile(r"(?<![^\W\d_])(?:size|sz|sai|zai|siz|mặc|mac|vừa|vua|dài|dai|ngắn|ngan|lửng|rộng|chật)(?![^\W\d_])")
_ASKS_LENGTH = re.compile(r"(?<![^\W\d_])(?:dài|dai|ngắn|ngan|lửng|lung|cộc|coc)(?![^\W\d_])")


def _fold(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def parse_body(text: str) -> tuple[int | None, float | None]:
    """Height (cm) and weight (kg) written the way viewers type them: 'M52,44kg', '1m6 50kg', '1’58', 'cao 162',
    'M56nang55kg', '1 m53.50kg', '50kg-m55'. A number that is not clearly one of them is left alone."""
    t = _fold(text)
    height = weight = None
    spans: list[tuple[int, int]] = []

    def free(match: re.Match) -> bool:
        return all(match.end() <= a or match.start() >= b for a, b in spans)

    def take_height(match: re.Match, digits: str) -> None:
        nonlocal height
        value = 100 + int(digits.ljust(2, "0")) if len(digits) <= 2 else int(digits)
        if height is None and 130 <= value <= 199:
            height = value
            spans.append(match.span())

    # 1m6, 1m60, 1 m 50, 1’58, 1.6 (not 1.6kg / 1.6tr)
    for match in re.finditer(r"(?<!\d)1\s*(?:m|[’'.,])\s*(\d{1,2})(?![\d])(?!\s*(?:kg|k\b|tr|triệu|cân))", t):
        if free(match):
            take_height(match, match.group(1))
    # cao 162 / cao 1m6 handled above / 158 cm
    for match in re.finditer(r"(?:cao\s*(\d{3})(?!\d))|(?:(?<!\d)(\d{3})\s*cm)", t):
        if free(match):
            take_height(match, match.group(1) or match.group(2))
    # m52, M6, M 55, -m55: 'm' then 1-2 digits that are not a weight ('size M 50kg' is a size and a weight)
    for match in re.finditer(r"(?<![^\W\d_])m\s?(\d{1,2})(?![\d])(?!\s*" + _UNIT + ")", t):
        if free(match):
            take_height(match, match.group(1))
    # weight with a unit: 44kg, 45ki, 52 ky, 62 cân, 48 49kg (the larger), 55kf
    for match in re.finditer(r"(?<!\d)(\d{2,3}(?:[.,]\d)?)\s*(?:-?\s*(\d{2,3})\s*)?" + _UNIT, t):
        if free(match):
            value = float((match.group(2) or match.group(1)).replace(",", "."))
            if weight is None and 25 <= value <= 150:
                weight = value
                spans.append(match.span())
    # nặng 57 / nang55
    if weight is None:
        match = re.search(r"(?:nặng|nang|năng)\s*(\d{2,3})(?!\d)", t)
        if match and 25 <= int(match.group(1)) <= 150:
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


def asks_length(text: str) -> bool:
    return bool(_ASKS_LENGTH.search(_fold(text)))


_GARMENT_LENGTH = re.compile(r"(?<![^\W\d_])(?:quần|quan|áo|ao|váy|vay|đầm|dam|tay|ống|ong)\s+(?:dài|dai)\s*"
                             r"(?:bao nhiêu|bao nhieu|bn|bnhieu|mấy|may|nhiêu|nhieu)(?![^\W\d_])")


def _asks_garment_length(text: str) -> bool:
    """'quần dài bn', 'áo dài bao nhiêu': the garment's length in the chart, not whether it runs long on the viewer."""
    return bool(_GARMENT_LENGTH.search(_fold(text)))


def _number(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _kg(value: float) -> str:
    return f"{value:g}kg"


def _cm(value: float) -> str:
    return f"1m{int(value) - 100:02d}" if 100 <= value < 200 else f"{value:g}cm"


def _rows(sizes) -> list[dict] | None:
    """The chart sorted by weight, when every row has a weight range; otherwise None (nothing safe to compute)."""
    rows = []
    for row in sizes if isinstance(sizes, list) else []:
        if not isinstance(row, dict) or not str(row.get("size") or "").strip():
            return None
        low, high = _number(row.get("weight_min")), _number(row.get("weight_max"))
        if low is None or high is None or low > high:
            return None
        h_low, h_high = _number(row.get("height_min")), _number(row.get("height_max"))
        rows.append({"size": str(row["size"]).strip(), "w": (low, high),
                     "h": (h_low, h_high) if h_low is not None and h_high is not None and h_low <= h_high else None,
                     "note": str(row.get("note") or "").strip() or None})
    return sorted(rows, key=lambda r: r["w"]) or None


def advise(sizes, height: float | None, weight: float | None, *, length_asked: bool = False) -> dict | None:
    """The size for this viewer, or None when the chart or the numbers are not enough to compute it safely.

    Result: size (or sizes for a choice), dan_them ('dai' / 'ngan' when the height is well outside the size; no
    measurements: said on LIVE they made the answer long and cut off at 100 characters), ngoai_bang ('nang_hon' / 'nhe_hon') with the chart's
    limit, and ly_do for the seller (never said to the viewer).
    """
    rows = _rows(sizes)
    if not rows or weight is None:
        return None
    if weight > rows[-1]["w"][1]:
        return {"ngoai_bang": "nang_hon", "bang_den_kg": rows[-1]["w"][1],
                "ly_do": f"{_kg(weight)} nặng hơn bảng size (đến {_kg(rows[-1]['w'][1])})"}
    if weight < rows[0]["w"][0]:
        return {"ngoai_bang": "nhe_hon", "bang_tu_kg": rows[0]["w"][0],
                "ly_do": f"{_kg(weight)} nhẹ hơn bảng size (từ {_kg(rows[0]['w'][0])})"}
    use_height = height is not None and all(row["h"] for row in rows)
    fits = [i for i, row in enumerate(rows) if row["w"][0] <= weight <= row["w"][1]]
    if not fits:  # between two sizes: the chart has a gap there
        upper = next(i for i, row in enumerate(rows) if row["w"][0] > weight)
        fits = [upper - 1, upper]
    if len(fits) > 1:
        small, big = fits[0], fits[-1]
        if not use_height:
            return {"size": [rows[small]["size"], rows[big]["size"]],
                    "ly_do": f"{_kg(weight)} nằm giữa {rows[small]['size']} và {rows[big]['size']}: nhỏ nếu thích ôm, "
                             "lớn nếu thích rộng"}
        index = small if height <= rows[small]["h"][1] else big
        why = (f"{_kg(weight)} giữa {rows[small]['size']} và {rows[big]['size']}, cao {_cm(height)} "
               f"hợp {rows[index]['size']}")
    else:
        index = fits[0]
        why = f"{_kg(weight)} thuộc {rows[index]['size']}"
    row = rows[index]
    result = {"size": row["size"]}
    if use_height:
        low_h, high_h = row["h"]
        off = low_h - height if height < low_h else (height - high_h if height > high_h else 0)
        if off and (off >= REMARK_CM or length_asked):
            result["dan_them"] = "dai" if height < low_h else "ngan"
            why += f" · cao {_cm(height)} {'thấp' if height < low_h else 'cao'} hơn {row['size']} {off:g}cm"
        elif length_asked:
            result["dan_them"] = "vua"
    result["ly_do"] = f"{row['size']} · {why}"
    return result


def advice_for(comment: str, history: list[dict] | None, sizes) -> dict | None:
    """Advice for this comment, taking a height or weight the same viewer gave in an earlier comment."""
    height, weight = parse_body(comment)
    if height is None and weight is None and not SIZE_TALK.search(_fold(comment)):
        return None  # 'đã săn 179k': not about size, even if this viewer gave a weight before
    for turn in reversed(history or []):
        if height is not None and weight is not None:
            break
        if not isinstance(turn, dict) or not turn.get("cung_mau_dang_live", True):
            continue
        h, w = parse_body(str(turn.get("khach") or ""))
        height = height if height is not None else h
        weight = weight if weight is not None else w
    rows = _rows(sizes)
    if rows and weight is None and height is not None and not _asks_garment_length(comment):
        # Weight picks the size: from a height alone ('M7 muốn mặc s dc k') the AI once chose L by height. Ask instead,
        # also for 'm65 mặc có dài không' (PM 9 Dec 2026: no advice without the weight). A garment's length ('quần dài
        # bn, em 1m75') is a chart question, not size advice: the AI answers it from the chart.
        return {"can_hoi_can_nang": True, "ly_do": f"chỉ có chiều cao {_cm(height)}, cần cân nặng để tư vấn size"}
    result = advise(sizes, height, weight, length_asked=asks_length(comment))
    wanted = asked_size(comment, rows)
    if result and wanted and result.get("size"):
        # 'mặc S được không': the answer is about S, compared with the size that fits.
        labels = [row["size"].casefold() for row in rows]
        fit = result["size"] if isinstance(result["size"], list) else [result["size"]]
        place = [labels.index(size.casefold()) for size in fit]
        asked = labels.index(wanted.casefold())
        result["size_khach_hoi"] = wanted
        result["so_voi_size_vua"] = ("vua" if min(place) <= asked <= max(place)
                                     else "nho_hon" if asked < min(place) else "lon_hon")
        result["ly_do"] += f" · khách hỏi {wanted}: " + {"vua": "vừa", "nho_hon": "nhỏ hơn",
                                                       "lon_hon": "lớn hơn"}[result["so_voi_size_vua"]]
    return result


_ASKED_SIZE = re.compile(r"(?<![^\W\d_])(?:mặc|mac|lấy|lay|size|sz|sai|zai|siz|sài)\s*(xxl|2xl|3xl|xl|xs|s|m|l)"
                         r"(?![^\W\d_])(?!\s?\d)")


def asked_size(comment: str, rows: list[dict] | None) -> str | None:
    """The chart size the viewer asks about: 'muốn mặc s dc k', 'mặc L có được', 'lấy M nha'."""
    match = _ASKED_SIZE.search(_fold(comment))
    if not match or not rows:
        return None
    return next((row["size"] for row in rows if row["size"].casefold() == match.group(1)), None)
