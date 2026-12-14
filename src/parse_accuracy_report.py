# -*- coding: utf-8 -*-
"""解析准确率报告：用当前解析规则对人工标注样本重新打分。

准确率怎么算
------------
把当前解析结果与人工标注真值逐字段比对，完全一致记 1 分，否则记 0 分。
真值来自 data/manual/parse_accuracy_gt.csv（人工逐条核对标题后写入），
不是解析器的输出，所以改规则不会让准确率自动变好——这才使得规则改动前后可以横向比较。

字段口径
--------
品牌   : 解析品牌名与标注品牌名字面一致（标注为“未识别”时同样按字面比对）。
规格   : 单件规格的数值与单位同时一致；标注为缺失时，解析也必须缺失。
件数   : 包装件数的数值一致（不比较单位名，单位名另作辅助统计）。
整件量 : 由标注的规格与件数按公开规则推导是否可算，与解析结果是否给出整件量比对。

抽样只看标题文本（见 src/sample_parse_accuracy.py），不看解析结果，
因此规则改动前后样本集合不变（扩容只做加法），两轮准确率可直接对比。

输出
----
output/tables/parse_accuracy_report.csv     总体准确率 + bootstrap 置信区间
output/tables/parse_accuracy_by_layer.csv   分层准确率
output/tables/parse_accuracy_errors.csv     错误明细与错误类型
data/processed/parse_accuracy_eval.csv      逐条打分明细
"""
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import analyze  # noqa: E402

SEED = 20261214
BOOT = 2000
GT_CSV = os.path.join(ROOT, "data", "manual", "parse_accuracy_gt.csv")
TAB_DIR = os.path.join(ROOT, "output", "tables")


def _num(v):
    """把单元格统一成 float 或 None（空字符串/NaN 都算缺失）。"""
    if v is None:
        return None
    if isinstance(v, str):
        v = v.strip()
        if v == "":
            return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if pd.isna(f):
        return None
    return round(f, 4)


def _scaled(spec_value, spec_unit):
    """按公开口径换算单件量的 ml / g 值。"""
    if spec_value is None or spec_unit is None:
        return None
    if spec_unit in ("ml", "L"):
        return spec_value * (1000 if spec_unit == "L" else 1)
    if spec_unit in ("g", "kg"):
        return spec_value * (1000 if spec_unit == "kg" else 1)
    if spec_unit == "斤":
        return spec_value * 500
    return None


def gt_whole_available(spec_v, spec_u, count, count_known):
    """按公开规则由标注值推导“是否可算整件量”。

    规则（与 src/analyze.py 文档一致）：
    - 标注里同时给出了单件规格与包装件数 => 整件量可算；
    - 没给出件数，但单件量本身达到 500ml / 500g => 视为整件装，可算；
    - 其余情形（件数缺失且单件量很小）=> 不可算，按缺失处理。
    """
    if spec_v is None:
        return False
    if count_known == 1 and count is not None:
        return True
    ml = _scaled(spec_v, spec_u)
    if ml is None:
        return False
    return ml >= 500


