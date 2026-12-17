"""How the host calls a viewer by name when it answers them aloud.

Ported from sarae-ai-live-studio (phase1 sanitizer.speakable_name and autonomous/core/style.soften_call), PM 29 Nov 2026:

* A real nickname is full of decoration and family names. Only a name a seller would say is used: "🌸Hoa🌸" -> "Hoa",
  "Nguyễn Phúc" -> "Phúc", "Trần Thị Thu Hà" -> "Thu Hà"; digits, gamer tags, other scripts -> no name at all.
* "Nguyễn Phúc ơi," spoken on its own came out shouted, high and drawn out ("ơi" carries the calling-across-a-room tune,
  and a short clip on its own is read loudest). Half of the answers keep "Phúc ơi, ..."; the others open on a lone "Dạ,"
  and say the name where the voice comes down: "Dạ, mẫu này có màu trắng thôi Phúc ạ." "Dạ" never runs into the name,
  and two "ơi" calls are never close together.
"""

from __future__ import annotations

import re
import unicodedata

_NOT_A_NAME = {"ban", "shop", "admin", "khach", "user", "guest", "em", "chi", "anh", "minh", "toi", "ca nha",
               "moi nguoi", "nguoi xem", "tiktok", "live", "test"}
# Common Vietnamese family names: "Nguyễn Thu Hà" is called "Thu Hà", as a seller would.
_SURNAMES = {"nguyen", "tran", "le", "pham", "hoang", "huynh", "phan", "vu", "vo", "dang", "bui", "do", "ho", "ngo",
             "duong", "ly", "dinh", "truong", "lam", "mai", "trinh", "dao", "cao", "luong", "ha", "ta", "quach"}
# Two words, a family name first: only names that rarely start a given name ("Hoàng Anh", "Mai Anh" stay whole), and never
# when what is left reads as a pronoun ("Anh", "Em").
_SURNAMES_OF_TWO = {"nguyen", "tran", "le", "pham", "huynh", "phan", "vu", "vo", "dang", "bui", "do", "ngo", "duong",
                    "dinh", "truong", "trinh", "luong", "quach"}
_PRONOUN_WORDS = {"anh", "em", "chi", "co", "ba", "me", "con", "chu", "bac", "di", "thim", "ong", "ban", "minh"}
# Lives 12/14 Dec 2026 (owner: a name that is hard or odd to say is not called, the host says "Dạ, ..."): a nickname
# that is a phrase was cut to its last two words and read as a name: "Khi nào hết nghèo đổi tên" -> "Đổi Tên", "thống
# lĩnh loài bò" -> "Loài Bò", "Hồng Ánh của anh đây" -> "Anh Đây". A word of these (with its accents: "Di" is a name,
# "đi" is not) means the nickname is not a name to call.
_ODD_WORDS = frozenset("""khi nào hết nghèo giàu đổi của đây kia này cái loài bò heo lợn chó ngu khùng điên xấu
    thống lĩnh thường không chưa muốn thích ghét người ai gì sao vì thì mà với và được bị đi về rồi nữa quá lắm""".split())
# "Mẹ bé Sữa", "Ba Bin Bon": a parent named after the child; cut to the last words it would call the child.
_PARENT_WORDS = frozenset({"mẹ", "má", "ba", "bố", "mami", "mommy", "papa"})
# "Em bé Min" -> "Bé Min", "Chị Hạnh Vy" -> "Hạnh Vy": a leading pronoun of the viewer's own is dropped.
_SELF_WORDS = frozenset({"em", "chị", "anh", "cô", "tui", "tôi", "mình", "bạn"})
_SEPARATORS = re.compile(r"[._\-~|/·•]+")
_BRACKETED = re.compile(r"[(\[{【「][^)\]}】」]*[)\]}】」]")


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def _latin_word(word: str) -> bool:
    return all(ch.isalpha() and "LATIN" in unicodedata.name(ch, "") for ch in word)


