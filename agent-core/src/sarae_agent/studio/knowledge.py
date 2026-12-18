"""What the shop tells its AI once, and the light check on every reply.

- policies: the shop's own words on shipping, returns, inspection on delivery, payment. The AI may state them as facts.
- qa: ready answers (the shop's, and each product's own). Each keyword is one way viewers ask that question, so a comment
  holding ANY one of them (a whole phrase, accents ignored) hits the entry. Nothing is answered from a keyword alone
  ("đỏ đô còn size M không" hits a colour entry yet asks about stock): hits are only marked for the AI (khop), which
  answers with that entry when it really is the question and ignores it otherwise, as in sarae-ai-live-studio.
- tidy_reply: viewers do not wait for a reviewer, so a reply is never held for one bad sentence. A sentence that quotes
  a price the data does not have, promises "shop sẽ kiểm tra / phản hồi", or promises free shipping (PM 9 Dec 2026), is
  dropped and the rest goes out. Only a reply with nothing left goes to the operator.
"""
from __future__ import annotations

import re
import unicodedata

from .models import StudioError

SETTING_KEY = "shop"
POLICY_FIELDS = ("shipping", "returns", "inspection", "payment", "other")
POLICY_LABELS = {"shipping": "giao hàng, phí ship", "returns": "đổi trả", "inspection": "kiểm hàng khi nhận",
                 "payment": "thanh toán", "other": "khác"}
DEFAULT = {"policies": {field: "" for field in POLICY_FIELDS}, "qa": []}
MAX_POLICY, MAX_QA, MAX_ANSWER, MAX_KEYWORDS = 600, 60, 300, 6
# One product's own Q&A (shown in its "Thông tin sản phẩm cho AI" modal): a short list on top of the shop's.
MAX_PRODUCT_QA = 20
# The fixed shipping-fee reply answers the whole comment, so only short comments take it (shipping_fee_question).
QA_MAX_WORDS = 12


def fold(text: str) -> str:
    """Lowercase, no accents, words only: 'Kiểm hàng được ko?' -> 'kiem hang duoc ko'."""
    text = unicodedata.normalize("NFD", str(text).casefold().replace("đ", "d"))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(re.sub(r"[^\w]+", " ", text).split())


def validate_shop(params: dict) -> dict:
    if not isinstance(params, dict) or set(params) - {"policies", "qa"}:
        raise StudioError("VALIDATION_ERROR", "Unexpected parameters.")
    policies = params.get("policies", {})
    if not isinstance(policies, dict) or set(policies) - set(POLICY_FIELDS):
        raise StudioError("VALIDATION_ERROR", "Unknown policy.", {"field": "policies"})
    clean_policies = {}
    for field in POLICY_FIELDS:
        value = policies.get(field, "")
        if not isinstance(value, str) or len(value) > MAX_POLICY or "\x00" in value:
            raise StudioError("VALIDATION_ERROR", f"Chính sách {POLICY_LABELS[field]} tối đa {MAX_POLICY} ký tự.",
                              {"field": f"policies.{field}"})
        clean_policies[field] = " ".join(value.split())
    return {"policies": clean_policies, "qa": validate_qa(params.get("qa", []), MAX_QA)}


def validate_qa(qa, limit: int) -> list[dict]:
    """Ready answers, the same shape for the shop (MAX_QA) and for one product (MAX_PRODUCT_QA): keywords 1..6, each
    at most 40 characters, repeated keywords (same folded words) kept once; an answer of 1..300 characters."""
    if not isinstance(qa, list) or len(qa) > limit:
        raise StudioError("VALIDATION_ERROR", f"Tối đa {limit} câu Q&A.", {"field": "qa"})
    clean_qa = []
    for index, item in enumerate(qa):
        if not isinstance(item, dict) or set(item) - {"keywords", "answer"}:
            raise StudioError("VALIDATION_ERROR", "Một câu Q&A không hợp lệ.", {"field": "qa", "index": index})
        keywords, answer = item.get("keywords"), item.get("answer")
        if not isinstance(keywords, list) or not 1 <= len(keywords) <= MAX_KEYWORDS \
                or not all(isinstance(word, str) and fold(word) and len(word) <= 40 for word in keywords):
            raise StudioError("VALIDATION_ERROR", f"Câu Q&A {index + 1}: cần 1 đến {MAX_KEYWORDS} từ khóa.",
                              {"field": "qa", "index": index})
        if not isinstance(answer, str) or not answer.strip() or len(answer) > MAX_ANSWER or "\x00" in answer:
            raise StudioError("VALIDATION_ERROR", f"Câu Q&A {index + 1}: câu trả lời 1 đến {MAX_ANSWER} ký tự.",
                              {"field": "qa", "index": index})
        words = []
        for word in keywords:
            word = " ".join(word.split())
            if fold(word) not in {fold(w) for w in words}:
                words.append(word)
        clean_qa.append({"keywords": words, "answer": " ".join(answer.split())})
    return clean_qa


