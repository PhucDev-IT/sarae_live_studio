"""Variants (colour, size, price, stock per SKU) read from TikTok product pages after a sync, and how the AI sees them."""
from __future__ import annotations

import json
import threading

import pytest

from sarae_agent.studio import tiktok as tiktok_module
from sarae_agent.studio.ai import product_brief, product_prompt_context, reply_prompt
from sarae_agent.studio.knowledge import allowed_money
from sarae_agent.studio.service import StudioError, StudioService
from sarae_agent.studio.tiktok import TikTokConnector
from studio_helpers import ACCOUNT, tiktok_row


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local-app-data"))
    monkeypatch.delenv("SARAE_STUDIO_DATA_DIR", raising=False)
    monkeypatch.setattr(tiktok_module, "DETAIL_GAP_SECONDS", 0)


@pytest.fixture
def studio(tmp_path):
    instance = StudioService(data_dir=tmp_path / "studio")
    try:
        yield instance
    finally:
        instance.close()


BAIT = [{"color": "Đen", "size": "M", "stock": 5, "sale_price": 189000, "price": 250000},
        {"color": "Đen", "size": "L", "stock": 0, "sale_price": 189000, "price": 250000},
        {"color": "Mẫu thử", "size": None, "stock": 9, "sale_price": 9000, "price": None}]


def detail(product_id: str, variants: list[dict], read_at: str = "9999-01-01T00:00:00.000000Z") -> dict:
    return {"product_id": product_id, "variants": variants, "read_at": read_at}


def synced(studio, *rows):
    studio.import_tiktok_snapshot(ACCOUNT, list(rows))
    return {p["tiktok_product_id"]: p for p in studio.dispatch("studio.products.list", {})["products"]}


def test_differently_priced_variants_never_give_one_price(studio):
    product = next(iter(synced(studio, tiktok_row("Áo", price_text="9.000₫")).values()))
    studio.set_setting("product_detail:" + product["id"], detail(product["tiktok_product_id"], BAIT))
    context = product_prompt_context(studio.product_context(product["id"]))
    # The bait 9k is the console's single price: it must not be said as the price of the shirt.
    assert context["gia_ban"] is None and context["gia_goc"] is None
    assert context["khoang_gia"] == "9.000đ - 189.000đ"
    assert context["bien_the"][0] == {"mau": "Đen", "size": "M", "ton_kho": "còn hàng", "gia_ban": "189.000đ",
                                      "gia_goc": "250.000đ"}
    assert context["bien_the"][1]["ton_kho"] == "hết hàng"
    assert allowed_money(context) >= {9000, 189000, 250000}
    assert product_brief(studio.product_context(product["id"]), on_air_today=True)["khoang_gia"] == "9.000đ - 189.000đ"


def test_out_of_stock_variants_do_not_widen_the_range(studio):
    product = next(iter(synced(studio, tiktok_row("Áo", price_text="99.000₫")).values()))
    rows = [{"color": "Trắng", "size": "S", "stock": 0, "sale_price": 49000, "price": None},
            {"color": "Trắng", "size": "M", "stock": 3, "sale_price": 99000, "price": None}]
    studio.set_setting("product_detail:" + product["id"], detail(product["tiktok_product_id"], rows))
    context = product_prompt_context(studio.product_context(product["id"]))
    # One price among what can be bought: the console price stays, variants carry colour, size and stock only.
    assert context["gia_ban"] == "99.000đ" and "khoang_gia" not in context
    assert context["bien_the"] == [{"mau": "Trắng", "size": "S", "ton_kho": "hết hàng"},
                                   {"mau": "Trắng", "size": "M", "ton_kho": "còn hàng"}]


def test_one_variant_price_replaces_a_stale_product_price(studio):
    # Relisted on TikTok: the product kept 349.889đ, the product page now reads 299.889đ for every variant.
    product = next(iter(synced(studio, tiktok_row("SÉT 3 MÓN BỘ GIÓ", price_text="349.889₫")).values()))
    rows = [{"color": "Đen", "size": "M", "stock": 950, "sale_price": 299889, "price": 399000},
            {"color": "Đen", "size": "L", "stock": 0, "sale_price": 299889, "price": 399000}]
    studio.set_setting("product_detail:" + product["id"], detail(product["tiktok_product_id"], rows))
    context = product_prompt_context(studio.product_context(product["id"]))
    assert context["gia_ban"] == "299.889đ" and context["gia_goc"] == "399.000đ" and "khoang_gia" not in context
    assert 349889 not in allowed_money(context)
    assert product_brief(studio.product_context(product["id"]), on_air_today=True)["gia_ban"] == "299.889đ"


def test_the_ai_never_sees_the_stock_count(studio):
    product = next(iter(synced(studio, tiktok_row("Áo")).values()))
    rows = [{"color": "Đen", "size": "M", "stock": 950, "sale_price": 189000, "price": None}]
    studio.set_setting("product_detail:" + product["id"], detail(product["tiktok_product_id"], rows))
    system, user = reply_prompt("k thấy có sz m màu đen ạ", "", studio.product_context(product["id"]))
    assert "950" not in user and '"còn hàng"' in user
    assert "KHÔNG BAO GIỜ nói số lượng tồn kho" in system and "chọn phân loại" in system


