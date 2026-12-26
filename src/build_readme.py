# -*- coding: utf-8 -*-
"""根据发布表重建 Markdown 中登记的表格和结论段落，同时检查标记完整性。"""
import argparse
import os
from pathlib import Path
import re
import sys
from numbers import Integral, Real

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TAB = os.path.join(ROOT, "output", "tables")
PROC = os.path.join(ROOT, "data", "processed")
README = os.path.join(ROOT, "README.md")


def _read(name):
    p = os.path.join(TAB, name)
    if not os.path.exists(p):
        raise SystemExit("缺少结果表 %s，请先运行对应分析脚本" % name)
    return pd.read_csv(p, encoding="utf-8-sig")


def md_table(df, floatfmt=2, max_rows=None):
    """把 DataFrame 转成 GitHub 风格的 Markdown 表格。"""
    d = df.copy()
    if max_rows is not None:
        d = d.head(max_rows)
    cols = list(d.columns)
    lines = ["| " + " | ".join(str(c) for c in cols) + " |",
             "| " + " | ".join("---" for _ in cols) + " |"]
    for row in d.itertuples(index=False, name=None):
        cells = []
        for v in row:
            if pd.isna(v) or (isinstance(v, str) and not v.strip()):
                s = "—"
            elif isinstance(v, bool):
                s = "是" if v else "否"
            elif isinstance(v, Integral):
                s = str(v)
            elif isinstance(v, Real):
                s = f"{v:.{floatfmt}f}"
            else:
                s = str(v)
            cells.append(s.replace("|", r"\|").replace("\n", " ").replace("\r", " "))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def block_scale():
    obs = pd.read_csv(os.path.join(PROC, "mc_obs.csv"), encoding="utf-8-sig")
    sku = pd.read_csv(os.path.join(PROC, "mc_sku.csv"), encoding="utf-8-sig")
    scope = pd.read_csv(os.path.join(PROC, "mc_inscope.csv"), encoding="utf-8-sig")
    tb = scope[scope["platform"] == "taobao"]
    jd = scope[scope["platform"] == "jd"]
    rows = [
        {"口径": "原始采集观测", "数量": len(obs),
         "说明": "登记纳入且未超过基线截止时间的行数"},
        {"口径": "去重商品数", "数量": len(sku),
         "说明": "按 (平台, 商品ID) 去重"},
        {"口径": "品类内商品数", "数量": len(scope),
         "说明": "标题含“咖啡液”，阶段二主分析口径"},
        {"口径": "品类内 · 淘宝", "数量": len(tb),
         "说明": "覆盖 %d 个搜索词" % tb["keyword"].nunique()},
        {"口径": "品类内 · 京东", "数量": len(jd),
         "说明": "仅 %d 个搜索词，结论只作线索" % jd["keyword"].nunique()},
        {"口径": "采样批次", "数量": int(obs["wave"].nunique()),
         "说明": "全部集中在 %s 至 %s" % (
             str(obs["collected_at"].min())[:16], str(obs["collected_at"].max())[:16])},
    ]
    return md_table(pd.DataFrame(rows))


def block_core():
    d = _read("mc_bootstrap_ci.csv")
    d = d.rename(columns={
        "平台": "平台", "指标": "指标", "样本量n": "样本量 n",
        "中位数": "中位数", "CI95下界": "CI95 下界", "CI95上界": "CI95 上界",
        "区间宽度": "区间宽度", "可信等级": "可信等级"})
    cols = ["平台", "指标", "样本量 n", "中位数", "CI95 下界", "CI95 上界",
            "区间宽度"]
    return md_table(d[cols])


def block_priceband():
    d = _read("mc_platform_priceband.csv").copy()
    d["占比"] = 100 * d["SKU数"] / d.groupby("平台")["SKU数"].transform("sum")
    d = d.rename(columns={"平台": "平台", "价格带": "价格带", "SKU数": "商品数",
                          "占比": "占比 %"})
    return md_table(d[["平台", "价格带", "商品数", "占比 %"]])


