# -*- coding: utf-8 -*-
"""跨天复检与边界审计口径的单元测试。

这批测试守的是两类"不会报错但会悄悄给出错数字"的风险：
  1) 样本键错位：人工标注按 sample_key 关联，键一旦由池内位置决定，
     池子一变标注就贴到别的商品上，比率估计失真且不报错。
  2) 跨天口径：复现率有两个方向（首日基数 / 次日基数），
     写文档时必须知道自己引用的是哪一个。
"""
import os
import sys

import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import audit_scope_boundary as asb  # noqa: E402
import config  # noqa: E402


# ---------------------------------------------------------------- 样本键

def test_sample_key_is_derived_from_item_not_pool_position():
    """键必须由商品决定：同一商品在池子里的位置变了，键不能变。"""
    k1 = asb.make_key("missed", "taobao", "1069430154437")
    k2 = asb.make_key("missed", "taobao", "1069430154437")
    assert k1 == k2
    # 不同方向必须给出不同键，否则同一商品在两个方向上的标注会互相污染
    assert k1 != asb.make_key("in", "taobao", "1069430154437")
    # 不同商品必须给出不同键
    assert k1 != asb.make_key("missed", "taobao", "1069430154438")


def test_sample_key_survives_float_item_id():
    """mc_sku.csv 的 item_id 会被读成 float，键不能因此带上 '.0' 后缀。

    带 '.0' 的话键就与人工标注文件里的键对不上，标注会静默丢失。
    """
    assert asb.norm_item_id(1069430154437.0) == "1069430154437"
    assert asb.norm_item_id("1069430154437.0") == "1069430154437"
    assert asb.norm_item_id("1069430154437") == "1069430154437"
    assert asb.make_key("missed", "taobao", 1069430154437.0) == \
        asb.make_key("missed", "taobao", "1069430154437")


def test_manual_annotation_keys_match_their_items():
    """人工标注文件里，键必须与该行的商品一致（错位就直接拒绝出比率）。"""
    path = os.path.join(ROOT, "data", "manual", "scope_boundary_sample.csv")
    if not os.path.exists(path):
        pytest.skip("标注文件不存在")
    s = pd.read_csv(path, encoding="utf-8-sig", dtype=str).fillna("")
    if "sample_key" not in s.columns:
        pytest.skip("标注文件无 sample_key 列")
    for _, r in s.iterrows():
        expect = asb.make_key(asb.PREFIX_OF.get(r["kind"], "x"),
                              r["platform"], r["item_id"])
        assert r["sample_key"] == expect, \
            "键与商品不一致: %s / %s / %s" % (r["sample_key"], r["kind"], r["item_id"])


def test_manual_annotations_are_not_lost():
    """已标注条数不得因重跑抽样而减少。"""
    path = os.path.join(ROOT, "data", "manual", "scope_boundary_sample.csv")
    if not os.path.exists(path):
        pytest.skip("标注文件不存在")
    s = pd.read_csv(path, encoding="utf-8-sig", dtype=str).fillna("")
    assert int((s["gt_in_scope"] != "").sum()) >= 94


# ---------------------------------------------------------------- 跨天复检

def test_crossday_tables_exist():
    tab = os.path.join(ROOT, "output", "tables")
    for name in ["mc_crossday_overall.csv", "mc_crossday_by_keyword.csv"]:
        assert os.path.exists(os.path.join(tab, name)), name


def test_crossday_reproduction_rate_has_both_directions():
    """复现率必须同时给两个方向，单给一个会误导。"""
    path = os.path.join(ROOT, "output", "tables", "mc_crossday_overall.csv")
    if not os.path.exists(path):
        pytest.skip("跨天结果表不存在")
    d = pd.read_csv(path, encoding="utf-8-sig").set_index("指标")
    assert "复现率（首日为基数）" in d.index
    assert "复现率（次日为基数）" in d.index
    a = float(d.loc["复现率（首日为基数）", "值"])
    b = float(d.loc["复现率（次日为基数）", "值"])
    assert 0 < a < 100 and 0 < b < 100
    assert a != b, "两个基数不同则两个方向不应相等（相等说明算错了）"


def test_crossday_only_compares_identical_word_lists():
    """跨天复检只能比同词表的两批数据，不能把 48 词批次混进来。"""
    path = os.path.join(ROOT, "output", "tables", "mc_crossday_by_keyword.csv")
    if not os.path.exists(path):
        pytest.skip("跨天结果表不存在")
    d = pd.read_csv(path, encoding="utf-8-sig")
    tb = d[d["平台"] == "淘宝"]
    assert len(tb) == 12, "淘宝跨天复检应固定 12 个词，实际 %d 个" % len(tb)
    assert (tb["首日商品数"] > 0).all() and (tb["次日商品数"] > 0).all()


def test_crossday_is_outside_the_baseline_cutoff():
    """跨天复检刻意包含截止时间后的数据，因此不能污染基线表。

    这是两条独立的纪律：基线由 DATA_CUTOFF 圈定，
    跨天复检是单独模块、单独结论，不参与基线口径。
    """
    for name in ["mc_obs.csv", "mc_sku.csv", "mc_inscope.csv"]:
        p = os.path.join(ROOT, "data", "processed", name)
        if not os.path.exists(p):
            continue
        df = pd.read_csv(p, encoding="utf-8-sig")
        if "collected_at" in df.columns:
            late = df[df["collected_at"] > config.DATA_CUTOFF]
            assert len(late) == 0, "%s 含 %d 行截止后数据" % (name, len(late))