def speakable_name(display: str | None) -> str | None:
    """A viewer name the host can say aloud, or None (then the answer is spoken without a name)."""
    if not display:
        return None
    s = unicodedata.normalize("NFC", str(display)).strip()
    if not s or len(s) > 40:
        return None
    outside = _BRACKETED.sub(" ", s)
    if outside.strip() and any(ch.isalpha() for ch in outside):
        s = outside                          # "Hoa (Sài Gòn)": the bracket is a note, not the name
    if any(ch.isdigit() for ch in s):
        return None                          # "béo 99", "user12345": not a name to say aloud
    s = _SEPARATORS.sub(" ", s)
    kept = []
    for ch in s:
        if ch.isalpha() or ch.isspace():
            kept.append(ch)
        elif unicodedata.category(ch)[0] in "SPZC" or unicodedata.category(ch) == "Mn":
            kept.append(" ")                 # decoration (emoji, symbols, brackets) around or between words
        else:
            return None
    words = "".join(kept).split()
    if not words or any(not _latin_word(w) for w in words):
        return None
    for w in words:
        if not (w.isupper() or w.islower() or (w[0].isupper() and w[1:].islower())):
            return None                      # "xX", "KiLLer": a gamer tag, not a name
    # Live 10 Dec 2026: "Tui tên là Ngọc" came out "Là Ngọc ơi". In a nickname written as a sentence ("Em là Hoa",
    # "Tên Ngọc") the name is what follows the last "là"/"tên".
    lower = [w.lower() for w in words]           # not folded: "Lã" is a surname
    cut = max((i for i, w in enumerate(lower[:-1]) if w in ("là", "tên", "la", "ten")), default=None)
    if cut is not None:
        words = words[cut + 1:]
    lower = [w.lower() for w in words]
    if any(w in _ODD_WORDS for w in lower):
        return None                          # a phrase or a sentence, not a name ("Khi nào hết nghèo đổi tên")
    if len(words) >= 3 and lower[0] in _PARENT_WORDS:
        return None                          # "Mẹ bé Sữa": the last words would call the child
    if len(words) >= 3 and lower[0] in _SELF_WORDS:
        words = words[1:]                    # "Em bé Min" -> "Bé Min"
    named = len(words) >= 3 and _fold(words[0]) in _SURNAMES
    if named:
        words = words[1:]
    elif len(words) == 2 and _fold(words[0]) in _SURNAMES_OF_TWO and _fold(words[1]) not in _PRONOUN_WORDS:
        words = words[1:]
    if len(words) > 2:
        # a full name ("Trần Thị Thu Hà", "Phương Thảo Nhi") keeps its last two words; three or more words not all
        # capitalised are a phrase whose last two words would only mislead ("ngân cái cân")
        if not named and not all(w[:1].isupper() for w in words):
            return None
        words = words[-2:]
    if any(not 2 <= len(w) <= 10 for w in words) or len(" ".join(words)) > 20:
        return None
    if _fold(" ".join(words)) in _NOT_A_NAME or any(_fold(w) in {"admin", "shop", "tiktok", "user"} for w in words):
        return None
    return " ".join(w if not (w.isupper() or w.islower()) else w[:1].upper() + w[1:].lower() for w in words)


_LEADING_DA = re.compile(r"^dạ\s*,?\s*", re.IGNORECASE)
_FIRST = re.compile(r"^(?P<body>.*?)(?P<punct>[.!?…]+)(?=\s|$)(?P<tail>.*)$", re.DOTALL)
_SOFT_END = re.compile(r"\b(?P<end>(?:đó\s+)?(?:nha|nhé|nghen|nè|đó))(?:\s+bạn)?$", re.IGNORECASE)


def _name_last(sentence: str, name: str) -> str:
    """The first sentence with the name where the voice comes down: before a final "ạ" ("thôi Lan ạ"), after a soft
    ending ("vừa nha Phúc"), at the end of a question ("size nào vậy Hà?"), else after "nha" (or "đó" when the sentence
    already has a "nha")."""
    m = _FIRST.match(sentence)
    body, punct, tail = (m.group("body"), m.group("punct"), m.group("tail")) if m else (sentence.rstrip(), ".", "")
    body = body.rstrip(" ,")
    if re.search(r"\bạ$", body):
        body = body[:-1].rstrip() + f" {name} ạ"
    elif (soft := _SOFT_END.search(body)):
        body = body[:soft.start()] + soft.group("end") + f" {name}"
    elif "?" in punct:
        body = f"{body} {name}"
    elif not re.search(r"\bnha\b", body, re.IGNORECASE):
        body = f"{body} nha {name}"
    else:
        body = f"{body} đó {name}"
    return body + punct + tail