def block_quality():
    d = _read("mc_quality_summary.csv")
    return md_table(d)


def block_sensitivity():
    d = _read("mc_sensitivity.csv")
    return md_table(d)


def block_shop():
    d = _read("mc_official_dealer.csv")
    return md_table(d)


def block_expiry():
    d = _read("mc_expiry_promo.csv")
    return md_table(d)


def block_effect():
    d = _read("mc_effect_fair.csv")
    return md_table(d)


def block_parse():
    d = _read("parse_accuracy_report.csv")
    d = d.rename(columns={"字段": "字段", "样本量n": "样本量 n", "正确数": "正确数",
                          "准确率%": "准确率 %", "CI95下": "CI95 下界",
                          "CI95上": "CI95 上界", "区间算法": "区间算法",
                          "是否达到95%": "达到 95%",
                          "未达标时处理": "未达标时处理"})
    cols = ["字段", "样本量 n", "正确数", "准确率 %", "CI95 下界", "CI95 上界",
            "区间算法", "达到 95%", "未达标时处理"]
    return md_table(d[cols[:7]])


def block_claim():
    d = _read("mc_claim_by_platform.csv")
    d = d[d["平台"] == "taobao"].copy()
    d = d[d["商品数"] >= 10]
    d = d.rename(columns={"平台": "平台", "主张组": "主张组", "主张词": "主张词",
                          "商品数": "商品数", "覆盖率": "覆盖率",
                          "全体价格中位": "全体价格中位", "价格中位": "该主张价格中位",
                          "价差倍数": "价差倍数"})
    cols = ["主张组", "主张词", "商品数", "覆盖率", "该主张价格中位", "价差倍数"]
    return md_table(d[cols], max_rows=20)


def block_cross():
    """跨平台比较：同关键词配对 + 同关键词跨批次区间下的比值范围。"""
    m = _read("mc_matched_keyword_price.csv")
    bykw = _read("mc_effect_fair_by_keyword.csv")
    ci = _read("mc_bootstrap_ci.csv")
    jd_med = float(ci[(ci["平台"] == "jd") & (ci["指标"] == "价格中位")]["中位数"].iloc[0])
    rows = []
    for _, r in m.iterrows():
        rows.append({"口径": "同关键词配对（%s）" % r["关键词"],
                     "淘宝价格中位": r["淘宝价格中位"], "京东价格中位": r["京东价格中位"],
                     "京东/淘宝": r["京东/淘宝"], "淘宝商品数": r["淘宝SKU"],
                     "京东商品数": r["京东SKU"], "可信等级": "线索"})
    for _, r in bykw.iterrows():
        if r["搜索词"] != "咖啡液":
            continue
        rows.append({"口径": "同关键词跨批次区间（淘宝 咖啡液，%d 批）" % r["批次数"],
                     "淘宝价格中位": "%.2f ~ %.2f" % (r["最低批次中位"], r["最高批次中位"]),
                     "京东价格中位": jd_med,
                     "京东/淘宝": "%.2f ~ %.2f" % (jd_med / r["最高批次中位"],
                                                jd_med / r["最低批次中位"]),
                     "淘宝商品数": "-", "京东商品数": "-", "可信等级": "线索"})
    return md_table(pd.DataFrame(rows))


def unit_price_text(value):
    """保留中位数的半分，避免 3.295 因二进制浮点误差在不同页面舍成不同值。"""
    if pd.isna(value):
        return "—"
    text = f"{value:.3f}"
    return text[:-1] if text.endswith("0") else text


def form_unit_prices(frame):
    for column in ["每100ml中位", "每100g中位"]:
        frame[column] = frame[column].map(unit_price_text)
    return frame


def block_form():
    """单位成本按商品形态分层：即饮与浓缩小包装不能混算。"""
    d = form_unit_prices(_read("mc_unit_cost_by_form.csv"))
    return md_table(d)


