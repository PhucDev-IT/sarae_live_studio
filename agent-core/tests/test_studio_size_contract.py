"""Size-chart data survives save/reload and reaches the deterministic advisor."""
import json

import pytest

from sarae_agent.studio.ai import PRODUCT_SCHEMA, product_prompt_context
from sarae_agent.studio.models import StudioError, product_facts
from test_studio_ai import ai_for, studio, isolated_environment
from studio_helpers import create_product


def test_legacy_chart_keeps_its_contract():
    facts = product_facts({"sizes": [{"size": "m", "weight_min": 45, "weight_max": 55}]})
    assert "size_by" not in facts
    assert "waist_min" not in facts["sizes"][0]


@pytest.mark.parametrize("patch", [
    {"size_by": "other"}, {"size_by": "waist"},
    {"size_by": "waist", "sizes": [{"size": "S", "waist_max": 69}, {"size": "M", "bust_min": 80}]},
    {"sizes": [{"size": "M", "waist_min": 70, "waist_max": 60}]},
    {"sizes": [{"size": "M", "bust_min": True}]},
    {"sizes": [{"size": "M", "bust_max": 201}]},
])
def test_invalid_waist_charts_are_rejected(patch):
    with pytest.raises(StudioError):
        product_facts(patch)


def test_waist_mode_accepts_an_open_end():
    # "eo dưới 70 S" (P031, live 15 Dec 2026): a row with only one end of the waist range
    facts = product_facts({"size_by": "waist", "sizes": [{"size": "S", "waist_max": 69},
                                                         {"size": "M", "waist_min": 70, "waist_max": 76},
                                                         {"size": "L", "waist_min": 77}]})
    assert facts["size_by"] == "waist"
    assert facts["sizes"][0] == {"size": "S", "note": "", "weight_min": None, "weight_max": None, "height_min": None,
                                 "height_max": None, "waist_max": 69}
    from sarae_agent.studio.sizing import advice_for
    assert advice_for("eo 65 mặc size gì", None, facts["sizes"], size_by="waist")["cau_mau"] == "Eo 65 thì size S nha."
    assert advice_for("eo 80 mặc size gì", None, facts["sizes"], size_by="waist")["cau_mau"] == "Eo 80 thì size L nha."


def test_saved_waist_chart_drives_advice_without_weight(studio):
    product = create_product(studio, "Quần vải không co giãn")
    facts = {"size_by": "waist", "sizes": [
        {"size": "S", "waist_min": 60, "waist_max": 65, "bust_min": 78, "bust_max": 84},
        {"size": "M", "waist_min": 66, "waist_max": 71}]}
    product = studio.dispatch("studio.products.update", {"id": product["id"], "facts": facts})["product"]
    assert product["facts"]["size_by"] == "waist"
    ai, fake = ai_for(studio, {"intent": "SIZE", "reply": "Mình mặc size S nha.", "needs_review": False})
    ai.reply({"comment": "eo 64 mặc size gì", "product_id": product["id"]}, smart_size=True)
    data = json.loads(fake.calls[0]["body"]["contents"][0]["parts"][0]["text"].split("DATA:\n", 1)[1])
    assert data["TU_VAN_SIZE"]["size"] == "S"
    assert data["TU_VAN_SIZE"]["chon_theo"] == "vong_eo"
    assert "ly_do" not in data["TU_VAN_SIZE"]
    assert "cau_mau" in data["TU_VAN_SIZE"]
    context = product_prompt_context(product)["thong_tin"]
    assert context["bang_size_chi_theo"] == ["vòng eo", "vòng ngực"]
    assert "weight_min" not in context["sizes"][0]
    assert PRODUCT_SCHEMA["properties"]["facts"]["properties"]["size_by"]["enum"] == ["weight", "waist"]


def test_analysis_sized_by_the_waist_without_a_waist_on_every_row_keeps_the_weight(studio):
    product = create_product(studio, "Váy dạ")
    answer = {"description": "Váy dạ", "warnings": [], "facts": {"size_by": "waist", "sizes": [
        {"size": "S", "weight_min": 40, "weight_max": 49, "waist_max": 69},
        {"size": "M", "weight_min": 50, "weight_max": 58}]}}
    ai, _ = ai_for(studio, answer)
    result = ai.product_analyze({"id": product["id"], "text": "S eo dưới 70, M 50-58kg"})
    assert "size_by" not in result["facts"]
    assert result["facts"]["sizes"][0]["waist_max"] == 69
    assert any("thiếu vòng eo" in warning for warning in result["warnings"])
    # every row with a waist (one end is enough): the waist is kept
    answer["facts"]["sizes"][1]["waist_min"] = 70
    ai, _ = ai_for(studio, answer)
    assert ai.product_analyze({"id": product["id"], "text": "nguồn"})["facts"]["size_by"] == "waist"


def test_waist_product_prompt_matches_what_the_advisor_says():
    from sarae_agent.studio.ai import reply_prompt
    from sarae_agent.studio.sizing import ASK_WEIGHT, advice_for
    sizes = [{"size": "S", "weight_min": 40, "weight_max": 49, "waist_max": 69},
             {"size": "M", "weight_min": 50, "weight_max": 58, "waist_min": 70, "waist_max": 76}]
    # a height alone on a product sized by the waist: the advisor asks the weight, and rule 5b says so
    assert advice_for("1m58 mặc size gì", None, sizes, size_by="waist")["cau_mau"] == ASK_WEIGHT
    assert advice_for("52kg mặc size gì", None, sizes, size_by="waist")["cau_mau"].endswith("xin thêm vòng eo để shop tư vấn chuẩn hơn nha.")
    system, _ = reply_prompt("1m58 mặc size gì", "Lan", None)
    rule = system.split("5b.")[1].split("6.")[0]
    assert "chỉ cho chiều cao thì xin cân nặng" in rule and "xin thêm vòng eo" in rule
    assert "không bắt khách cho cân nặng" not in rule