def load_shop(service) -> dict:
    try:
        return validate_shop(service.get_setting(SETTING_KEY, DEFAULT))
    except StudioError:
        return {"policies": dict(DEFAULT["policies"]), "qa": []}


def qa_hits(text: str, qa: list[dict]) -> list[dict]:
    """The Q&A entries with at least one keyword in ``text`` as a whole phrase, accents ignored: keywords are alternative
    ways to ask, so one is enough ("màu gì" hits "Mau gi vay shop"; "ship" never hits "shipping"). No length limit:
    the AI, not the match, decides whether the entry answers the comment."""
    padded = f" {fold(text)} "
    if not padded.strip():
        return []
    return [item for item in qa if any(f" {fold(word)} " in padded for word in item["keywords"] if fold(word))]


def shop_prompt_context(shop: dict, comment: str | None = None) -> dict | None:
    # A free-shipping promise saved before the rule (PM 9 Dec 2026) is never given to the AI as a fact.
    policies = {POLICY_LABELS[field]: kept for field, value in shop["policies"].items()
                if value and (kept := without_free_shipping(value))}
    qa = qa_prompt_context(shop["qa"], comment)
    if not policies and not qa:
        return None
    return {"chinh_sach": policies or None, "hoi_dap": qa or None}


def qa_prompt_context(qa: list[dict], comment: str | None = None) -> list[dict]:
    """Ready answers as the AI reads them (shop's or one product's); a free-shipping answer is never among them. With
    the viewer's ``comment``, the entries it hits (qa_hits) carry "khop": true; the key is left out otherwise, so a
    prompt without hits reads as before."""
    hits = qa_hits(comment, qa) if comment else []
    return [{"tu_khoa": item["keywords"], "tra_loi": item["answer"],
             **({"khop": True} if any(item is hit for hit in hits) else {})}
            for item in qa if not free_shipping_claim(item["answer"])]


# --- light check ---------------------------------------------------------------------------
# "109.000đ" (thousands), "1,5tr" (a decimal), "109k"; never the tail of a longer number.
MONEY = re.compile(r"(?<![\d.,])(\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d{1,2})?)\s*(k|ca|nghin|ngan|dong|d|vnd|tr|trieu)(?![a-z0-9])")
# Promises to check back, said by the shop. Never a fact about checking: "Shop kiểm tra kỹ từng đơn trước khi gửi",
# "bạn sẽ được kiểm tra hàng khi nhận", "nhận hàng mình kiểm tra thoải mái" are inspection policies.
FILLER = re.compile(
    r"\b(?:shop|em|ben em|ben shop)\s+se\s+(?:kiem tra|check|xem lai|bao lai|phan hoi|tra loi)\b"
    r"|\b(?:shop|em|ben em|ben shop)\s+(?:check|xem lai|bao lai|phan hoi lai)\b"
    r"|\b(?:shop|em|ben em|ben shop)\s+kiem tra\s+(?:lai|giup|cho ban|roi bao)\b"
    r"|\bxin phep\s+(?:kiem tra|check|xem lai)\b"
    r"|^(?:da\s+)?se\s+(?:kiem tra|check|xem lai|bao lai|phan hoi)\b"
    r"|\b(?:phan hoi|bao lai|tra loi lai)\s+(?:ngay|sau|lai|ban|som|nhe|nha)\b"
    r"|\bkiem tra\s+(?:lai\s+)?don\b")