def block_scope_audit():
    """品类边界审计：漏检率与多算率（含人工抽样与区间）。"""
    d = _read("scope_boundary_audit.csv")
    return md_table(d)


def block_scope_sens():
    """品类边界扩展口径的敏感性对比。"""
    d = _read("mc_scope_boundary_sensitivity.csv")
    return md_table(d)


def block_acc_cond():
    """条件准确率：只在真值有值的行上计算，剔除弃权。"""
    d = _read("parse_accuracy_conditional.csv")
    return md_table(d)


def block_acc_baseline():
    """品牌词典消融：同一批人工真值上，第一版词典 vs 当前词典。"""
    d = _read("parse_accuracy_baseline.csv")
    return md_table(d)


def block_segment_form():
    """子市场分段：按商品形态拆开的价格中枢、单位展示价与换算覆盖。"""
    d = form_unit_prices(_read("mc_segment_form.csv"))
    cols = ["商品形态", "商品数", "价格中位", "CI95下", "CI95上",
            "每100ml可算样本", "每100ml中位", "每100g可算样本", "每100g中位", "每100ml覆盖率%"]
    return md_table(d[cols])


def block_keyword_tiers():
    """关键词价格分层：哪些词带低价商品，哪些词带高价商品。"""
    d = _read("mc_segment_keyword_tiers.csv")
    cols = ["分段", "词数", "去重商品数", "段内价格中位", "CI95下", "CI95上",
            "N权重占比%", "P×N权重占比%", "词中位价最低3个", "词中位价最高3个"]
    return md_table(d[cols])


def block_demand():
    """付款文案权重和等权分布的敏感性比较。"""
    d = _read("mc_demand_weighted.csv")
    cols = ["口径", "商品数", "点估计(元)", "商品层CI95下", "商品层CI95上",
            "分层批次CI95下", "分层批次CI95上", "说明"]
    return md_table(d[cols])


def block_priceband_demand():
    """按价格带核对链接数、文案权重及价格乘积权重。"""
    d = _read("mc_priceband_supply_vs_demand.csv")
    cols = ["价格带", "商品数", "商品数占比%", "付款文案覆盖率%", "正权重链接数",
            "N权重占比%", "P×N权重占比%"]
    return md_table(d[cols])


def block_demand_head():
    """对 P×N 权重头部的敏感性。"""
    d = _read("mc_demand_head_sensitivity.csv")
    return md_table(d)


def block_segment_tests():
    """探索性比较 + BH-FDR 校正 + 效应量。"""
    d = _read("mc_segment_tests.csv")
    for col in ["p值", "FDR_q值"]:
        d[col] = d[col].map(lambda v: f"{v:.5g}" if pd.notna(v) else "—")
    cols = ["假设", "内容", "检验", "样本量", "统计量", "p值", "FDR_q值", "效应量", "判定"]
    return md_table(d[cols])


def block_brand_benchmark():
    """阶段一品牌定位表（12 个搜索词基线口径）。"""
    d = _read("brand_benchmark.csv")
    cols = ["brand", "sku", "价格中位", "价格最低", "价格最高", "主力价格带", "主力形态", "每100ml中位"]
    return md_table(d[cols], max_rows=12)


def block_spec_structure():
    """阶段一规格结构表。"""
    d = _read("spec_structure.csv")
    return md_table(d)


def block_crossday_overall():
    """跨天复检（第 1 次）：商品复现率与匹配商品价格漂移。"""
    d = _read("mc_crossday_overall.csv")
    return md_table(d)


def block_crossday_keyword():
    """跨天复检：逐词复现率与逐词价格中位对比。"""
    d = _read("mc_crossday_by_keyword.csv")
    cols = ["平台", "搜索词", "首日商品数", "次日商品数", "两日都出现",
            "复现率（首日为基数）", "复现率（次日为基数）",
            "首日价格中位", "次日价格中位", "价格中位漂移%"]
    return md_table(d[cols])


