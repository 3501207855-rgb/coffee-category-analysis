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
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import analyze_quality as aq  # noqa: E402  复用 bootstrap 实现，避免两套算法
import build_readme  # noqa: E402  复用自动表格渲染，检查 README 是否最新

TOL = 0.05          # 百分比 / 倍数类断言容差
PRICE_TOL = 0.02    # 价格类断言容差（元）

# 文档声明的数据截止时间。定时采集后续新增的数据不影响本校验。
MC_CUTOFF = "2026-12-14 16:36"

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
    chk("规模", "观测数", len(obs), 3788)
    chk("规模", "商品数", len(sku), 1332)
    chk("规模", "品类内商品数", len(scope), 912)
    chk("规模", "淘宝品类内", len(tb), 891)
    chk("规模", "京东品类内", len(jd), 21)
    chk("规模", "淘宝搜索词数", int(tb["keyword"].nunique()), 48)
    chk("规模", "京东搜索词数", int(jd["keyword"].nunique()), 1)
    chk("规模", "采样批次数", int(obs["wave"].nunique()), 14)
    chk("规模", "采样时段数", int(obs["slot_id"].nunique()), 2)
    chk("规模", "首批采集时间", str(obs["collected_at"].min())[:16], "2026-12-14 15:31")
    chk("规模", "末批采集时间", str(obs["collected_at"].max())[:16], "2026-12-14 16:26")

    # ---------------- 阶段二核心指标（bootstrap 重算） ----------------
    def boot(sub, col):
        med, lo, hi, n = aq.bootstrap_median_ci(sub[col].dropna())
        return med, lo, hi, n

    med, lo, hi, n = boot(tb, "price")
    chk("核心指标", "淘宝价格中位", round(med, 2), 20.1, PRICE_TOL)
    chk("核心指标", "淘宝价格CI下", round(lo, 2), 19.8, PRICE_TOL)
    chk("核心指标", "淘宝价格CI上", round(hi, 2), 22.23, PRICE_TOL)
    chk("核心指标", "淘宝价格样本量", n, 891)

    med, lo, hi, n = boot(tb, "price_per_100ml")
    chk("核心指标", "淘宝每100ml中位", round(med, 2), 4.5, PRICE_TOL)
    chk("核心指标", "淘宝每100mlCI下", round(lo, 2), 3.6, PRICE_TOL)
    chk("核心指标", "淘宝每100mlCI上", round(hi, 2), 6.56, PRICE_TOL)
    chk("核心指标", "淘宝每100ml样本量", n, 209)

    med, lo, hi, n = boot(tb, "price_per_100g")
    chk("核心指标", "淘宝每100g中位", round(med, 2), 8.84, PRICE_TOL)
    chk("核心指标", "淘宝每100gCI下", round(lo, 2), 6.42, PRICE_TOL)
    chk("核心指标", "淘宝每100gCI上", round(hi, 2), 11.0, PRICE_TOL)
    chk("核心指标", "淘宝每100g样本量", n, 54)

    med, lo, hi, n = boot(jd, "price")
    chk("核心指标", "京东价格中位", round(med, 2), 35.9, PRICE_TOL)
    chk("核心指标", "京东价格样本量", n, 21)

    # ---------------- 价格带 ----------------
    band = tb["price_band"].value_counts()
    for b, v in [("0-10元", 196), ("10-20元", 247), ("20-30元", 169),
                 ("30-50元", 163), ("50-100元", 69), ("100元以上", 47)]:
        chk("价格带", "淘宝 %s 商品数" % b, int(band.get(b, 0)), v)
    chk("价格带", "淘宝 10-20元占比%", round(band.get("10-20元", 0) / len(tb) * 100, 1), 27.7)
    chk("价格带", "淘宝 100元以上占比%", round(band.get("100元以上", 0) / len(tb) * 100, 1), 5.3)

    # ---------------- 质量标记 ----------------
    chk("质量标记", "观测级可疑数", int(obs["suspect_any"].sum()), 695)
    chk("质量标记", "观测级可疑占比%", round(obs["suspect_any"].sum() / len(obs) * 100, 2), 18.35)
    chk("质量标记", "观测级临期数", int(obs["is_expiry"].sum()), 92)
    # 商品级：同一商品只要有一条观测可疑就算可疑（与 src/quality.py 的口径一致）
    sku_any = obs.groupby(["platform", "item_id"])["suspect_any"].max()
    chk("质量标记", "商品级可疑数", int(sku_any.sum()), 95)
    chk("质量标记", "商品级可疑占比%", round(sku_any.sum() / len(sku) * 100, 2), 7.13)

    # ---------------- 敏感性三档 ----------------
    sens = read(os.path.join(ROOT, "output", "tables", "mc_sensitivity.csv"))
    s_tb = sens[sens["平台"] == "taobao"].set_index("口径")
    chk("敏感性", "全量 每100ml中位", float(s_tb.loc["全量", "每100ml中位"]), 4.5, PRICE_TOL)
    chk("敏感性", "剔除可疑 每100ml中位", float(s_tb.loc["剔除可疑", "每100ml中位"]), 4.5, PRICE_TOL)
    chk("敏感性", "保守口径 每100ml中位", float(s_tb.loc["保守口径", "每100ml中位"]), 3.76, PRICE_TOL)
    chk("敏感性", "保守口径 每100ml样本量", int(s_tb.loc["保守口径", "每100ml可算样本"]), 138)
    chk("敏感性", "全量 价格中位", float(s_tb.loc["全量", "价格中位"]), 20.1, PRICE_TOL)
    chk("敏感性", "保守口径 价格中位", float(s_tb.loc["保守口径", "价格中位"]), 20.1, PRICE_TOL)

    # ---------------- 店铺类型 / 临期促销 ----------------
    shop = read(os.path.join(ROOT, "output", "tables", "mc_official_dealer.csv"))
    sh = shop[shop["平台"] == "taobao"].set_index("店铺类型")
    chk("店铺类型", "淘宝官方商品数", int(sh.loc["官方", "品类内商品数"]), 42)
    chk("店铺类型", "淘宝经销商商品数", int(sh.loc["经销商", "品类内商品数"]), 566)
    chk("店铺类型", "淘宝未判定商品数", int(sh.loc["未判定", "品类内商品数"]), 283)

    ep = read(os.path.join(ROOT, "output", "tables", "mc_expiry_promo.csv"))
    ep_all = ep[ep["分组"] == "全部"].set_index("促销状态")
    chk("临期促销", "促销位商品数", int(ep_all.loc["是", "品类内商品数"]), 19)
    chk("临期促销", "促销位价格中位", float(ep_all.loc["是", "价格中位"]), 11.92, PRICE_TOL)
    chk("临期促销", "非促销位商品数", int(ep_all.loc["否", "品类内商品数"]), 665)
    chk("临期促销", "非促销位价格中位", float(ep_all.loc["否", "价格中位"]), 20.9, PRICE_TOL)

    # ---------------- 同口径效应 ----------------
    eff = read(os.path.join(ROOT, "output", "tables", "mc_effect_fair.csv"))
    e = eff.set_index("效应")
    chk("效应对比", "采样时间效应", float(e.loc["采样时间效应", "离散度中位"]), 0.0833)
    chk("效应对比", "关键词选择效应", float(e.loc["关键词选择效应", "离散度中位"]), 0.9417)
    chk("效应对比", "采样时间效应样本量", int(e.loc["采样时间效应", "样本量n"]), 12)
    chk("效应对比", "关键词选择效应样本量", int(e.loc["关键词选择效应", "样本量n"]), 7)

    # ---------------- 跨平台（线索） ----------------
    cross = read(os.path.join(ROOT, "output", "tables", "mc_matched_keyword_price.csv"))
    chk("跨平台", "同关键词配对比值", float(cross["京东/淘宝"].iloc[0]), 2.278, 0.01)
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

    # ---------------- 文档文本必须出现关键数字 ----------------
    readme_path = os.path.join(ROOT, "README.md")
    text = open(readme_path, encoding="utf-8").read()
    summary_path = os.path.join(ROOT, "SUMMARY.md")
    summary_text = open(summary_path, encoding="utf-8").read() if os.path.exists(summary_path) else ""

    for needle in ["3788", "1332", "912", "891", "20.1", "4.50", "8.84", "0.9417",
                   "0.0833", "99.22", "2.28", "2026-12-14 15:31", "MC_CUTOFF_NOT_USED"]:
        if needle == "MC_CUTOFF_NOT_USED":
            continue
        CHECKS.append(("文档引用", "README 含 [%s]" % needle, 1 if needle in text else 0, 1,
                       needle in text))
    for needle in ["3788", "912", "20.1", "4.50", "99.22"]:
        CHECKS.append(("文档引用", "SUMMARY 含 [%s]" % needle, 1 if needle in summary_text else 0, 1,
                       needle in summary_text))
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