# Owner, live 14 Dec 2026: not every answer opens on "Dạ,". Right after an answer that opened on "Dạ", the next one goes
# straight to the answer ("Mẫu này shop có màu trắng thôi Phúc ạ.").
_OPENS_DA = re.compile(r"^\s*dạ\b", re.IGNORECASE)
_DA_COMMA = re.compile(r"^\s*dạ\s*,\s*(?P<rest>\S.*)$", re.IGNORECASE | re.DOTALL)


def _recent_da(recent: list[str] | None) -> bool:
    return recent is not None and any(_OPENS_DA.match(t or "") for t in recent[-2:])


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _name_at(text: str, name: str | None) -> re.Match | None:
    """Where the answer says this name, written as a name (``speakable_name`` gives it title-cased): "Mai" is a name,
    "mai" (tomorrow), "màu hồng", "chất nhung", "an toàn" are words (review 17 Dec 2026)."""
    if not name:
        return None
    return re.search(rf"(?<!\w){re.escape(unicodedata.normalize('NFC', name))}(?!\w)",
                     unicodedata.normalize("NFC", text or ""))


def names_viewer(text: str, name: str | None) -> bool:
    """The answer already says this name ("Phương cho em xin ...")."""
    return _name_at(text, name) is not None


def soft_answer(text: str, name: str, recent: list[str] | None = None) -> str:
    """'Mẫu này có màu trắng thôi ạ.' + 'Phúc' -> 'Dạ, mẫu này có màu trắng thôi Phúc ạ.' Words and meaning stay.
    With ``recent`` (the answers said just before): after one that opened on "Dạ", no second "Dạ,"."""
    rest = _LEADING_DA.sub("", " ".join(str(text).split()))
    if not rest:
        return text
    named = _name_at(rest, name)
    words = rest.split()
    # "Mẫu này" -> "mẫu này" after the comma; a name or place ("Đà Nẵng") or "M" stays as written
    if (words[0][:1].isupper() and not words[0].isupper() and not (len(words) > 1 and words[1][:1].isupper())
            and not (named and named.start() == 0)):
        rest = rest[:1].lower() + rest[1:]
    body = rest if named else _name_last(rest, name)
    return _capital(body) if _recent_da(recent) else f"Dạ, {body}"


def vary_da(text: str, recent: list[str] | None) -> str:
    """'Dạ, 47 cân thì size S nha.' -> '47 cân thì size S nha.' when one of the last two answers already opened on
    "Dạ". Only a lone "Dạ," before a full clause goes ("Dạ có ạ, ..." is an answer and stays)."""
    m = _DA_COMMA.match(text or "")
    if not m or not _recent_da(recent) or len(m.group("rest").split()) < 3:
        return text
    return _capital(m.group("rest"))


def drop_own_call(text: str, nickname: str | None) -> str:
    """'Phương ơi, mẫu này ...' -> 'Mẫu này ...' when the AI opened on this viewer's own name: the app calls the name
    itself (voice) and TikTok puts "@name" in the chat box (live 11 Dec 2026: "@Trần Phương Phương ơi, ..."). Only the
    viewer's name goes; "Đẹp lắm Lan Anh ơi, ..." opens on the answer and stays."""
    text = " ".join(str(text or "").split())
    raw = " ".join("".join(c if c.isalnum() or c.isspace() else " " for c in str(nickname or "")).split())
    names = [n for n in dict.fromkeys((speakable_name(nickname) or "", raw, " ".join(raw.split()[-2:]),
                                         *raw.split()[-2:])) if len(n) >= 2]
    for name in sorted(names, key=len, reverse=True):
        m = re.match(rf"\s*(?:dạ\s*,?\s*)?{re.escape(name)}\s+ơi\s*[,.!:]\s*", text, re.IGNORECASE)
        if m and text[m.end():].strip():
            return _capital(text[m.end():])
    return text


def keep_oi(text: str, recent_calls: list[bool]) -> bool:
    """Keep "Tên ơi," for this answer? About half of the calls, never when one of the last three answers already
    opened on "ơi" (``recent_calls``: True for each recent answer that did)."""
    return not any(recent_calls[-3:]) and sum(map(ord, text)) % 2 == 0