def block_crossday_spec():
    """跨天规格归一对照：有足够的标题证据时才保留规格。"""
    d = _read("mc_crossday_spec_normalized.csv")
    return md_table(d)


def block_effect_separation():
    """天效应 / 时刻效应分离对照：四组同口径数字。"""
    d = _read("mc_effect_separation.csv")
    cols = ["对比组", "天因素", "时刻因素", "可比词数",
            "逐词价格中位漂移绝对值中位%", "逐词价格中位漂移中位%",
            "逐词价格中位漂移绝对值最大%", "漂移>5%的词数",
            "复现率（前侧为基数）", "复现率（后侧为基数）", "说明"]
    return md_table(d[cols])


def block_drift_caliber():
    """同日与跨天的同口径漂移对照（统一为两点相对变化）。"""
    d = _read("mc_drift_caliber.csv")
    cols = ["口径", "天因素", "时刻差说明", "词数", "对照数", "超5%的对照数", "漂移绝对值中位%",
            "漂移中位%", "漂移绝对值最大%", "漂移>5%的词数"]
    return md_table(d[cols])


def block_classifier_audit():
    """三个分类器的人工审计：逐类精确率/召回率/F1。"""
    d = _read("classifier_audit_metrics.csv")
    cols = ["分类器", "类别", "样本数", "正确数", "精确率", "召回率", "F1"]
    return md_table(d[cols])


def block_classifier_agreement():
    """两个标注列之间的一致性与 Cohen's kappa。"""
    d = _read("classifier_audit_agreement.csv")
    cols = ["分类器", "参与条数", "两列一致条数", "一致率", "Cohen_kappa"]
    return md_table(d[cols])


def block_h7_robustness():
    """H7 留一法稳健性：逐折重算 q 值与效应量。"""
    d = _read("mc_h7_leave_one_batch_out.csv")
    for col in ["H7_p值", "H7_FDR_q值"]:
        d[col] = d[col].map(lambda v: f"{v:.5g}" if pd.notna(v) else "—")
    cols = ["折类型", "留出批次", "留出批次时间", "H7样本量",
            "低价入口词商品数", "高价带词商品数", "H7_p值", "H7_FDR_q值",
            "H7_效应量r", "H7_判定", "输入变化链接数", "是否有效折"]
    return md_table(d[cols])


def block_multiday_waves():
    """多天固定 12 词面板：各波次的行数、商品数、价格中位与广告位占比。"""
    d = _read("mc_multiday_waves.csv")
    cols = ["平台", "采样日", "标签", "首条时间", "末条时间", "观测行数", "唯一商品数",
            "品类内商品数", "价格中位", "品类内价格中位", "广告位占比%", "批次文件"]
    return md_table(d[cols])


def block_multiday_pairs():
    """多天固定 12 词面板：同平台内全部波次两两对照（淘宝 21 对 + 京东 15 对）。"""
    d = _read("mc_multiday_pairs.csv")
    cols = ["对照号", "组别", "平台", "前侧", "后侧", "相隔小时", "时刻差小时", "同天", "词数",
            "逐词价格中位漂移绝对值中位%", "逐词价格中位漂移中位%",
            "逐词价格中位漂移绝对值最大%", "漂移>5%的词数",
            "前侧唯一商品数", "后侧唯一商品数", "两批都出现的商品数",
            "复现率（前侧为基数）", "复现率（后侧为基数）",
            "匹配商品价格变过占比%", "匹配商品相对变化绝对值中位%",
            "匹配商品变化>30%的数量"]
    return md_table(d[cols])


def block_multiday_shift_support():
    """构成对照（F / N / J / T / K 五块）：匹配 / 新换入商品价格中位、广告位口径与重加权结果。"""
    d = _read("mc_multiday_shift_support.csv")
    return md_table(d[["对照号", "对照", "指标", "数值", "单位", "口径"]])