def _plain(text: str) -> str:
    """Like fold() but keeps punctuation, so '109.000đ' stays one number."""
    text = unicodedata.normalize("NFD", str(text).casefold().replace("đ", "d").replace("₫", "d"))
    return "".join(char for char in text if not unicodedata.combining(char))


def money_values(text: str) -> set[int]:
    """Amounts of money in đồng: '109k', '109.000đ', '109 nghìn'. '1tr2' is not parsed (rare on LIVE)."""
    values = set()
    for number, unit in MONEY.findall(_plain(text)):
        if re.fullmatch(r"\d+[.,]\d{1,2}", number):  # "1,5tr" = 1.5 million, "2.5k" = 2,500
            amount = float(number.replace(",", "."))
        else:
            amount = float(re.sub(r"[.,]", "", number))
        if unit in ("k", "ca", "nghin", "ngan"):  # "99 cá": sellers' word for thousand
            amount *= 1000
        elif unit in ("tr", "trieu"):
            amount *= 1_000_000
        digits = round(amount)
        if digits >= 1000:
            values.add(digits)
    return values


def allowed_money(*sources) -> set[int]:
    """Every amount the data the AI saw really contains (prices as numbers, money written in shop texts)."""
    values: set[int] = set()
    for source in sources:
        if source is None:
            continue
        if isinstance(source, bool):
            continue
        if isinstance(source, (int, float)):
            values.add(int(source))
        elif isinstance(source, str):
            values |= money_values(source)
        elif isinstance(source, dict):
            values |= allowed_money(*source.values())
        elif isinstance(source, (list, tuple, set)):
            values |= allowed_money(*source)
    return values


def tidy_reply(reply: str, allowed: set[int]) -> tuple[str, list[str]]:
    """Drop the sentences that quote an unknown price, promise to check back or promise free shipping; keep the rest."""
    if not reply:
        return reply, []
    kept, dropped = [], []
    for sentence in re.split(r"(?<=[.!?…])\s+", reply):
        if not sentence.strip():
            continue
        if FILLER.search(fold(sentence)) or money_values(sentence) - allowed or free_shipping_claim(sentence):
            dropped.append(sentence)
        else:
            kept.append(sentence)
    return " ".join(kept).strip(), dropped


# --- free shipping (PM 9 Dec 2026, the same rule as sarae-ai-live-studio) ----------------------------------------------
# The shop never says shipping is free: whether a viewer gets support depends on their own TikTok account. The one way
# to talk about the fee is SHIP_FEE_REPLY. Claims are matched on fold()ed text, so "0đ" reads "0d".
_FREE_CLAIM = re.compile(
    r"\bfree ?ship|\bship free\b|(?<!size )\bfs\b(?! size)"
    r"|\bmien (?:phi )?(?:(?:tien|phi) )?(?:ship|van chuyen|giao(?: hang)?|chuyen phat)\b"
    r"|\b(?:ship|van chuyen|giao(?: hang)?) (?:la |cung |hoan toan |duoc )?(?:mien phi|free)\b"
    r"|\b(?:ship|van chuyen|giao hang) (?:la |chi |bang |co )?(?:0|khong) ?(?:dong|d|k|nghin|ngan)\b"
    r"|\b0 ?(?:dong|d|k) (?:(?:tien|phi) )?ship\b"
    r"|\b(?:chiu|ganh) (?:luon |het |gium |giup |ho )?(?:(?:tien|phi) )?(?:ship|van chuyen|giao hang)\b")
# "bao ship" only with its accent: without it "bao" is also "báo" ("shop báo phí ship").
_BAO_SHIP = re.compile(r"\bbao\s+(?:luôn\s+|hết\s+|trọn\s+)?(?:(?:tiền|phí)\s+)?(?:ship|vận\s+chuyển|giao\s+hàng)\b")
# "hỗ trợ phí ship" is the shop's promise unless TikTok or the viewer's account gives it.
_SUPPORT = re.compile(r"\bho tro (?:(?:mot )?phan |them |luon )?(?:(?:tien|phi) )?(?:ship|van chuyen|giao hang)\b")
_BY_TIKTOK = re.compile(r"\b(?:tiktok|tik tok|tai khoan)(?: (?:se|co|cung|duoc|the))*$")
SHIP_FEE_REPLY = ("Phí ship thì tùy tài khoản TikTok của mỗi người nha, có tài khoản được TikTok hỗ trợ phí ship, "
                  "mình bấm đặt hàng là thấy phí ship của mình liền.")