def main():
    if not os.path.exists(GT_CSV):
        print("缺少 data/manual/parse_accuracy_gt.csv（人工标注真值）")
        return 1
    gt = pd.read_csv(GT_CSV, encoding="utf-8-sig", dtype=str).fillna("")

    rows = []
    for _, r in gt.iterrows():
        title, shop = str(r["title"]), str(r["shop"])
        brand, brand_src, _ = analyze.parse_brand(title, shop)
        sp = analyze.parse_spec(title)

        g_brand = str(r["gt_brand"]).strip()
        g_spec_v = _num(r["gt_spec_value"])
        g_spec_u = str(r["gt_spec_unit"]).strip() or None
        g_count = _num(r["gt_count"])
        g_ck = _num(r["gt_count_known"])

        p_spec_v = None if sp["spec_value"] is None else round(float(sp["spec_value"]), 4)
        p_spec_u = sp["spec_unit"]
        p_count = None if sp["unit_count"] is None else round(float(sp["unit_count"]), 4)

        brand_ok = int(brand == g_brand)
        spec_ok = int(p_spec_v == g_spec_v and p_spec_u == g_spec_u)
        count_ok = int(p_count == g_count)
        g_whole = gt_whole_available(g_spec_v, g_spec_u, g_count, g_ck)
        p_whole = int(sp["total_ml"] is not None or sp["total_g"] is not None)
        whole_ok = int(g_whole == bool(p_whole))

        err = []
        if not brand_ok:
            err.append("品牌")
        if not spec_ok:
            err.append("规格")
        if not count_ok:
            err.append("件数")
        if not whole_ok:
            err.append("整件量")

        rows.append({
            "sample_key": r["sample_key"], "layer": r["layer"],
            "platform": r["platform"], "item_id": r["item_id"],
            "title": title, "shop": shop,
            "gt_brand": g_brand, "parsed_brand": brand, "brand_source": brand_src,
            "gt_spec_value": g_spec_v, "gt_spec_unit": g_spec_u, "gt_count": g_count,
            "gt_count_known": g_ck, "gt_count_unit": r["gt_count_unit"],
            "parsed_spec_value": p_spec_v, "parsed_spec_unit": p_spec_u,
            "parsed_count": p_count, "parsed_count_unit": sp["unit_name"],
            "gt_whole_available": int(g_whole), "parsed_whole_available": p_whole,
            "brand_ok": brand_ok, "spec_ok": spec_ok, "count_ok": count_ok,
            "whole_ok": whole_ok, "error_fields": "/".join(err), "note": r["gt_note"],
        })

    ev = pd.DataFrame(rows)
    os.makedirs(TAB_DIR, exist_ok=True)
    ev.to_csv(os.path.join(ROOT, "data", "processed", "parse_accuracy_eval.csv"),
              index=False, encoding="utf-8-sig", lineterminator="\n")

    fields = [("品牌", "brand_ok"), ("规格", "spec_ok"), ("件数", "count_ok"),
              ("整件量可算", "whole_ok")]
    rng = np.random.default_rng(SEED)
    rep = []
    for name, col in fields:
        v = ev[col].astype(float).to_numpy()
        idx = rng.integers(0, len(v), size=(BOOT, len(v)))
        means = v[idx].mean(axis=1)
        acc = round(float(v.mean()) * 100, 2)
        lo = round(float(np.quantile(means, 0.025)) * 100, 2)
        hi = round(float(np.quantile(means, 0.975)) * 100, 2)
        ok = acc >= 95
        treat = "-" if ok else "准确率未达 95%，结论中该字段降级说明（错误类型见 parse_accuracy_errors.csv）"
        rep.append({"字段": name, "样本量n": len(v), "正确数": int(v.sum()),
                    "准确率%": acc, "bootstrap_CI95下": lo, "bootstrap_CI95上": hi,
                    "是否达到95%": "达标" if ok else "未达标", "未达标时处理": treat})
    rep = pd.DataFrame(rep)
    rep.to_csv(os.path.join(TAB_DIR, "parse_accuracy_report.csv"), index=False,
               encoding="utf-8-sig", lineterminator="\n")

    layers = []
    for lay, g in ev.groupby("layer"):
        row = {"分层": lay, "样本量n": len(g)}
        for name, col in fields:
            row[name + "准确率%"] = round(float(g[col].mean()) * 100, 2)
        layers.append(row)
    pd.DataFrame(layers).to_csv(os.path.join(TAB_DIR, "parse_accuracy_by_layer.csv"),
                                index=False, encoding="utf-8-sig", lineterminator="\n")

    dict_words = {w.lower() for w in analyze.BRAND_KEYWORDS}
    errs = []
    for _, r in ev[ev["error_fields"] != ""].iterrows():
        kinds = []
        if not r["brand_ok"]:
            if str(r["gt_brand"]).strip().lower() in dict_words:
                kinds.append("品牌误切")
            else:
                kinds.append("品牌词典缺词")
        if not r["spec_ok"]:
            if r["gt_spec_value"] is None and r["parsed_spec_value"] is not None:
                kinds.append("规格口径错配(标注缺失但解析出值)")
            elif r["gt_spec_value"] is not None and r["parsed_spec_value"] is None:
                kinds.append("规格漏识别")
            elif r["gt_spec_unit"] != r["parsed_spec_unit"]:
                kinds.append("规格单位错")
            else:
                kinds.append("规格数值错")
        if not r["count_ok"]:
            if r["gt_count"] is None and r["parsed_count"] is not None:
                kinds.append("件数多算(标注不可判定)")
            elif r["gt_count"] is not None and r["parsed_count"] is None:
                kinds.append("件数漏识别")
            else:
                kinds.append("件数数值错")
        if not r["whole_ok"]:
            kinds.append("整件量判定不一致")
        errs.append({"sample_key": r["sample_key"], "layer": r["layer"],
                     "title": r["title"], "错误字段": r["error_fields"],
                     "错误类型": "; ".join(kinds),
                     "标注": "brand=%s spec=%s %s count=%s" % (
                         r["gt_brand"], r["gt_spec_value"], r["gt_spec_unit"], r["gt_count"]),
                     "解析": "brand=%s spec=%s %s count=%s" % (
                         r["parsed_brand"], r["parsed_spec_value"], r["parsed_spec_unit"],
                         r["parsed_count"]),
                     "说明": r["note"]})
    pd.DataFrame(errs).to_csv(os.path.join(TAB_DIR, "parse_accuracy_errors.csv"),
                              index=False, encoding="utf-8-sig", lineterminator="\n")

    print("=" * 66)
    print("解析准确率（人工标注真值比对，n=%d，bootstrap %d 次）" % (len(ev), BOOT))
    print("=" * 66)
    print(rep.to_string(index=False))
    print()
    print("- 分层准确率 -")
    for row in layers:
        print("  %-14s n=%3d | 品牌 %5.1f%% | 规格 %5.1f%% | 件数 %5.1f%% | 整件量 %5.1f%%" % (
            row["分层"], row["样本量n"], row["品牌准确率%"], row["规格准确率%"],
            row["件数准确率%"], row["整件量可算准确率%"]))
    print()
    print("- 错误明细（%d 条）-" % len(errs))
    for e in errs:
        print("  %-10s | %-40s | %s" % (e["错误字段"], str(e["title"])[:38], e["错误类型"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