BLOCKS = {
    "multiday_waves": block_multiday_waves,
    "multiday_pairs": block_multiday_pairs,
    "multiday_shift_support": block_multiday_shift_support,
    "scale": block_scale,
    "core": block_core,
    "priceband": block_priceband,
    "quality": block_quality,
    "sensitivity": block_sensitivity,
    "shop": block_shop,
    "expiry": block_expiry,
    "effect": block_effect,
    "parse": block_parse,
    "claim": block_claim,
    "cross": block_cross,
    "form": block_form,
    "scope_audit": block_scope_audit,
    "scope_sens": block_scope_sens,
    "acc_cond": block_acc_cond,
    "acc_baseline": block_acc_baseline,
    "segment_form": block_segment_form,
    "keyword_tiers": block_keyword_tiers,
    "demand": block_demand,
    "priceband_demand": block_priceband_demand,
    "demand_head": block_demand_head,
    "segment_tests": block_segment_tests,
    "brand_benchmark": block_brand_benchmark,
    "spec_structure": block_spec_structure,
    "crossday_overall": block_crossday_overall,
    "crossday_keyword": block_crossday_keyword,
    "crossday_spec": block_crossday_spec,
    "effect_separation": block_effect_separation,
    "drift_caliber": block_drift_caliber,
    "h7_robustness": block_h7_robustness,
    "classifier_audit": block_classifier_audit,
    "classifier_agreement": block_classifier_agreement,
}




def case_lines():
    q = _read("mc_price_review.csv")
    example = q[q.brand.eq("瑞幸") & q.unit_count.eq(32) & q.spec_value.eq(18) & q.spec_unit.eq("ml")]
    prices = "、".join(f"{p:.2f}" for p in sorted(example.price))
    n_groups = q.groupby(["brand", "spec_value", "spec_unit", "unit_count", "boxes"]).ngroups
    return (f"淘宝搜索页上，{len(example)} 个链接的标题都能解析出“瑞幸 · 18 ml × 32”，"
            f"展示价分别为 **{prices} 元**。"
            f"两条最低价记录的店铺名和标题相同，商品 ID 不同。"
            f"把它们当作两家独立竞品，会高估低价供给。\n\n"
            f"我把相同品牌、单件容量和件数的多件装整理成 **{n_groups} 组、{len(q)} 个待核价链接**。"
            "先核对默认规格和优惠门槛，再决定哪些链接可以放进同一张比价表。")


def followup_lines():
    review = _read("mc_review_followup.csv")
    plans = _read("mc_review_query_plan.csv")
    two = plans[plans["可增补词数"].eq(2)].set_index("计数口径")
    if not two.index.is_unique:
        raise ValueError("两个词的最优组合已不唯一，需复核首页")
    best, merged = two.loc["商品ID"], two.loc["同店同标题合并"]
    if best["词组"] != merged["词组"]:
        raise ValueError("合并疑似重复后选词发生变化，需复核首页")
    words = "」和「".join(best["词组"].split("、"))
    count = review["观察状态"].value_counts()
    return (
        f"先试 **「{words}」**。后续 {review['后续完整波次'].min()} 次淘宝复检中，"
        f"{len(review)} 个候选里有 {count['原词未复采']} 个的原搜索词一次都没复采，"
        f"包括两条 7.48 元链接。其余 {review['复采原词数'].gt(0).sum()} 个中，"
        f"{count['原词再次命中']} 个在原词下再次出现，{count['仅其他词命中']} 个只在其他词下出现，"
        f"{count['原词复采未命中']} 个没再见到。\n\n"
        f"只看这 {best['目标数']} 个缺少原词复采的候选，我回查基线第一页，比较了 "
        f"{best['备选词数']} 个词的 {best['遍历组合数']} 种两词组合。两词合计命中过 "
        f"**{best['基线覆盖']}/{best['目标数']}** 个不同 ID，合并同店同标题后为 "
        f"**{merged['基线覆盖']}/{merged['目标数']}**，仍排第一。"
        f"两词的记录来自同一批次，只能据此安排下次搜索顺序，无法预测下次能找到多少。"
    )