def test_variants_of_another_tiktok_product_are_ignored(studio):
    product = next(iter(synced(studio, tiktok_row("Áo")).values()))
    studio.set_setting("product_detail:" + product["id"], detail("1111111111111111111", BAIT))
    assert studio.product_context(product["id"])["variants"] == []
    assert "bien_the" not in product_prompt_context(studio.product_context(product["id"]))


def test_general_price_question_gets_a_style(studio):
    product = next(iter(synced(studio, tiktok_row("Áo")).values()))
    studio.set_setting("product_detail:" + product["id"], detail(product["tiktok_product_id"], BAIT))
    context = studio.product_context(product["id"])
    system, user = reply_prompt("giá sao shop", "", context, price_style="hoi_lai")
    assert json.loads(user.removeprefix("DATA:\n"))["CACH_BAO_GIA_CHUNG"] == "hoi_lai"
    assert "CACH_BAO_GIA_CHUNG" in system
    styles = {json.loads(reply_prompt("giá sao", "", context)[1].removeprefix("DATA:\n"))["CACH_BAO_GIA_CHUNG"]
              for _ in range(60)}
    assert styles == {"khoang_gia", "hoi_lai", "ca_hai"}
    plain = next(p for p in synced(studio, tiktok_row("Quần")).values() if p["name"] == "Quần")
    assert "CACH_BAO_GIA_CHUNG" not in reply_prompt("giá sao", "", studio.product_context(plain["id"]))[1]


class DetailBrowser:
    def __init__(self, fail: dict | None = None):
        self.read: list[str] = []
        self.fail = fail or {}

    def status(self):
        return {"state": "ready", "browser_open": True, "login_open": False}

    def scan_products(self):
        return self.scan

    def read_product_detail(self, product_id):
        self.read.append(product_id)
        if product_id in self.fail:
            raise self.fail[product_id]
        return {"product_id": product_id, "variants": BAIT, "read_at": "9999-01-01T00:00:00.000000Z"}

    def close(self):
        pass


def run_sync(studio, browser, rows, *, live=False):
    browser.scan = {"product_snapshot": {"complete": True, "products": rows}, "account_profile": ACCOUNT}
    connector = TikTokConnector(studio, browser_factory=lambda _: browser, image_fetcher=lambda url: None)
    connector.live_running = lambda: live
    connector.sync()
    connector._details.join(timeout=10)
    return connector


def test_sync_reads_variants_of_every_synced_product(studio):
    rows = [tiktok_row("A"), tiktok_row("B")]
    browser = DetailBrowser()
    connector = run_sync(studio, browser, rows)
    assert sorted(browser.read) == sorted(r["product_id"] for r in rows)
    assert studio.detail_jobs() == []
    assert connector.status()["details"] == {"running": False, "done": 2, "total": 2, "failed": 0, "stopped": ""}
    for product in studio.dispatch("studio.products.list", {})["products"]:
        assert len(studio.product_context(product["id"])["variants"]) == 3


def test_sync_skips_a_failing_page_and_stops_on_verification(studio):
    rows = [tiktok_row("A"), tiktok_row("B")]
    browser = DetailBrowser({rows[0]["product_id"]: RuntimeError("timeout")})
    connector = run_sync(studio, browser, rows)
    assert connector.status()["details"]["failed"] == 1 and connector.status()["details"]["done"] == 1
    assert [job["tiktok_product_id"] for job in studio.detail_jobs()] == [rows[0]["product_id"]]

    blocked = DetailBrowser({r["product_id"]: StudioError("TIKTOK_VERIFICATION", "TikTok yêu cầu xác minh.")
                             for r in rows})
    connector = run_sync(studio, blocked, rows)
    assert len(blocked.read) == 1  # never keeps opening pages behind a verification wall
    assert connector.status()["details"]["stopped"] == "TikTok yêu cầu xác minh."


def test_no_product_page_is_opened_while_live_plays(studio):
    browser = DetailBrowser()
    connector = run_sync(studio, browser, [tiktok_row("A")], live=True)
    assert browser.read == []
    assert "LIVE" in connector.status()["details"]["stopped"]


def test_product_list_shows_the_shop_read_from_the_product_page(studio):
    products = synced(studio, tiktok_row("Áo"), tiktok_row("Áo"))
    first, second = products.values()
    studio.set_setting("product_detail:" + first["id"], {**detail(first["tiktok_product_id"], []), "seller": "Shop A"})
    studio.set_setting("product_detail:" + second["id"], {**detail("1111111111111111111", []), "seller": "Shop B"})
    listed = {p["id"]: p for p in studio.dispatch("studio.products.list", {})["products"]}
    assert listed[first["id"]]["shop_name"] == "Shop A"
    assert listed[second["id"]]["shop_name"] is None  # detail of another TikTok product