def free_shipping_claim(text: str) -> str | None:
    """The words that promise free shipping in ``text``, or None. 'Tùy tài khoản TikTok' wording is not a claim."""
    folded = fold(text)
    match = _FREE_CLAIM.search(folded)
    if match:
        return match.group(0)
    for match in _SUPPORT.finditer(folded):
        if not _BY_TIKTOK.search(folded[:match.start()].strip()):
            return match.group(0)
    match = _BAO_SHIP.search(unicodedata.normalize("NFC", str(text)).casefold())
    return match.group(0) if match else None


def without_free_shipping(text: str) -> str:
    """The shop's text with every sentence that promises free shipping left out (what the AI may be told)."""
    sentences = re.split(r"(?<=[.!?…;\n])\s+", text or "")
    return " ".join(s for s in sentences if s.strip() and not free_shipping_claim(s)).strip()


def shop_free_shipping_problems(shop: dict) -> list[str]:
    """Where a saved shop promises free shipping: refused on save, with the wording to use instead."""
    where = [f"Chính sách {POLICY_LABELS[field]}" for field, value in shop["policies"].items()
             if value and free_shipping_claim(value)]
    return where + qa_free_shipping_problems(shop["qa"])


def qa_free_shipping_problems(qa: list[dict]) -> list[str]:
    """The Q&A entries (shop's or one product's) whose answer promises free shipping: refused on save."""
    return [f"Câu Q&A {index + 1}" for index, item in enumerate(qa) if free_shipping_claim(item["answer"])]


_SHIP_TAIL = r"(?: (?:la|het|thi|vay|v|tinh|mat|ra|sao))*(?: (?:bao nhieu|bn|bnh|bnhieu)(?: tien)?)?"
_FEE_Q = re.compile(
    r"\b(?:(?:co )?(?:ma|code|voucher) )?"
    r"(?:free ?ship|fre ?ship|fs|frs|bao ship|mien ship|mien phi (?:ship|van chuyen|giao hang|giao)"
    r"|(?:phi|tien|cuoc) (?:ship|van chuyen|giao hang|giao|vc)|chinh sach (?:ship|van chuyen|giao hang|giao))"
    + _SHIP_TAIL + r"\b"
    r"|\bship (?:het |la |mat )?(?:bao nhieu|bn|bnh|bnhieu)(?: tien)?\b(?! (?:ngay|hom|tieng|lau))"
    r"|\bship (?:co )?(?:mat|ton|tinh|lay|thu) (?:phi|tien)\b")
_ORDER_SIZE = re.compile(r"\b(?:don|mua) (?:tu |tren )?(?:bao nhieu|bn|bnh|bnhieu|may k|may tram)(?: (?:k|tien))?"
                         r"(?: (?:thi|moi))*(?: (?:duoc|dc))?\b")
_DELIVERY_Q = re.compile(r"\b(?:may ngay|bao nhieu ngay|bn ngay|may hom|bao lau|lau (?:khong|ko|k|hong|qua)|nao co"
                         r"|bao gio|khi nao (?:nhan|toi|den|giao|co)|nhan (?:duoc|dc) hang|nhanh (?:khong|ko|k|hong))\b")
# Left once the fee words are gone: another question in the same comment, so the AI answers the whole of it.
_OTHER_Q = re.compile(r"\b(?:bao nhieu|bn|bnh|bnhieu|gia|size|sz|mau|con hang|het hang|chat|vai|kg|can|cao|doi|tra"
                      r"|kiem|cod)\b|\d")


def shipping_fee_question(text: str) -> bool:
    """A short comment that asks about the shipping fee, free shipping or the shipping policy, and nothing else."""
    words = fold(text)
    if not words or len(words.split()) > QA_MAX_WORDS or not _FEE_Q.search(words) or _DELIVERY_Q.search(words):
        return False
    return not _OTHER_Q.search(_ORDER_SIZE.sub(" ", _FEE_Q.sub(" ", words)))