def replay_table():
    frame = _read("mc_review_replay.csv")
    chosen = frame[frame["基线并列最优"] == "是"]
    out = chosen[["波次开始", "全部词命中", "当次两词上限"]].drop_duplicates().set_index("波次开始")
    for pair, g in chosen.groupby(["搜索词甲", "搜索词乙"], sort=True):
        grouped = g.set_index("波次开始")
        out[" ＋ ".join(pair)] = (grouped["两词命中"].astype(str) + "（" +
                                 grouped["其中基线两词也命中"].astype(str) + "）")
        out.loc[grouped["阶段"].eq("选词"), " ＋ ".join(pair)] = str(int(g["基线两词命中"].iloc[0])) + "（—）"
    out.index = out.index.str[5:16]
    return md_table(out.reset_index())


def quote_lines():
    trace = _read("mc_review_trace.csv")
    example = trace[(trace["item_id"].astype(str) == "983368036129") &
                    trace["source_file"].eq("mc_taobao_20261218_cron01.csv")].sort_values("collected_at")
    if len(example) != 2 or len(example[["title", "is_ad"]].drop_duplicates()) != 1:
        raise ValueError("同一链接多价案例发生变化，需重新选取")
    a, b = example.to_dict("records")
    elapsed = int(pd.to_datetime(example.collected_at).diff().iloc[1].total_seconds())
    return (
        f"另一条标称 18 ml × 4 的瑞幸链接（ID {a['item_id']}）在 "
        f"{a['collected_at'][5:10]} 的两次展示只隔 **{elapsed} 秒**，标题和广告标记相同。\n\n"
        "| 搜索词 | 采集时间 | 展示价 | CSV 记录号 |\n|---|---|---:|---:|\n" +
        "\n".join(f"| {r['keyword']} | {r['collected_at'][11:]} | {r['price']:.2f} 元 | "
                  f"{r['csv_record']} |" for r in (a, b)) +
        f"\n\n两次展示的中位数为 **{example.price.median():.2f} 元**，两次都没显示过这个价。"
        "它可以用于描述分布，不能填进到手价栏。搜索词也变了，无法据此认定店铺改了价。"
        f"[回查原始批次](data/raw_mc/{a['source_file']})（表头计第 1 条）"
    )


def threshold_table():
    d = _read("mc_price_threshold.csv")
    d["低于 20 元"] = d["低于20元"].astype(str) + " / " + d["链接数"].astype(str)
    d["占比"] = d["低于20元占比%"].map(lambda v: f"{v:.2f}%")
    d["中位价"] = d["中位价"].map(lambda v: f"{v:.2f} 元")
    return md_table(d[["口径", "低于 20 元", "占比", "中位价"]])


def form_table():
    d = _read("mc_form_sensitivity.csv")
    n = d.pivot(index="淘宝形态", columns="情景", values="有效链接数")
    x = d[d["情景"].eq("整件量可算")].set_index("淘宝形态").copy()
    x["可换算 / 该组"] = x["有效链接数"].astype(str) + " / " + x["形态总链接数"].astype(str)
    x["件数明确"] = n["仅件数明确"]
    x["推定单件"] = n["仅推定单件"]
    x = x.loc[["浓缩小包装", "即饮瓶罐装", "商用大包装", "未判定"]].reset_index()
    x["每 100 ml 中位价"] = x["每100ml中位"].map(lambda v: unit_price_text(v) + " 元")
    return md_table(x[["淘宝形态", "可换算 / 该组", "件数明确", "推定单件", "每 100 ml 中位价"]])


