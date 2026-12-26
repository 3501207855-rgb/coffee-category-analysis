"""包装层级的反例测试。显式总件数和列表价对应的实际下单选项必须分开。"""
from pathlib import Path
import sys

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import analyze
import analyze_crossday
import build_multichannel


@pytest.mark.parametrize("title,inner,outer,ml,g", [
    ("京东京造 纯冷萃咖啡液 胶囊咖啡540ml(18ml X 30颗)*2盒", 30, 2, 1080, None),
    ("咖啡液 1080ml（18ml × 30颗） × 2盒", 30, 2, 1080, None),
    ("咖啡液200ml*10袋*2盒", 10, 2, 4000, None),
    ("咖啡液 3条*33g×2盒", 3, 2, None, 198),
    ("5.3g*10粒*2盒", 10, 2, None, 106),
    ("9条*3盒", 9, 3, None, None),
    ("24枚*3袋", 24, 3, None, None),
    ("25ml*10袋 *4盒", 10, 4, 1000, None),
])
def test_multiply_explicit_outer_packs_once(title, inner, outer, ml, g):
    parsed = analyze.parse_spec(title)
    assert not parsed["pack_ambiguous"]
    assert parsed["unit_count"] == inner * outer
    assert (parsed["pack_inner"], parsed["pack_outer"]) == (inner, outer)
    assert parsed["total_ml"] == ml and parsed["total_g"] == g


@pytest.mark.parametrize("title", [
    "冷萃咖啡液500ml*4瓶/15瓶", "500ML*6瓶/3瓶装", "1L*12瓶 / 6瓶",
    "215ml整箱12/24瓶", "500ml*0瓶", "2瓶*0ml", "0ml×6瓶",
    "咖啡液 540ml（18ml*20颗）*2盒", "经典咖啡液15ml×15条 生椰25ml*9袋",
    "咖啡液25ml*5盒 45杯", "10条/盒 原味200ml+提拉米苏200ml",
    "15ml*6条*2盒*3箱", "咖啡液15ml×15条 椰香15g*7袋",
])
def test_conflict_never_falls_back_to_single_bottle(title):
    parsed = analyze.parse_spec(title)
    assert parsed["pack_ambiguous"]
    assert parsed["unit_count"] is parsed["total_ml"] is parsed["total_g"] is None
    assert parsed["count_known"] == 0
    rows = build_multichannel.derive_prices(pd.DataFrame([{**parsed, "price": 26.5}]))
    assert rows.filter(regex="^price_per_").isna().all().all()
    assert analyze_crossday.spec_signature(rows).eq("").all()


def test_box_label_and_promo_are_not_a_multiplier():
    for title, total in [
        ("美式咖啡液30杯*25ml (5盒独立包装)", 750),
        ("咖啡液225ml（25ml*9）盒装", 225),
        ("咖啡液15ml×15条 冷萃咖啡液15ml*15条", 225),
        ("咖啡液15ml*15条 任选3盒", 225),
    ]:
        spec = analyze.parse_spec(title)
        assert spec["total_ml"] == total and spec["pack_outer"] is None


def test_equivalent_total_but_different_box_structure_is_not_an_exact_match():
    labels = ["18ml*30颗*2盒", "18ml*60颗"]
    rows = pd.DataFrame([analyze.parse_spec(t) for t in labels])
    assert rows.total_ml.tolist() == [1080, 1080]
    assert analyze_crossday.spec_signature(rows).nunique() == 2
