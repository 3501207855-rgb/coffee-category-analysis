"""样本质量标记与分层口径的单元测试。"""
import os
import sys

import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import quality  # noqa: E402


# ---------------------------------------------------------------- 临期标记

@pytest.mark.parametrize("title,expect", [
    ("瑞幸咖啡液 临期27年1月 特价处理", True),
    ("某品牌咖啡液 清仓价", True),
    ("瑞幸咖啡液 常规装", False),
    ("咖啡液 保质期到2027年", True),
])
def test_mark_expiry(title, expect):
    assert quality.mark_expiry(title) is expect


# ---------------------------------------------------------------- 促销三态

@pytest.mark.parametrize("title,is_ad,expect", [
    ("咖啡液 百亿补贴 到手价", "0", "是"),
    ("咖啡液 限时活动", "1", "是"),
    ("咖啡液 常规规格", "0", "否"),
    ("咖啡液 常规规格", "1", "未判定"),
])
def test_mark_promo_three_states(title, is_ad, expect):
    assert quality.mark_promo(title, is_ad) == expect


# ---------------------------------------------------------------- 店铺类型

@pytest.mark.parametrize("shop,brand,expect", [
    ("瑞幸即享咖啡京东自营旗舰店", "瑞幸", "官方"),
    ("回头客30万雀巢官方旗舰店", "雀巢", "官方"),
    ("We are Manner官方旗舰店", "manner", "官方"),
    # 淘宝上的第三方分销店，不能因为带"旗舰店"就算官方
    ("回头客10万花田萃旗舰店", "花田萃", "经销商"),
    ("角山侠食品专营店", "瑞幸", "经销商"),
    # 品牌未识别 -> 未判定，不能猜
    ("某不知名小店", "未识别", "未判定"),
    ("京东自营专区", "未识别", "未判定"),
])
def test_mark_shop_type(shop, brand, expect):
    assert quality.mark_shop_type(shop, brand) == expect


def test_mark_shop_type_empty_shop():
    assert quality.mark_shop_type("", "瑞幸") == "未判定"


# ---------------------------------------------------------------- 价格变异

def test_price_variation_by_item():
    obs = pd.DataFrame({
        "platform": ["taobao", "taobao", "taobao", "taobao"],
        "item_id": ["A", "A", "B", "C"],
        "price": [10.0, 20.0, 5.0, 7.0],
    })
    var = quality.price_variation_by_item(obs)
    # A 被观测两次，10 -> 20，相对变异 1.0
    assert var[("taobao", "A")] == pytest.approx(1.0)
    # B 和 C 只观测一次，不参与
    assert ("taobao", "B") not in var
    assert ("taobao", "C") not in var


def test_flag_quality_adds_columns():
    obs = pd.DataFrame({
        "platform": ["taobao"] * 4,
        "item_id": ["A", "A", "B", "C"],
        "keyword": ["咖啡液"] * 4,
        "title": ["瑞幸咖啡液 临期处理", "瑞幸咖啡液 临期处理",
                  "雀巢咖啡液 常规", "雀巢咖啡液 百亿补贴"],
        "price": [10.0, 20.0, 5.0, 30.0],
        "is_ad": ["0", "0", "0", "1"],
        "shop": ["回头客1万百亿补贴品牌优选"] * 4,
        "brand": ["瑞幸", "瑞幸", "雀巢", "雀巢"],
        "price_per_100ml": [3.0, 6.0, 1.0, 9.0],
    })
    out = quality.flag_quality(obs)
    for col in ["price_var_rel", "suspect_price", "suspect_unit_cost",
                "suspect_ad_low", "suspect_any", "is_expiry", "promo_state",
                "shop_type"]:
        assert col in out.columns, col
    # A 价格 10 -> 20，变异 1.0 > 0.3，命中 S1
    assert bool(out.loc[out["item_id"] == "A", "suspect_price"].any())
    # 前两条标题含临期
    assert int(out["is_expiry"].sum()) == 2
    # 经销商判定：店铺名无品牌词
    assert (out["shop_type"] == "经销商").all()