def movement_lines():
    d = _read("mc_multiday_composition.csv")
    sample = d[d["对照号"].eq("TB-08")].set_index("范围")
    r, s = sample.loc["完整结果页"], sample.loc["标题含咖啡液"]
    return (
        f"淘宝 **{r['前侧']} → {r['后侧']}**，完整结果页按链接去重后，"
        f"中位展示价从 **{r['全前中位']:.2f} 元升至 {r['全后中位']:.2f} 元**。"
        f"只看两次都出现的 {r['共同ID数']} 个链接，中位价却从 "
        f"{r['共同前中位']:.2f} 元降至 {r['共同后中位']:.2f} 元。\n\n"
        f"- 前一次独有 {r['仅前侧ID数']} 个，后一次独有 {r['仅后侧ID数']} 个。"
        f"后一次独有链接的中位价为 {r['仅后侧中位']:.2f} 元。\n"
        f"- 共同链接中有 {r['展示价变动ID数']} 个展示价变化，"
        f"{r['展示价上升ID数']} 个上升、{r['展示价下降ID数']} 个下降。"
        f"逐链接差额的中位数为 {r['共同ID逐项差中位']:.0f} 元。\n"
        f"- 收窄到标题含“咖啡液”，共同链接还有 {s['共同ID数']} 个，"
        f"其中 {s['展示价变动ID数']} 个展示价变化。"
    )


def scope_sentence():
    d = _read("mc_scope_boundary_sensitivity.csv").set_index("口径")
    a, b = d.loc["主口径：标题含咖啡液"], d.loc["并入全部漏检候选"]
    return (f"如果把淘宝的 {int(b['淘宝品类内商品数'] - a['淘宝品类内商品数'])} 个候选全部纳入，"
            f"价格中枢从 {a['价格中位']:.2f} 变到 {b['价格中位']:.2f}，每 100ml 中位从 "
            f"{a['每100ml中位']:.2f} 变到 {b['每100ml中位']:.2f}。这只是一次边界敏感性检查。")


def summary_rows():
    base = _read("mc_price_threshold.csv").set_index("口径")
    scope = _read("mc_segment_form.csv").set_index("商品形态")
    case = _read("mc_multiday_composition.csv")
    case = case[(case["对照号"] == "TB-08") & (case["范围"] == "完整结果页")].iloc[0]
    a, b = base.loc["链接中位价"], base.loc["剔除任一质量标记"]
    item = scope.loc["浓缩小包装"]
    return (
        "| 运营问题 | 样本证据 | 下一步 |\n|---|---|---|\n"
        f"| 20 元以下值得单独做活动吗？ | 全部链接 {int(a['低于20元'])}/{int(a['链接数'])} 低于 20 元"
        f"（{a['低于20元占比%']:.2f}%），剔除质量标记后为 {int(b['低于20元'])}/{int(b['链接数'])}"
        f"（{b['低于20元占比%']:.2f}%）。 | 20 元上下都保留候选，核对活动毛利和可售库存。 |\n"
        f"| 能按每 100 ml 横比吗？ | 浓缩小包装 {int(item['商品数'])} 个链接，仅 "
        f"{int(item['每100ml可算样本'])} 个可换算，中位 {unit_price_text(item['每100ml中位'])} 元。"
        " | 先分形态、核包规，注明哪些数据来自标题推算。 |\n"
        f"| 搜索页变贵了，竞品都涨价了吗？ | TB-08 的整体中位价上升 {case['总中位差']:.2f} 元，"
        f"共同链接中位价下降 {abs(case['共同前到共同后']):.2f} 元。"
        " | 保留固定链接清单，分别跟踪新出现的链接和原链接的展示价。 |"
    )


def page_table():
    d = _read("mc_page_overlap.csv")
    return md_table(d.groupby("批次文件", as_index=False).agg(
        搜索词数=("关键词", "size"), 第二页行数=("第二页ID数", "sum"),
        同词重复=("两页重复ID数", "sum"), 同词新增=("第二页新增ID数", "sum")))


