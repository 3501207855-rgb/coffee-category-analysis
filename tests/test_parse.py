"""解析函数单元测试。

覆盖任务书列出的情形：
  * 件数在前（"3条*33g"）
  * 规格在前（"15ml*30"）
  * 只有单件规格（"250ml"）
  * 只有件数（"32杯盒装"）
  * 毫升与克不互换（容量不能当重量用，反之亦然）
  * 品牌误切
  * 单件即整件的大规格（1L / 1kg）——这一条曾经有 bug：
    阈值比较前未换算单位，导致 1L 整件装被误判为"单件量不足"而丢失整件量。

运行：pytest tests/ -v
"""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import analyze  # noqa: E402
import quality  # noqa: E402


# ---------------------------------------------------------------- 规格解析

@pytest.mark.parametrize("title,expect_ml,expect_g,expect_count", [
    # 件数在前
    ("瑞幸浓缩咖啡液3条*33g", None, 99.0, 3),
    ("咖啡液 2袋*25ml", 50.0, None, 2),
    # 规格在前
    ("瑞幸冷萃咖啡液25ml*9袋", 225.0, None, 9),
    ("意式咖啡液18ml*100颗", 1800.0, None, 100),
    # 只有单件规格（大件，按单件即整件）
    ("商用咖啡液1L", 1000.0, None, None),
    ("商用咖啡液1kg", None, 1000.0, None),
    ("咖啡液500ml", 500.0, None, None),
    # 只有件数
    ("咖啡液32杯盒装", None, None, 32),
    # 单件规格 + 邻近件数
    ("浓缩咖啡液250ml 12杯", 3000.0, None, 12),
])
def test_parse_spec_forms(title, expect_ml, expect_g, expect_count):
    s = analyze.parse_spec(title)
    if expect_ml is not None:
        assert s["total_ml"] == pytest.approx(expect_ml), title
    if expect_g is not None:
        assert s["total_g"] == pytest.approx(expect_g), title
    if expect_count is not None:
        assert s["unit_count"] == expect_count, title


def test_parse_spec_missing_is_none_not_zero():
    """解析不出规格时必须是 None（缺失），不能是 0。

    这条直接决定统计分母是否被污染：若填 0，这些样本会以 0 元/100ml 进入中位数。
    """
    s = analyze.parse_spec("瑞幸咖啡浓缩咖啡液0糖0脂速溶冰美式生椰拿铁摩卡榛果")
    assert s["total_ml"] is None
    assert s["total_g"] is None
    assert s["spec_value"] is None


def test_parse_spec_ml_and_g_not_interchangeable():
    """容量与重量口径必须严格分开，不能互相换算。

    项目明确不做"1kg 咖啡液 ≈ 1L"的密度假设。
    """
    s = analyze.parse_spec("商用咖啡液1kg")
    assert s["total_g"] == pytest.approx(1000.0)
    assert s["total_ml"] is None

    s2 = analyze.parse_spec("商用咖啡液1L")
    assert s2["total_ml"] == pytest.approx(1000.0)
    assert s2["total_g"] is None


def test_single_is_whole_scales_before_threshold():
    """回归测试：1L / 0.5L 整件装必须被计入整件量。

    曾经的 bug：判断"单件量是否达到整件阈值"时直接比较原始 value，
    1L 的原始 value 是 1.0（单位是 L），永远达不到 500ml 阈值，
    于是整件装被判为"单件量不足"，整件量字段变成 None，样本被排除在单位成本之外。
    """
    for title, ml in [("商用咖啡液1L", 1000.0), ("商用咖啡液0.5L", 500.0),
                      ("商用咖啡液750ml", 750.0)]:
        s = analyze.parse_spec(title)
        assert s["total_ml"] == pytest.approx(ml), title


def test_small_single_is_not_whole():
    """小规格单件（如 15ml）不足以推整件量，应保持缺失。"""
    s = analyze.parse_spec("瑞幸浓缩咖啡液15ml")
    assert s["total_ml"] is None


# ---------------------------------------------------------------- 品牌解析

@pytest.mark.parametrize("title,shop,expect", [
    ("luckin coffee瑞幸咖啡浓缩液100条装", "回头客1万百亿补贴品牌优选", "瑞幸"),
    ("雀巢咖啡液", "雀巢官方旗舰店", "雀巢"),
    ("隅田川冷萃咖啡液", "隅田川德奕专卖店", "隅田川"),
])
def test_parse_brand_by_dictionary(title, shop, expect):
    brand, source, _ = analyze.parse_brand(title, shop)
    assert brand == expect
    assert source in ("dict", "title_shop")


def test_parse_brand_not_overcut():
    """不该把品牌词从标题里切错位。"""
    brand, _, _ = analyze.parse_brand("瑞幸咖啡浓缩咖啡液0糖0脂", "某小店")
    assert brand == "瑞幸"


def test_parse_brand_unknown_is_explicit():
    """无法识别时必须显式返回"未识别"，不能猜一个。"""
    brand, source, _ = analyze.parse_brand("某某不知名饮品", "某小店")
    assert brand == "未识别"
    assert source == "none"
