# -*- coding: utf-8 -*-
"""校验 README 与 SUMMARY 里的关键数字是否与仓库内数据一致。

为什么需要这个脚本：文档里写满了具体数字（样本量、价格中位、占比、单位成本……）。
人肉核对会漂移，一旦数据或代码改了而文档没改，结论就自相矛盾。
本脚本从 data/raw、data/raw_mc、data/processed 重新算一遍关键指标，
与 README / SUMMARY 里的数字逐条比对，任何一条对不上就以退出码 1 报错。
CI 每次提交都跑它。

用法：
    python src/verify_readme.py
退出码 0 表示全部一致，1 表示存在不一致（并打印差异明细）。
"""
import glob
import os
import re
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import analyze_quality as aq  # noqa: E402  复用 bootstrap 实现，避免两套算法
import build_readme  # noqa: E402  复用自动表格渲染，检查 README 是否最新
import config  # noqa: E402  数据截止时间的唯一事实来源

TOL = 0.05          # 百分比 / 倍数类断言容差
PRICE_TOL = 0.02    # 价格类断言容差（元）

# 文档声明的数据截止时间：只从 config 取，不得在本文件再硬编码第二个时间戳。
MC_CUTOFF = config.DATA_CUTOFF

CHECKS = []


def chk(section, name, got, want, tol=TOL):
    try:
        ok = abs(float(got) - float(want)) <= tol
    except (TypeError, ValueError):
        ok = str(got) == str(want)
    CHECKS.append((section, name, got, want, ok))


def read(path):
    return pd.read_csv(path, encoding="utf-8-sig")