def drift_table():
    d = _read("mc_multiday_sensitivity.csv")
    return md_table(d.loc[d["平台"].eq("京东"), ["对照号", "前侧", "后侧", "逐词绝对漂移中位%",
                    "词内ID去重后绝对漂移中位%", "仅第一页绝对漂移中位%"]])


def pair_table():
    d = _read("mc_multiday_composition.csv")
    return md_table(d.loc[d["范围"].eq("完整结果页"), ["对照号", "共同ID数", "仅前侧ID数", "仅后侧ID数",
                    "全前中位", "共同前中位", "共同后中位", "全后中位", "展示价变动ID数"]], floatfmt=3)


BLOCKS.update({
    "fixed_replay": replay_table,
    "coverage": lambda: md_table(_read("mc_sales_coverage.csv")),
    "form_sensitivity": lambda: md_table(_read("mc_form_sensitivity.csv"), floatfmt=3),
    "eligibility": lambda: md_table(_read("mc_multiday_eligibility.csv")[[
        "批次文件", "首条时间", "观测行数", "词数", "词页数", "进入面板", "判定依据"]]),
    "page_overlap": page_table, "page_sensitivity": drift_table, "composition": pair_table,
    "transitions": lambda: md_table(_read("mc_priceband_reconciliation.csv")[[
        "item_id", "first_price", "price", "first_band", "price_band", "observations", "cross_20"]], 3),
})
METHOD_BLOCKS = tuple(BLOCKS)
HOME = {"case": case_lines, "followup": followup_lines, "quote": quote_lines,
        "threshold": threshold_table, "unit_coverage": form_table,
        "bridge": movement_lines, "scope_sentence": scope_sentence}
BLOCKS.update(HOME)
BLOCKS["summary_rows"] = summary_rows
LAYOUT = {"README.md": tuple(HOME), "SUMMARY.md": ("summary_rows",), "docs/METHODS.md": METHOD_BLOCKS}
MARKER = re.compile(r"^<!-- (END )?AUTO:([a-z0-9_]+) -->$", re.MULTILINE)


def render(text, required=None):
    """每个标记对只能出现一次。任何缺失、未知、错序或嵌套都中止生成。"""
    expected = set(LAYOUT["README.md"] if required is None else required)
    seen, previous, offset, output = set(), None, 0, []
    for marker in MARKER.finditer(text):
        close, name = marker.groups()
        if name not in expected or name not in BLOCKS:
            raise ValueError(f"未登记的 AUTO 块 {name}")
        if not close:
            if previous or name in seen:
                raise ValueError(f"重复或嵌套的 AUTO 块 {name}")
            previous = name
            output.append(text[offset:marker.end()])
        else:
            if name != previous:
                raise ValueError(f"AUTO 结束标记不匹配 {name}")
            output.append("\n" + BLOCKS[name]().rstrip() + "\n" + marker.group())
            offset = marker.end()
            seen.add(name)
            previous = None
    if previous or seen != expected or text.count("AUTO:") != len(expected) * 2:
        raise ValueError(f"AUTO 标记缺失或格式错误 {sorted(expected - seen)}")
    output.append(text[offset:])
    return "".join(output)


def generated_documents():
    for filename, required in LAYOUT.items():
        path = Path(ROOT) / filename
        old = path.read_text(encoding="utf-8")
        yield path, old, render(old, required)


def check_documents():
    return {str(p.relative_to(ROOT)): original == rendered for p, original, rendered in generated_documents()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    # 先全部验证，再写文件，避免标记错误导致部分文档已更新。
    docs = list(generated_documents())
    stale = []
    for p, old, new in docs:
        if old != new:
            stale.append(str(p.relative_to(ROOT)))
            if not args.check:
                p.write_text(new, encoding="utf-8", newline="\n")
    if stale:
        print(("待同步 " if args.check else "已同步 ") + "、".join(stale))
    else:
        print("文档与结果表一致")
    return int(args.check and bool(stale))


if __name__ == "__main__":
    sys.exit(main())
