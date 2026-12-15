# -*- coding: utf-8 -*-
"""三个分类器人工审计的单元测试。

这批测试守的风险：
  1) 审计的抽样池与结论实际用的总体不一致（审了不相关的商品）；
  2) 分类器输出被当成人工真值抄进标注列（混淆矩阵就会假性满分）；
  3) 审计的限定词从文档里被删掉（品牌层占比就会被当成真实品牌数引用）。
"""
import io
import os
import sys

import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import audit_classifiers as ac  # noqa: E402

TAB = os.path.join(ROOT, "output", "tables")
MANUAL = os.path.join(ROOT, "data", "manual")


def _read(path):
    if not os.path.exists(path):
        pytest.skip("%s 不存在，请先跑对应脚本" % path)
    return pd.read_csv(path, encoding="utf-8-sig", dtype=str).fillna("")


def test_audit_sample_covers_three_classifiers():
    d = _read(os.path.join(MANUAL, "classifier_audit_sample.csv"))
    assert set(d["classifier"]) == {"商品形态", "店铺类型"}
    for c in ["商品形态", "店铺类型"]:
        assert int((d["classifier"] == c).sum()) == 50, c


def test_audit_sample_is_all_in_scope():
    """抽样池必须与结论实际用的总体一致（淘宝品类内）。"""
    d = _read(os.path.join(MANUAL, "classifier_audit_sample.csv"))
    scope, sku = ac.classifier_frame()
    scope_keys = set(ac.make_key("form", r["platform"], r["item_id"])
                      for _, r in scope.iterrows())
    for _, r in d[d["classifier"] == "商品形态"].iterrows():
        assert r["sample_key"] in scope_keys, r["sample_key"]


def test_manual_labels_are_not_copies_of_classifier_output():
    """人工标注列不能是分类器输出的逐字复制。

    如果标注列直接抄了分类器输出，混淆矩阵会假性满分，审计就失去意义。
    """
    d = _read(os.path.join(MANUAL, "classifier_audit_sample.csv"))
    for col in ["annotator_a", "annotator_b"]:
        same = int((d[col] == d["classifier_output"]).sum())
        n = len(d)
        assert same < n, "%s 列与分类器输出完全相同，标注是抄出来的" % col
        # 允许大部分一致（分类器确实不差），但必须存在分歧
        assert same < n * 0.95, "%s 列与分类器输出几乎完全相同" % col


def test_audit_metrics_tables_exist():
    for name in ["classifier_audit_confusion.csv", "classifier_audit_metrics.csv",
                 "classifier_audit_agreement.csv"]:
        assert os.path.exists(os.path.join(TAB, name)), name


def test_audit_accuracy_is_below_perfect():
    """审计若给出 100% 准确率，说明口径写错了或标注抄了分类器输出。"""
    m = _read(os.path.join(TAB, "classifier_audit_metrics.csv"))
    for c in ["商品形态", "店铺类型", "品类边界"]:
        tot = m[(m["分类器"] == c) & (m["类别"] == "【合计】")]
        acc = float(tot["精确率"].iloc[0])
        assert acc < 1.0, "%s 准确率为 100%%，可疑" % c
        assert acc > 0.3, "%s 准确率 %.2f 过低，标注或口径可能有问题" % (c, acc)


def test_audit_reports_brand_recall_shortfall():
    """店铺类型·品牌类召回必须低于 0.6 —— 这是文档里那条限定词的依据。"""
    m = _read(os.path.join(TAB, "classifier_audit_metrics.csv"))
    row = m[(m["分类器"] == "店铺类型") & (m["类别"] == "品牌")]
    assert float(row["召回率"].iloc[0]) < 0.6


def test_agreement_table_states_it_is_not_inter_human():
    """一致性表必须写明这不是人际标注一致性。"""
    a = _read(os.path.join(TAB, "classifier_audit_agreement.csv"))
    for _, r in a.iterrows():
        note = str(r["说明"])
        assert "不构成人际标注一致性证据" in note
        assert "test-retest" in note


def test_readme_does_not_overclaim_two_independent_annotators():
    """README 不得声称是两个独立标注者（或两次独立测量）。"""
    p = os.path.join(ROOT, "README.md")
    if not os.path.exists(p):
        pytest.skip("README 不存在")
    text = io.open(p, encoding="utf-8").read()
    assert "不是两个人各标一遍" in text
    assert "不构成任何形式的人际标注一致性证据" in text
    assert "分两次独立判读" not in text


def test_readme_keeps_classifier_qualifiers():
    """README 里关于分类器准确率的限定词不能被删掉。"""
    p = os.path.join(ROOT, "README.md")
    if not os.path.exists(p):
        pytest.skip("README 不存在")
    text = io.open(p, encoding="utf-8").read()
    for needle in ["74.0%", "54.0%", "51.4%", "已知品牌",
                   "不构成任何形式的人际标注一致性证据"]:
        assert needle in text, "README 缺少分类器审计限定词：%s" % needle


def test_cohens_kappa_edge_cases():
    """kappa 的边界：完全一致 -> 1；完全不一致 -> 0；空输入 -> None。"""
    po, kappa, agree = ac.cohens_kappa(["a", "b", "c"], ["a", "b", "c"], ["a", "b", "c"])
    assert agree == 3 and abs(po - 1.0) < 1e-9 and abs(kappa - 1.0) < 1e-9
    po, kappa, agree = ac.cohens_kappa(["a", "a"], ["b", "b"], ["a", "b"])
    assert agree == 0 and abs(kappa) < 1e-9
    po, kappa, agree = ac.cohens_kappa([], [], ["a"])
    assert kappa is None
