# -*- coding: utf-8 -*-
"""生成 README.md 里的数据表格。

README 里的数字表格不手写：全部由本脚本从 output/tables/*.csv 与
data/processed/*.csv 生成，写回 README.md 中

    <!-- AUTO:表名 -->
    ...内容...
    <!-- END AUTO:表名 -->

之间的部分。数据或代码变了，重跑本脚本即可，README 不需要手工同步。

用法：
    python src/build_readme.py          # 生成并写回 README.md
    python src/build_readme.py --check  # 只校验 README 是否与当前数据一致（CI 用，有差异退出码 1）
"""
import io
import os
import sys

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
    for _, row in d.iterrows():
        cells = []
        for c in cols:
            v = row[c]
            if isinstance(v, float):
                if pd.isna(v):
                    cells.append("-")
                else:
                    cells.append(("%%.%df" % floatfmt) % v)
            elif v is None or (isinstance(v, str) and v.strip() == ""):
                cells.append("-")
            elif isinstance(v, (bool,)):
                cells.append("是" if v else "否")
            else:
                s = str(v)
                if s.endswith(".0"):
                    s = s[:-2]
                cells.append(s)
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
         "说明": "data/raw_mc/ 全部批次文件的行数"},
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
            "区间宽度", "可信等级"]
    return md_table(d[cols])


def block_priceband():
    d = _read("mc_platform_priceband.csv").copy()
    d["占比"] = d["占比"] * 100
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
    return md_table(d[cols])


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


def block_form():
    """单位成本按商品形态分层：即饮与浓缩小包装不能混算。"""
    d = _read("mc_unit_cost_by_form.csv")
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
    """子市场分段：按商品形态拆开的价格中枢、单位成本与需求权重。"""
    d = _read("mc_segment_form.csv")
    cols = ["商品形态", "商品数", "价格中位", "CI95下", "CI95上",
            "每100ml中位", "每100g中位", "付款件数下界占比%", "金额下界占比%", "可信等级"]
    return md_table(d[cols])


def block_keyword_tiers():
    """关键词价格分层：哪些词带低价商品，哪些词带高价商品。"""
    d = _read("mc_segment_keyword_tiers.csv")
    cols = ["分段", "词数", "去重商品数", "段内价格中位", "CI95下", "CI95上",
            "付款件数下界占比%", "金额下界占比%", "词中位价最低3个", "词中位价最高3个"]
    return md_table(d[cols])


def block_demand():
    """供给侧 vs 需求侧：三个口径的中位与区间。"""
    d = _read("mc_demand_weighted.csv")
    cols = ["口径", "商品数", "点估计(元)", "商品层CI95下", "商品层CI95上",
            "分层批次CI95下", "分层批次CI95上", "说明"]
    return md_table(d[cols])


def block_priceband_demand():
    """价格带 × 三套口径：铺了多少货 / 卖了多少件 / 钱花在哪里。"""
    d = _read("mc_priceband_supply_vs_demand.csv")
    cols = ["价格带", "商品数", "商品数占比%", "付款文案覆盖率%", "付款件数下界",
            "件数占比%", "金额下界(元)", "金额占比%"]
    return md_table(d[cols])


def block_demand_head():
    """头部集中度：需求侧中枢对少数爆款的敏感性。"""
    d = _read("mc_demand_head_sensitivity.csv")
    return md_table(d)


def block_segment_tests():
    """事先写在脚本里的假设族 + BH-FDR 校正 + 效应量。"""
    d = _read("mc_segment_tests.csv")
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
    """跨天规格归一对照：标题与规格都没变，真正的机制是多规格链接标价跳变。"""
    d = _read("mc_crossday_spec_normalized.csv")
    return md_table(d)


def block_effect_separation():
    """天效应 / 时刻效应分离对照：四组同口径数字。"""
    d = _read("mc_effect_separation.csv")
    cols = ["对比组", "天因素", "时刻因素", "可比词数",
            "逐词价格中位漂移绝对值中位%", "逐词价格中位漂移中位%",
            "逐词价格中位漂移绝对值最大%", "漂移>5%的词数",
            "复现率（前侧为基数）", "复现率（后侧为基数）", "说明"]
    cols = [c for c in cols if c in d.columns]
    return md_table(d[cols])


def block_drift_caliber():
    """同日与跨天的同口径漂移对照（统一为两点相对变化）。"""
    d = _read("mc_drift_caliber.csv")
    cols = ["口径", "天因素", "时刻差说明", "词数", "漂移绝对值中位%",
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
    cols = ["折类型", "留出批次", "留出批次时间", "H7样本量",
            "低价入口词商品数", "高价带词商品数", "H7_p值", "H7_FDR_q值",
            "H7_效应量r", "H7_判定", "是否有效折"]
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
    return md_table(d[["对照", "指标", "数值", "单位", "口径"]])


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


def render(readme_text):
    """把 README 里所有 AUTO 块替换成当前数据生成的表格，返回新文本。"""
    out = readme_text
    for name, fn in BLOCKS.items():
        begin = "<!-- AUTO:%s -->" % name
        end = "<!-- END AUTO:%s -->" % name
        i = out.find(begin)
        j = out.find(end)
        if i < 0 or j < 0:
            raise SystemExit("README 缺少标记块：%s" % name)
        body = fn().strip()
        out = out[:i + len(begin)] + "\n" + body + "\n" + out[j:]
    return out


def main():
    check = "--check" in sys.argv
    if not os.path.exists(README):
        raise SystemExit("找不到 README.md")
    old = io.open(README, encoding="utf-8").read()
    new = render(old)
    if check:
        if old != new:
            print("README 中的自动表格与当前数据不一致，请运行 python src/build_readme.py")
            return 1
        print("README 自动表格与当前数据一致。")
        return 0
    io.open(README, "w", encoding="utf-8", newline="\n").write(new)
    print("README 自动表格已更新：%s" % ", ".join(sorted(BLOCKS)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