def main():
    proc = os.path.join(ROOT, "data", "processed")
    obs = read(os.path.join(proc, "mc_obs.csv"))
    sku = read(os.path.join(proc, "mc_sku.csv"))
    scope = read(os.path.join(proc, "mc_inscope.csv"))
    obs = obs[obs["collected_at"] <= MC_CUTOFF].copy()

    tb = scope[scope["platform"] == "taobao"]
    jd = scope[scope["platform"] == "jd"]

    # ---------------- 规模 ----------------
    chk("规模", "观测数", len(obs), 4367)
    chk("规模", "商品数", len(sku), 1340)
    chk("规模", "品类内商品数", len(scope), 914)
    chk("规模", "淘宝品类内", len(tb), 893)
    chk("规模", "京东品类内", len(jd), 21)
    chk("规模", "淘宝搜索词数", int(tb["keyword"].nunique()), 48)
    chk("规模", "京东搜索词数", int(jd["keyword"].nunique()), 1)
    chk("规模", "采样批次数", int(obs["wave"].nunique()), 15)
    chk("规模", "采样时段数", int(obs["slot_id"].nunique()), 2)
    chk("规模", "首批采集时间", str(obs["collected_at"].min())[:16], "2026-12-14 15:31")
    chk("规模", "末批采集时间", str(obs["collected_at"].max())[:16], "2026-12-14 16:35")

    # ---------------- 阶段二核心指标（bootstrap 重算） ----------------
    def boot(sub, col):
        med, lo, hi, n = aq.bootstrap_median_ci(sub[col].dropna())
        return med, lo, hi, n

    med, lo, hi, n = boot(tb, "price")
    chk("核心指标", "淘宝价格中位", round(med, 2), 19.98, PRICE_TOL)
    chk("核心指标", "淘宝价格CI下", round(lo, 2), 19.7, PRICE_TOL)
    chk("核心指标", "淘宝价格CI上", round(hi, 2), 21.97, PRICE_TOL)
    chk("核心指标", "淘宝价格样本量", n, 893)

    med, lo, hi, n = boot(tb, "price_per_100ml")
    chk("核心指标", "淘宝每100ml中位", round(med, 2), 4.5, PRICE_TOL)
    chk("核心指标", "淘宝每100mlCI下", round(lo, 2), 3.6, PRICE_TOL)
    chk("核心指标", "淘宝每100mlCI上", round(hi, 2), 6.4, PRICE_TOL)
    chk("核心指标", "淘宝每100ml样本量", n, 209)

    med, lo, hi, n = boot(tb, "price_per_100g")
    chk("核心指标", "淘宝每100g中位", round(med, 2), 8.84, PRICE_TOL)
    chk("核心指标", "淘宝每100gCI下", round(lo, 2), 6.42, PRICE_TOL)
    chk("核心指标", "淘宝每100gCI上", round(hi, 2), 9.96, PRICE_TOL)
    chk("核心指标", "淘宝每100g样本量", n, 54)

    med, lo, hi, n = boot(jd, "price")
    chk("核心指标", "京东价格中位", round(med, 2), 35.9, PRICE_TOL)
    chk("核心指标", "京东价格样本量", n, 21)

    # ---------------- 价格带 ----------------
    band = tb["price_band"].value_counts()
    for b, v in [("0-10元", 196), ("10-20元", 247), ("20-30元", 169),
                 ("30-50元", 164), ("50-100元", 70), ("100元以上", 47)]:
        chk("价格带", "淘宝 %s 商品数" % b, int(band.get(b, 0)), v)
    chk("价格带", "淘宝 10-20元占比%", round(band.get("10-20元", 0) / len(tb) * 100, 1), 27.66)
    chk("价格带", "淘宝 100元以上占比%", round(band.get("100元以上", 0) / len(tb) * 100, 1), 5.26)

    # ---------------- 质量标记 ----------------
    chk("质量标记", "观测级可疑数", int(obs["suspect_any"].sum()), 836)
    chk("质量标记", "观测级可疑占比%", round(obs["suspect_any"].sum() / len(obs) * 100, 2), 19.14)
    chk("质量标记", "观测级临期数", int(obs["is_expiry"].sum()), 103)
    # 商品级：同一商品只要有一条观测可疑就算可疑（与 src/quality.py 的口径一致）
    sku_any = obs.groupby(["platform", "item_id"])["suspect_any"].max()
    chk("质量标记", "商品级可疑数", int(sku_any.sum()), 97)
    chk("质量标记", "商品级可疑占比%", round(sku_any.sum() / len(sku) * 100, 2), 7.24)

    # ---------------- 敏感性三档 ----------------
    sens = read(os.path.join(ROOT, "output", "tables", "mc_sensitivity.csv"))
    s_tb = sens[sens["平台"] == "taobao"].set_index("口径")
    chk("敏感性", "全量 每100ml中位", float(s_tb.loc["全量", "每100ml中位"]), 4.5, PRICE_TOL)
    chk("敏感性", "剔除可疑 每100ml中位", float(s_tb.loc["剔除可疑", "每100ml中位"]), 4.5, PRICE_TOL)
    chk("敏感性", "保守口径 每100ml中位", float(s_tb.loc["保守口径", "每100ml中位"]), 3.76, PRICE_TOL)
    chk("敏感性", "保守口径 每100ml样本量", int(s_tb.loc["保守口径", "每100ml可算样本"]), 138)
    chk("敏感性", "全量 价格中位", float(s_tb.loc["全量", "价格中位"]), 19.98, PRICE_TOL)
    chk("敏感性", "全量 品类内商品数", int(s_tb.loc["全量", "品类内商品数"]), 893)
    chk("敏感性", "剔除可疑 价格中位", float(s_tb.loc["剔除可疑", "价格中位"]), 21.0, PRICE_TOL)
    chk("敏感性", "保守口径 价格中位", float(s_tb.loc["保守口径", "价格中位"]), 20.1, PRICE_TOL)

    # ---------------- 店铺类型 / 临期促销 ----------------
    shop = read(os.path.join(ROOT, "output", "tables", "mc_official_dealer.csv"))
    sh = shop[shop["平台"] == "taobao"].set_index("店铺类型")
    chk("店铺类型", "淘宝官方商品数", int(sh.loc["官方", "品类内商品数"]), 42)
    chk("店铺类型", "淘宝经销商商品数", int(sh.loc["经销商", "品类内商品数"]), 567)
    chk("店铺类型", "淘宝未判定商品数", int(sh.loc["未判定", "品类内商品数"]), 284)

    ep = read(os.path.join(ROOT, "output", "tables", "mc_expiry_promo.csv"))
    ep_all = ep[ep["分组"] == "全部"].set_index("促销状态")
    chk("临期促销", "促销位商品数", int(ep_all.loc["是", "品类内商品数"]), 19)
    chk("临期促销", "促销位价格中位", float(ep_all.loc["是", "价格中位"]), 11.92, PRICE_TOL)
    chk("临期促销", "非促销位商品数", int(ep_all.loc["否", "品类内商品数"]), 666)
    chk("临期促销", "非促销位价格中位", float(ep_all.loc["否", "价格中位"]), 20.36, PRICE_TOL)

    # ---------------- 同口径效应 ----------------
    eff = read(os.path.join(ROOT, "output", "tables", "mc_effect_fair.csv"))
    e = eff.set_index("效应")
    chk("效应对比", "采样时间效应", float(e.loc["采样时间效应", "离散度中位"]), 0.1197)
    chk("效应对比", "关键词选择效应", float(e.loc["关键词选择效应", "离散度中位"]), 1.0085)
    chk("效应对比", "采样时间效应样本量", int(e.loc["采样时间效应", "样本量n"]), 12)
    chk("效应对比", "关键词选择效应样本量", int(e.loc["关键词选择效应", "样本量n"]), 8)

    # ---------------- 跨平台（线索） ----------------
    cross = read(os.path.join(ROOT, "output", "tables", "mc_matched_keyword_price.csv"))
    chk("跨平台", "同关键词配对比值", float(cross["京东/淘宝"].iloc[0]), 2.626, 0.01)
    bykw = read(os.path.join(ROOT, "output", "tables", "mc_effect_fair_by_keyword.csv"))
    row = bykw[bykw["搜索词"] == "咖啡液"].iloc[0]
    jd_med = float(aq.bootstrap_median_ci(jd["price"].dropna())[0])
    chk("跨平台", "比值区间下界", round(jd_med / row["最高批次中位"], 2), 2.38, 0.01)
    chk("跨平台", "比值区间上界", round(jd_med / row["最低批次中位"], 2), 3.16, 0.01)

    # ---------------- 解析准确率（用人工真值重算） ----------------
    ev = read(os.path.join(proc, "parse_accuracy_eval.csv"))
    chk("解析准确率", "样本量", len(ev), 128)
    for name, col in [("品牌", "brand_ok"), ("规格", "spec_ok"), ("件数", "count_ok")]:
        chk("解析准确率", "%s 准确率%%" % name,
            round(float(ev[col].mean()) * 100, 2), {"品牌": 100.0, "规格": 100.0, "件数": 99.22}[name])

    # ---------------- 阶段一（淘宝基线） ----------------
    raw_rows = 0
    for p in glob.glob(os.path.join(ROOT, "data", "raw", "*.csv")):
        raw_rows += len(pd.read_csv(p, dtype=str))
    ins1 = read(os.path.join(proc, "coffee_inscope.csv"))
    for c in ["price", "price_per_100ml", "price_per_100g"]:
        ins1[c] = pd.to_numeric(ins1[c], errors="coerce")
    brands1 = ins1[ins1["brand_tier"] == "品牌"]
    bc1 = brands1["brand"].value_counts()
    share1 = bc1 / len(brands1)
    ml1 = ins1[ins1["price_per_100ml"].notna()]
    gk1 = ins1[ins1["price_per_100g"].notna()]
    chk("阶段一", "原始行数", raw_rows, 870)
    chk("阶段一", "品类内商品数", len(ins1), 229)
    chk("阶段一", "价格中位", ins1["price"].median(), 21.8, PRICE_TOL)
    chk("阶段一", "品牌层商品数", len(brands1), 171)
    chk("阶段一", "瑞幸商品数", int(bc1.get("瑞幸", 0)), 64)
    chk("阶段一", "瑞幸占品牌层%", round(bc1.iloc[0] / len(brands1) * 100, 1), 37.4)
    chk("阶段一", "CR3", round(share1.head(3).sum(), 3), 0.526)
    chk("阶段一", "HHI", int((share1 ** 2).sum() * 10000), 1642)
    chk("阶段一", "每100ml可算样本", len(ml1), 45)
    chk("阶段一", "每100ml中位", round(ml1["price_per_100ml"].median(), 2), 4.47, PRICE_TOL)
    chk("阶段一", "每100g可算样本", len(gk1), 18)
    chk("阶段一", "每100g中位", round(gk1["price_per_100g"].median(), 2), 8.5, PRICE_TOL)

    # ---------------- 阶段一复检的评级分布（防止概述数字与表漂移） ----------------
    rc = read(os.path.join(ROOT, "output", "tables", "mc_phase1_recheck.csv"))
    concl = rc[rc["指标类型"] == "结论类"]
    grades = concl["总变化评级"].value_counts().to_dict()
    chk("复检评级", "结论类指标数", len(concl), 18)
    chk("复检评级", "基本一致", int(grades.get("基本一致", 0)), 4)
    chk("复检评级", "小幅变化", int(grades.get("小幅变化", 0)), 5)
    chk("复检评级", "中等变化", int(grades.get("中等变化", 0)), 5)
    chk("复检评级", "明显变化", int(grades.get("明显变化", 0)), 4)

    # ---------------- 单位成本按商品形态分层 ----------------
    form = read(os.path.join(ROOT, "output", "tables", "mc_unit_cost_by_form.csv"))
    fm = form.set_index("商品形态")
    chk("形态分层", "浓缩小包装商品数", int(fm.loc["浓缩小包装", "品类内商品数"]), 294)
    chk("形态分层", "浓缩小包装每100ml中位", float(fm.loc["浓缩小包装", "每100ml中位"]), 10.84, PRICE_TOL)
    chk("形态分层", "浓缩小包装每100ml样本量", int(fm.loc["浓缩小包装", "每100ml可算样本"]), 108)
    chk("形态分层", "即饮瓶罐装商品数", int(fm.loc["即饮瓶罐装", "品类内商品数"]), 142)
    chk("形态分层", "即饮瓶罐装每100ml中位", float(fm.loc["即饮瓶罐装", "每100ml中位"]), 1.88, PRICE_TOL)
    chk("形态分层", "即饮瓶罐装每100ml样本量", int(fm.loc["即饮瓶罐装", "每100ml可算样本"]), 57)
    chk("形态分层", "商用大包装每100ml中位", float(fm.loc["商用大包装", "每100ml中位"]), 3.29, PRICE_TOL)

    # ---------------- 品类边界审计 ----------------
    aud = read(os.path.join(ROOT, "output", "tables", "scope_boundary_audit.csv"))
    a_miss = aud[aud["方向"] == "漏检"].iloc[0]
    a_fp = aud[aud["口径"] == "品类内随机抽样"].iloc[0]
    chk("品类边界", "漏检候选抽样量", int(a_miss["抽样量"]), 40)
    chk("品类边界", "漏检率宽松%", float(a_miss["误差率_宽松%"]), 65.0)
    chk("品类边界", "漏检率严格%", float(a_miss["误差率_严格%"]), 75.0)
    chk("品类边界", "多算随机抽样量", int(a_fp["抽样量"]), 30)
    chk("品类边界", "多算率宽松%", float(a_fp["误差率_宽松%"]), 6.7)
    chk("品类边界", "多算率严格%", float(a_fp["误差率_严格%"]), 13.3)
    cand = read(os.path.join(ROOT, "output", "tables", "scope_boundary_candidates.csv"))
    chk("品类边界", "漏检候选总数", len(cand), 128)

    # ---------------- 品类边界扩展口径敏感性 ----------------
    ss = read(os.path.join(ROOT, "output", "tables", "mc_scope_boundary_sensitivity.csv"))
    ss = ss.set_index("口径")
    chk("边界敏感性", "主口径商品数", int(ss.loc["主口径：标题含咖啡液", "淘宝品类内商品数"]), 893)
    chk("边界敏感性", "主口径价格中位", float(ss.loc["主口径：标题含咖啡液", "价格中位"]), 19.98, PRICE_TOL)
    chk("边界敏感性", "扩展上限商品数", int(ss.loc["扩展上限：并入全部漏检候选", "淘宝品类内商品数"]), 1019)
    chk("边界敏感性", "扩展上限价格中位", float(ss.loc["扩展上限：并入全部漏检候选", "价格中位"]), 20.1, PRICE_TOL)
    chk("边界敏感性", "扩展下限商品数", int(ss.loc["扩展下限：并入抽样确认属品类的漏检", "淘宝品类内商品数"]), 917)

    # ---------------- 解析准确率：区间、可判定行数、词典基线 ----------------
    acc = read(os.path.join(ROOT, "output", "tables", "parse_accuracy_report.csv"))
    am = acc.set_index("字段")
    chk("解析准确率", "品牌CI下界", float(am.loc["品牌", "CI95下"]), 97.09)
    chk("解析准确率", "件数准确率", float(am.loc["件数", "准确率%"]), 99.22)
    cond = read(os.path.join(ROOT, "output", "tables", "parse_accuracy_conditional.csv"))
    cm = cond.set_index("字段")
    chk("解析准确率", "品牌可判定行数", int(cm.loc["品牌", "可判定行数"]), 98)
    chk("解析准确率", "品牌弃权行数", int(cm.loc["品牌", "弃权行数"]), 30)
    chk("解析准确率", "规格可判定行数", int(cm.loc["规格", "可判定行数"]), 65)
    chk("解析准确率", "件数可判定行数", int(cm.loc["件数", "可判定行数"]), 75)
    base = read(os.path.join(ROOT, "output", "tables", "parse_accuracy_baseline.csv"))
    b0 = base.iloc[0]
    chk("解析准确率", "第一版词典准确率", float(b0["准确率%"]), 81.25)

    # ---------------- 价格稳定性的三种口径（防止数字打架） ----------------
    price_list = obs.groupby(["platform", "item_id"])["price"].apply(
        lambda s: s.dropna().unique().tolist())
    multi = price_list[price_list.apply(len) > 1]
    rel = multi.apply(lambda vs: (max(vs) - min(vs)) / min(vs) if min(vs) > 0 else 0)
    chk("价格稳定性", "全商品重复观测数", int((obs.groupby(["platform", "item_id"]).size() >= 2).sum()), 598)
    chk("价格稳定性", "全商品价格变动数", len(multi), 70)
    chk("价格稳定性", "全商品波动>30%数", int((rel > 0.3).sum()), 60)
    st = read(os.path.join(ROOT, "output", "tables", "mc_price_stability_summary.csv"))
    stv = st.set_index("指标")["值"]
    chk("价格稳定性", "品类内重复观测数", int(stv["重复观测商品数"]), 387)
    chk("价格稳定性", "品类内价格未变占比%", round(float(stv["价格未变占比"]) * 100, 1), 87.1)

    # ---------------- 需求侧与子市场分段 ----------------
    tab = os.path.join(ROOT, "output", "tables")
    dw = read(os.path.join(tab, "mc_demand_weighted.csv")).set_index("口径")
    chk("需求侧", "件数加权中位", float(dw.loc["件数加权 · 付款件数下界", "点估计(元)"]), 16.8, PRICE_TOL)
    chk("需求侧", "金额加权中位", float(dw.loc["金额加权 · 价格×付款件数下界", "点估计(元)"]), 37.38, PRICE_TOL)
    chk("需求侧", "未加权(有付款文案子集)", float(dw.loc["未加权 · 仅有付款文案的商品", "点估计(元)"]), 19.9, PRICE_TOL)
    chk("需求侧", "有付款文案商品数", int(dw.loc["未加权 · 仅有付款文案的商品", "商品数"]), 731)
    chk("需求侧", "件数加权样本量", int(dw.loc["件数加权 · 付款件数下界", "商品数"]), 718)
    chk("需求侧", "金额加权样本量", int(dw.loc["金额加权 · 价格×付款件数下界", "商品数"]), 718)
    chk("需求侧", "金额加权分层区间宽度", float(dw.loc["金额加权 · 价格×付款件数下界", "分层区间宽度"]), 63.11, 0.05)
    chk("需求侧", "未加权分层区间宽度", float(dw.loc["未加权 · 全部品类内商品", "分层区间宽度"]), 5.0, 0.05)
    chk("需求侧", "件数加权分层区间宽度", float(dw.loc["件数加权 · 付款件数下界", "分层区间宽度"]), 7.0, 0.05)
    pbd = read(os.path.join(tab, "mc_priceband_supply_vs_demand.csv")).set_index("价格带")
    chk("需求侧", "100元以上金额占比%", float(pbd.loc["100元以上", "金额占比%"]), 23.77, TOL)
    chk("需求侧", "0-10元件数占比%", float(pbd.loc["0-10元", "件数占比%"]), 30.59, TOL)
    chk("需求侧", "0-10元商品数占比%", float(pbd.loc["0-10元", "商品数占比%"]), 21.95, TOL)
    sf = read(os.path.join(tab, "mc_segment_form.csv")).set_index("商品形态")
    chk("分段", "浓缩小包装商品数", int(sf.loc["浓缩小包装", "商品数"]), 274)
    chk("分段", "即饮瓶罐装商品数", int(sf.loc["即饮瓶罐装", "商品数"]), 142)
    chk("分段", "商用大包装商品数", int(sf.loc["商用大包装", "商品数"]), 122)
    chk("分段", "未判定商品数", int(sf.loc["未判定", "商品数"]), 355)
    chk("分段", "浓缩小包装每100ml", float(sf.loc["浓缩小包装", "每100ml中位"]), 10.76, PRICE_TOL)
    chk("分段", "即饮瓶罐装每100ml", float(sf.loc["即饮瓶罐装", "每100ml中位"]), 1.88, PRICE_TOL)
    chk("分段", "商用大包装每100ml", float(sf.loc["商用大包装", "每100ml中位"]), 3.29, PRICE_TOL)
    kt = read(os.path.join(tab, "mc_segment_keyword_tiers.csv")).set_index("分段")
    chk("分段", "低价入口件数占比%", float(kt.loc["低价入口", "付款件数下界占比%"]), 51.16, TOL)
    chk("分段", "高价带金额占比%", float(kt.loc["高价带", "金额下界占比%"]), 36.14, TOL)
    st = read(os.path.join(tab, "mc_segment_tests.csv")).set_index("假设")
    chk("假设检验", "H1 判定", str(st.loc["H1", "判定"]), "未通过FDR")
    chk("假设检验", "H2 判定", str(st.loc["H2", "判定"]), "通过FDR")
    chk("假设检验", "H3 判定", str(st.loc["H3", "判定"]), "未通过FDR")
    chk("假设检验", "H7 判定", str(st.loc["H7", "判定"]), "通过FDR")
    hs = read(os.path.join(tab, "mc_demand_head_sensitivity.csv"))
    h5 = hs[hs["情形"] == "去掉金额下界前 5 个商品"]
    chk("需求侧", "去掉头部5个后金额加权中位", float(h5["金额加权中位(元)"].iloc[0]), 28.22, PRICE_TOL)
    h20 = hs[hs["情形"] == "去掉金额下界前 20 个商品"]
    chk("需求侧", "去掉头部20个后金额加权中位", float(h20["金额加权中位(元)"].iloc[0]), 23.6, PRICE_TOL)

    # ---------------- 跨天复检 ----------------
    co = read(os.path.join(tab, "mc_crossday_overall.csv")).set_index("指标")
    chk("跨天复检", "首日唯一商品数", int(co.loc["首日唯一商品数", "值"]), 364)
    chk("跨天复检", "次日唯一商品数", int(co.loc["次日唯一商品数", "值"]), 347)
    chk("跨天复检", "两日都出现的商品数", int(co.loc["两日都出现的商品数", "值"]), 209)
    chk("跨天复检", "复现率(首日基数)", float(co.loc["复现率（首日为基数）", "值"]), 57.4, TOL)
    chk("跨天复检", "复现率(次日基数)", float(co.loc["复现率（次日为基数）", "值"]), 60.2, TOL)
    chk("跨天复检", "复检词数", int(co.loc["复检词数", "值"]), 12)
    ck = read(os.path.join(tab, "mc_crossday_by_keyword.csv"))
    tbk = ck[ck["平台"] == "淘宝"]
    chk("跨天复检", "淘宝复检词数", len(tbk), 12)
    chk("跨天复检", "逐词复现率最低%", float(tbk["复现率（次日为基数）"].min()), 40.0, TOL)
    chk("跨天复检", "逐词复现率最高%", float(tbk["复现率（次日为基数）"].max()), 72.9, TOL)

    # ---------------- 文档文本必须出现关键数字 ----------------
    readme_path = os.path.join(ROOT, "README.md")
    text = open(readme_path, encoding="utf-8").read()
    summary_path = os.path.join(ROOT, "SUMMARY.md")
    summary_text = open(summary_path, encoding="utf-8").read() if os.path.exists(summary_path) else ""

    for needle in ["4367", "1340", "914", "893", "19.98", "4.50", "8.84", "1.0085",
                   "0.1197", "99.22", "2.63", "2026-12-14 15:31",
                   "10.76", "1.88", "81.25", "97.09", "65%", "6.7%", "20.10",
                   "16.80", "37.38", "28.22", "未通过FDR", "57.4%", "60.2%",
                   "已完成 1 次复检", "不构成独立预注册",
                   "计算可复现，采集不可复现", "供给侧"]:
        CHECKS.append(("文档引用", "README 含 [%s]" % needle, 1 if needle in text else 0, 1,
                       needle in text))
    for needle in ["4367", "914", "19.98", "4.50", "99.22", "10.76", "1.88", "81.25",
                   "16.80", "37.38", "已完成 1 次跨天复检"]:
        CHECKS.append(("文档引用", "SUMMARY 含 [%s]" % needle, 1 if needle in summary_text else 0, 1,
                       needle in summary_text))
    qa_path = os.path.join(ROOT, "docs", "INTERVIEW_QA.md")
    qa_text = open(qa_path, encoding="utf-8").read() if os.path.exists(qa_path) else ""
    for needle in ["10.76", "1.88", "81.25", "97.09", "65%", "13.3%", "20.10",
                   "4 项基本一致 / 5 项小幅变化 / 5 项中等变化 / 4 项明显变化",
                   "供给分布不是需求分布", "方法闭环、没有业务闭环",
                   "已完成 1 次复检", "不构成独立预注册"]:
        CHECKS.append(("文档引用", "面试问答含 [%s]" % needle, 1 if needle in qa_text else 0, 1,
                       needle in qa_text))
    rp_path = os.path.join(ROOT, "docs", "RESUME_BULLETS.md")
    rp_text = open(rp_path, encoding="utf-8").read() if os.path.exists(rp_path) else ""
    for needle in ["15 个批次", "81.25", "99.22", "10.76", "1.88", "65%", "13.3%",
                   "4 项基本一致 / 5 项小幅 / 5 项中等 / 4 项明显变化",
                   "跨天复检"]:
        CHECKS.append(("文档引用", "简历描述含 [%s]" % needle, 1 if needle in rp_text else 0, 1,
                       needle in rp_text))

    # ---------------- 文档内部计数必须一致（防止概述数字与自己的表对不上） ----------------
    qa_count = len(re.findall(r"[*][*]Q[0-9]+[.]", qa_text))
    m = re.search(r"([0-9]+) *条面试追问", summary_text)
    summary_count = int(m.group(1)) if m else -1
    chk("文档引用", "INTERVIEW_QA 问答条数", qa_count, 27, 0)
    chk("文档引用", "SUMMARY 声明条数与问答条数一致", summary_count, qa_count, 0)

    CHECKS.append(("文档引用", "README 声明数据截止时间", 1 if MC_CUTOFF in text else 0, 1,
                   MC_CUTOFF in text))

    # ---------------- README 自动表格必须是最新的 ----------------
    rebuilt = build_readme.render(text)
    CHECKS.append(("自动表格", "README 表格与当前数据一致", 1 if rebuilt == text else 0, 1,
                   rebuilt == text))

    failed = [c for c in CHECKS if not c[4]]
    print("=" * 66)
    print("README 数字校验：共 %d 项，不一致 %d 项" % (len(CHECKS), len(failed)))
    print("=" * 66)
    if failed:
        cur = None
        for section, name, got, want, _ in failed:
            if section != cur:
                print("\n[%s]" % section)
                cur = section
            print("  ✗ %s: 实际 %s / 文档写 %s" % (name, got, want))
        print()
        print("请同步 README（可运行 python src/build_readme.py）并更新本文档里的期望值。")
        return 1
    print("全部一致。README 与 SUMMARY 的关键数字均可由仓库内数据重算。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
