# -*- coding: utf-8 -*-
"""解析准确率报告：用当前解析规则对人工标注样本重新打分。

准确率怎么算
------------
把当前解析结果与人工标注真值逐字段比对，完全一致记 1 分，否则记 0 分。
固定标注来自 data/manual/parse_accuracy_gt.csv。它曾用于调规则，且有内层件数与总件数的口径分歧。
评分用于回归核对。每条分歧保留标注原文，不根据当前代码修改历史读数。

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
output/tables/parse_accuracy_report.csv     总体相符率 + Wilson 参考区间
output/tables/parse_accuracy_by_layer.csv   分层准确率
output/tables/parse_accuracy_errors.csv     错误明细与错误类型
data/processed/parse_accuracy_eval.csv      逐条打分明细
"""
import math
import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import analyze  # noqa: E402

SEED = 20261214
GT_CSV = os.path.join(ROOT, "data", "manual", "parse_accuracy_gt.csv")
TAB_DIR = os.path.join(ROOT, "output", "tables")
Z95 = 1.959963984540054


def wilson_ci(x, n, z=Z95):
    """Wilson 得分区间。

    为什么不用 bootstrap：对 0/1 向量做百分位 bootstrap，在全对的样本上会得到
    退化的 [100%, 100%]，把不确定性说成零。128 条全对时，真实的 95% 下界
    约为 97%，Wilson 区间能如实给出这个宽度。
    """
    if n <= 0:
        return None, None
    p = x / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = (z / denom) * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, center - half), min(1.0, center + half)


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
        # 可判定 = 真值里确实有值（不是标注缺失导致的弃权）
        brand_dec = int(g_brand not in ("", "未识别"))
        spec_dec = int(g_spec_v is not None)
        count_dec = int(g_count is not None)
        whole_dec = spec_dec
        brand_abst = int(brand == "未识别")
        spec_abst = int(p_spec_v is None)
        count_abst = int(p_count is None)
        whole_abst = int(p_whole == 0)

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
            "pack_inner": sp["pack_inner"], "pack_outer": sp["pack_outer"],
            "pack_ambiguous": sp["pack_ambiguous"],
            "gt_whole_available": int(g_whole), "parsed_whole_available": p_whole,
            "brand_ok": brand_ok, "spec_ok": spec_ok, "count_ok": count_ok,
            "whole_ok": whole_ok,
            "brand_decidable": brand_dec, "spec_decidable": spec_dec,
            "count_decidable": count_dec, "whole_decidable": whole_dec,
            "brand_abstain": brand_abst, "spec_abstain": spec_abst,
            "count_abstain": count_abst, "whole_abstain": whole_abst,
            "error_fields": "/".join(err), "note": r["gt_note"],
        })

    ev = pd.DataFrame(rows)
    os.makedirs(TAB_DIR, exist_ok=True)
    ev.to_csv(os.path.join(ROOT, "data", "processed", "parse_accuracy_eval.csv"),
              index=False, encoding="utf-8-sig", lineterminator="\n")

    fields = [("品牌", "brand_ok", "brand_decidable", "brand_abstain"),
              ("规格", "spec_ok", "spec_decidable", "spec_abstain"),
              ("件数", "count_ok", "count_decidable", "count_abstain"),
              ("整件量可算", "whole_ok", "whole_decidable", "whole_abstain")]
    rep = []
    cond = []
    for name, col, dcol, acol in fields:
        v = ev[col].astype(float).to_numpy()
        d = ev[dcol].astype(float).to_numpy()
        a = ev[acol].astype(float).to_numpy()
        n, x = len(v), int(v.sum())
        acc = round(x / n * 100, 2)
        lo, hi = wilson_ci(x, n)
        ok = acc >= 95
        treat = "-" if ok else "准确率未达 95%，结论中该字段降级说明（错误类型见 parse_accuracy_errors.csv）"
        rep.append({"字段": name, "样本量n": n, "正确数": x, "准确率%": acc,
                    "CI95下": round(lo * 100, 2), "CI95上": round(hi * 100, 2),
                    "区间算法": "Wilson",
                    "是否达到95%": "达标" if ok else "未达标", "未达标时处理": treat})
        nd = int(d.sum())
        xd = int(v[d == 1].sum())
        clo, chi = wilson_ci(xd, nd)
        abst = int((d == 0).sum())
        abst_ok = int(((d == 0) & (a == 1)).sum())
        cond.append({"字段": name, "全体样本量": n, "全体正确数": x,
                     "全体准确率%": acc,
                     "可判定行数": nd,
                     "条件准确率%": round(xd / nd * 100, 2) if nd else None,
                     "条件CI95下": round(clo * 100, 2) if nd else None,
                     "条件CI95上": round(chi * 100, 2) if nd else None,
                     "弃权行数": abst, "弃权且解析同样弃权": abst_ok})
    rep = pd.DataFrame(rep)
    rep.to_csv(os.path.join(TAB_DIR, "parse_accuracy_report.csv"), index=False,
               encoding="utf-8-sig", lineterminator="\n")
    cond = pd.DataFrame(cond)
    cond.to_csv(os.path.join(TAB_DIR, "parse_accuracy_conditional.csv"), index=False,
                encoding="utf-8-sig", lineterminator="\n")

    # 词典消融基线：同一批真值上，第一版品牌词典的品牌准确率
    base = []
    for _, r in gt.iterrows():
        b, _, _ = analyze.parse_brand(str(r["title"]), str(r["shop"]),
                                      analyze.BRAND_KEYWORDS_V1)
        base.append(int(b == str(r["gt_brand"]).strip()))
    xb, nb = sum(base), len(base)
    blo, bhi = wilson_ci(xb, nb)
    cur_x = int(ev["brand_ok"].sum())
    clo2, chi2 = wilson_ci(cur_x, len(ev))
    baseline = pd.DataFrame([
        {"规则版本": "第一版品牌词典（人工核对前）", "字段": "品牌",
         "样本量n": nb, "正确数": xb, "准确率%": round(xb / nb * 100, 2),
         "CI95下": round(blo * 100, 2), "CI95上": round(bhi * 100, 2),
         "说明": "BRAND_KEYWORDS_V1，见 src/analyze.py"},
        {"规则版本": "当前词典（三轮补充后）", "字段": "品牌",
         "样本量n": len(ev), "正确数": cur_x, "准确率%": round(cur_x / len(ev) * 100, 2),
         "CI95下": round(clo2 * 100, 2), "CI95上": round(chi2 * 100, 2),
         "说明": "BRAND_KEYWORDS，见 src/analyze.py"},
    ])
    baseline.to_csv(os.path.join(TAB_DIR, "parse_accuracy_baseline.csv"), index=False,
                    encoding="utf-8-sig", lineterminator="\n")

    layers = []
    for lay, g in ev.groupby("layer"):
        row = {"分层": lay, "样本量n": len(g)}
        for name, col, dcol, acol in fields:
            row[name + "准确率%"] = round(float(g[col].mean()) * 100, 2)
        layers.append(row)
    pd.DataFrame(layers).to_csv(os.path.join(TAB_DIR, "parse_accuracy_by_layer.csv"),
                                index=False, encoding="utf-8-sig", lineterminator="\n")

    dict_words = {w.lower() for w in analyze.BRAND_KEYWORDS}
    def describe(row, prefix):
        val, unit, count = [row[prefix + "_" + name] for name in ["spec_value", "spec_unit", "count"]]
        spec = "未识别" if pd.isna(val) or pd.isna(unit) else f"{val:g} {unit}"
        n = "未识别" if pd.isna(count) else f"{count:g}"
        return f"{row[prefix + '_brand']} / 单件 {spec} / 件数 {n}"

    errs = []
    for _, r in ev[ev["error_fields"] != ""].iterrows():
        kinds = []
        if not r["brand_ok"]:
            if str(r["gt_brand"]).strip().lower() in dict_words:
                kinds.append("品牌误切")
            else:
                kinds.append("品牌词典缺词")
        if not r["spec_ok"]:
            if pd.isna(r["gt_spec_value"]) and pd.notna(r["parsed_spec_value"]):
                kinds.append("规格口径错配(标注缺失但解析出值)")
            elif pd.notna(r["gt_spec_value"]) and pd.isna(r["parsed_spec_value"]):
                kinds.append("规格漏识别")
            elif r["gt_spec_unit"] != r["parsed_spec_unit"]:
                kinds.append("规格单位错")
            else:
                kinds.append("规格数值错")
        if not r["count_ok"]:
            if pd.isna(r["gt_count"]) and pd.notna(r["parsed_count"]):
                kinds.append("件数多算（标注未给件数）")
            elif pd.notna(r["gt_count"]) and pd.isna(r["parsed_count"]):
                kinds.append("未识别标注中的件数")
            elif pd.notna(r["pack_outer"]) and r["pack_inner"] == r["gt_count"]:
                kinds.append("内盒件数与多盒总件数口径不同")
            else:
                kinds.append("件数数值不同")
        if not r["whole_ok"]:
            kinds.append("整件量判定不一致")
        errs.append({"sample_key": r["sample_key"], "layer": r["layer"],
                     "title": r["title"], "错误字段": r["error_fields"],
                     "错误类型": "; ".join(kinds),
                     "标注": describe(r, "gt"), "解析": describe(r, "parsed"),
                     "说明": r["note"]})
    pd.DataFrame(errs).to_csv(os.path.join(TAB_DIR, "parse_accuracy_errors.csv"),
                              index=False, encoding="utf-8-sig", lineterminator="\n")

    print("=" * 66)
    print("解析准确率（人工标注真值比对，n=%d，Wilson 95%% 区间）" % len(ev))
    print("=" * 66)
    print(rep.to_string(index=False))
    print()
    print("- 条件准确率（只在真值有值的行上计算，剔除弃权）-")
    print(cond.to_string(index=False))
    print()
    print("- 词典消融基线 -")
    print(baseline.to_string(index=False))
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
