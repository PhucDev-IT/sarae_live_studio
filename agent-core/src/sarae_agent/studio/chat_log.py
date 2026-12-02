"""A LIVE session's chat as a CSV file the shop opens in Excel to see what viewers asked and how Studio answered."""
from __future__ import annotations

import csv
import io
import re
import unicodedata
from datetime import datetime

STAGES = {"queued": "Chờ AI", "thinking": "AI đang trả lời", "ready": "Sẵn sàng gửi", "review": "Chờ duyệt",
          "done": "Đã trả lời", "skipped": "Bỏ qua (không cần trả lời)", "ignored": "Bỏ qua",
          "expired": "Quá hạn", "failed": "Lỗi", "dismissed": "Người bán bỏ qua"}
DELIVERY = {"QUEUED": "Đã xếp hàng đọc", "FAILED": "Lỗi", "EXPIRED": "Quá hạn", "SENDING": "Đang gửi",
            "CONFIRMED": "Đã hiện trên LIVE", "SUBMITTED": "Đã gửi", "RATE_LIMITED": "Bị giới hạn",
            "DUPLICATE": "Trùng, không gửi"}
HEADER = ("Thời gian", "Tên khách", "Username", "Bình luận", "Kết quả", "Ý định", "Câu trả lời", "Lý do / ghi chú",
          "Giọng đọc", "Bình luận gửi lên LIVE", "Sản phẩm đang ghim", "Bình luận thử")


def _local_time(value: str) -> str:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone().strftime("%d/%m/%Y %H:%M:%S")
    except (TypeError, ValueError):
        return value or ""


def _cell(value: object) -> str:
    """Text as Excel shows it, never a formula: a comment starting with = + - @ is kept as text."""
    text = str(value or "")
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def chat_csv(rows) -> str:
    out = io.StringIO()
    out.write("﻿")  # UTF-8 BOM: Excel reads Vietnamese correctly
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(HEADER)
    for row in rows:
        writer.writerow([_cell(v) for v in (
            _local_time(row["received_at"]), row["nickname"], row["username"], row["comment"],
            STAGES.get(row["stage"], row["stage"]), row["intent"], row["reply"], row["reason"],
            DELIVERY.get(row["voice"], row["voice"]), DELIVERY.get(row["comment_delivery"], row["comment_delivery"]),
            row["product_name"] or "", "có" if row["simulated"] else "")])
    return out.getvalue()


def chat_filename(session: dict) -> str:
    title = unicodedata.normalize("NFKD", session.get("title") or "phien-live")
    title = title.replace("đ", "d").replace("Đ", "D").encode("ascii", "ignore").decode()
    slug = re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-").lower()[:60] or "phien-live"
    return f"lich-su-chat-{slug}.csv"
