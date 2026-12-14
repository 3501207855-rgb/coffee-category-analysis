# -*- coding: utf-8 -*-
"""校验 README 中的关键数字是否与 data/processed/ 的实际数据一致。

为什么需要这个脚本：
README 里写满了具体数字（SKU 数、价格中位、占比、单位成本……）。
人肉核对会漂移，一旦数据或代码改了而 README 没改，结论就自相矛盾。
这个脚本把 README 的关键断言逐条重算一遍，任何不一致都会以非零退出码报错，
可以直接挂在 CI 上。

用法：
    python src/verify_readme.py
退出码 0 表示全部一致，1 表示存在不一致（并打印差异明细）。
"""
import glob
import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW_DIR = os.path.join(ROOT, "data", "raw")
INSCOPE = os.path.join(ROOT, "data", "processed", "coffee_inscope.csv")

TOL = 0.05  # 百分比/倍数类断言的容差


def approx(a, b, tol=TOL):
    try:
        return abs(float(a) - float(b)) <= tol
    except (TypeError, ValueError):
        return str(a) == str(b)


def main():
    if not os.path.exists(INSCOPE):
        print("缺少 data/processed/coffee_inscope.csv，请先运行 python src/analyze.py")
        return 1

    df = pd.read_csv(INSCOPE, dtype=str)
    for c in ["price", "sales_min", "price_per_100ml", "price_per_100g",
              "is_b2b", "is_promo", "unit_count"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["title"] = df["title"].fillna("")

    brands = df[df["brand_tier"] == "品牌"]
    ml = df[df["price_per_100ml"].notna()]
    gk = df[df["price_per_100g"].notna()]
    band = df["price_band"].value_counts()
    sales_by_band = df.groupby("price_band")["sales_min"].median()
    unit = df["unit_name"].value_counts()
    bcount = brands["brand"].value_counts()

    raw_rows = 0
    for p in glob.glob(os.path.join(RAW_DIR, "*.csv")):
        raw_rows += len(pd.read_csv(p, dtype=str))

    checks = []

    def chk(section, name, got, want):
        checks.append((section, name, got, want, approx(got, want)))

    # --- 2. 数据来源与采样方法 ---
    chk("采样", "原始行数", raw_rows, 870)
    chk("采样", "品类内样本数", len(df), 229)

    kw = df["keyword"].value_counts()
    for k, v in [("咖啡液", 47), ("咖啡液 1kg", 30), ("冷萃咖啡液", 28), ("咖啡液胶囊", 27),
                 ("咖啡液商用", 23), ("意式咖啡液", 22), ("咖啡液 家用", 16), ("咖啡液 瓶装", 16),
                 ("浓缩咖啡液", 7), ("加浓美式", 6), ("速溶咖啡液", 5), ("浓缩液", 2)]:
        chk("采样", f"搜索词[{k}]命中", int(kw.get(k, 0)), v)

    # --- 2.3 字段口径 ---
    chk("口径", "推广位样本数", int((df["is_promo"] == 1).sum()), 130)
    chk("口径", "自然位样本数", int((df["is_promo"] == 0).sum()), 99)

    # --- 2.4 品牌分层 ---
    tier = df["brand_tier"].value_counts()
    chk("品牌分层", "品牌层", int(tier.get("品牌", 0)), 158)
    chk("品牌分层", "长尾店铺层", int(tier.get("长尾店铺", 0)), 63)
    chk("品牌分层", "未识别层", int(tier.get("未识别", 0)), 8)

    # --- 3.1 价格带 ---
    chk("价格带", "价格下界", df["price"].min(), 5.3)
    chk("价格带", "价格上界", df["price"].max(), 336.0)
    chk("价格带", "价格中位数", df["price"].median(), 21.8)
    for b, v in [("0-10元", 37), ("10-20元", 71), ("20-30元", 43),
                 ("30-50元", 45), ("50-100元", 23), ("100元以上", 10)]:
        chk("价格带", f"{b} SKU 数", int(band.get(b, 0)), v)
    for b, v in [("0-10元", 16.2), ("10-20元", 31.0), ("20-30元", 18.8),
                 ("30-50元", 19.7), ("50-100元", 10.0), ("100元以上", 4.4)]:
        chk("价格带", f"{b} 占比", round(band[b] / len(df) * 100, 1), v)
    for b, v in [("0-10元", 2000), ("10-20元", 1000), ("20-30元", 1000),
                 ("30-50元", 700), ("50-100元", 7000), ("100元以上", 8500)]:
        chk("价格带", f"{b} 销量下界中位", sales_by_band[b], v)

    # --- 3.2 规格与单位成本 ---
    for k, v in [("杯", 22), ("条", 13), ("颗", 10), ("袋", 5), ("盒", 2), ("瓶", 2), ("包", 1)]:
        chk("规格", f"形态[{k}]", int(unit.get(k, 0)), v)
    chk("规格", "独立小包装合计(杯+条+颗)",
        int(unit.get("杯", 0) + unit.get("条", 0) + unit.get("颗", 0)), 45)
    chk("单位成本", "每100ml 可算样本", len(ml), 26)
    chk("单位成本", "每100g 可算样本", len(gk), 18)
    chk("单位成本", "每100ml 中位", round(ml["price_per_100ml"].median(), 2), 7.80)
    chk("单位成本", "每100ml 下界", ml["price_per_100ml"].min(), 0.78)
    chk("单位成本", "每100ml 上界", ml["price_per_100ml"].max(), 26.53)
    chk("单位成本", "每100g 中位", round(gk["price_per_100g"].median(), 2), 8.51)
    chk("单位成本", "每100g 下界", gk["price_per_100g"].min(), 1.26)
    chk("单位成本", "每100g 上界", gk["price_per_100g"].max(), 34.39)
    chk("单位成本", "瑞幸可算每100ml 条数", len(ml[ml["brand"] == "瑞幸"]), 14)
    chk("单位成本", "瑞幸无法算整件量条数", 64 - len(ml[ml["brand"] == "瑞幸"]), 50)

    # --- 3.3 品牌格局 ---
    for b, v in [("瑞幸", 64), ("花田萃", 13), ("金猫", 13), ("雀巢", 10), ("AGF", 8),
                 ("UCC", 8), ("隅田川", 5), ("Tims", 4), ("永璞", 4), ("魔饮", 4),
                 ("chillglass", 3), ("三得利", 3)]:
        chk("品牌格局", f"{b} SKU 数", int(bcount.get(b, 0)), v)
    chk("品牌格局", "瑞幸占品牌层比例", round(64 / len(brands) * 100, 1), 40.5)
    cross = pd.crosstab(brands["brand"], brands["price_band"])
    for b, v in [("0-10元", 15), ("10-20元", 12), ("20-30元", 17),
                 ("30-50元", 9), ("50-100元", 6), ("100元以上", 5)]:
        chk("品牌格局", f"瑞幸 {b} SKU 数", int(cross.loc["瑞幸", b]), v)

    # --- 3.4 家用 / 商用 ---
    chk("家用商用", "家用样本数", int((df["is_b2b"] == 0).sum()), 191)
    chk("家用商用", "商用样本数", int((df["is_b2b"] == 1).sum()), 38)
    chk("家用商用", "家用价格中位", df[df["is_b2b"] == 0]["price"].median(), 22.0)
    chk("家用商用", "商用价格中位", df[df["is_b2b"] == 1]["price"].median(), 20.8)
    chk("家用商用", "商用价格上界", df[df["is_b2b"] == 1]["price"].max(), 54.84)
    b2b_kw = df[df["is_b2b"] == 1]["keyword"].value_counts()
    chk("家用商用", "商用样本来自[咖啡液商用]", int(b2b_kw.get("咖啡液商用", 0)), 20)
    chk("家用商用", "商用样本来自[咖啡液 1kg]", int(b2b_kw.get("咖啡液 1kg", 0)), 10)

    # --- 3.5 卖点主张 ---
    for w, v in [("冷萃", 89), ("0脂", 89), ("生椰", 81), ("0糖0脂", 69), ("商用", 35),
                 ("无糖", 33), ("鲜萃", 25), ("便携", 22), ("阿拉比卡", 17), ("进口", 16)]:
        hit = int(df["title"].str.contains(w, regex=False, na=False).sum())
        chk("卖点主张", f"主张词[{w}]商品数", hit, v)
    for w, v in [("便携", 9.6), ("冷萃", 38.9), ("0脂", 38.9), ("生椰", 35.4)]:
        hit = int(df["title"].str.contains(w, regex=False, na=False).sum())
        chk("卖点主张", f"主张词[{w}]覆盖率", round(hit / len(df) * 100, 1), v)
    for w, v in [("美式", 160), ("黑咖", 150), ("拿铁", 109), ("生椰", 81)]:
        hit = int(df["title"].str.contains(w, regex=False, na=False).sum())
        chk("卖点主张", f"风味词[{w}]商品数", hit, v)

    # --- 3.6 竞品对标 ---
    def bench_of(b):
        s = brands[brands["brand"] == b]
        return s["price"].median(), s["sales_min"].median(), len(s)
    for b, pm, sm, n in [("瑞幸", 22.90, 6000, 64), ("隅田川", 37.38, 10000, 5),
                         ("永璞", 67.16, 6500, 4), ("Tims", 9.80, 4000, 4),
                         ("AGF", 14.56, 2500, 8), ("UCC", 10.81, 2500, 8),
                         ("雀巢", 15.95, 2500, 10), ("金猫", 28.11, 200, 13),
                         ("花田萃", 19.90, 1000, 13)]:
        p, s, c = bench_of(b)
        chk("竞品对标", f"{b} 价格中位", round(p, 2), pm)
        chk("竞品对标", f"{b} 销量下界中位", s, sm)
        chk("竞品对标", f"{b} SKU 数", c, n)

    # --- 3.6 卖点与价格 ---
    base_med = df["price"].median()
    chk("卖点与价格", "全体价格中位数", round(base_med, 2), 21.8)
    for w, n, pm, mult in [("阿拉比卡", 17, 27.51, 1.26), ("鲜萃", 25, 26.41, 1.21),
                            ("冷萃", 89, 23.94, 1.10), ("便携", 22, 23.85, 1.09),
                            ("生椰", 81, 23.00, 1.06), ("0糖0脂", 69, 23.20, 1.06),
                            ("0脂", 89, 22.90, 1.05), ("商用", 35, 21.80, 1.00),
                            ("无糖", 33, 19.90, 0.91), ("奶茶店", 11, 19.80, 0.91),
                            ("20倍", 9, 17.60, 0.81), ("进口", 16, 14.20, 0.65),
                            ("榛果", 13, 9.90, 0.45)]:
        sub = df[df["title"].str.contains(w, regex=False, na=False)]
        chk("卖点与价格", f"[{w}] 商品数", len(sub), n)
        chk("卖点与价格", f"[{w}] 价格中位", round(sub["price"].median(), 2), pm)
        chk("卖点与价格", f"[{w}] 价差倍数", round(sub["price"].median() / base_med, 2), mult)

    # --- 3.3 品牌集中度 ---
    share = bcount / len(brands)
    chk("品牌格局", "CR1", round(share.iloc[0], 3), 0.405)
    chk("品牌格局", "CR3", round(share.head(3).sum(), 3), 0.570)
    chk("品牌格局", "CR5", round(share.head(5).sum(), 3), 0.684)
    chk("品牌格局", "HHI", int((share ** 2).sum() * 10000), 1915)

    # --- 3.1 价格带补充数字 ---
    chk("价格带", "20-50元 合计SKU", int(band["20-30元"] + band["30-50元"]), 88)
    bins = pd.cut(df["price"].dropna(), bins=range(0, 360, 20), right=False)
    bvc = bins.value_counts()
    for lo_, hi_, v in [(120, 140, 0), (220, 240, 0), (240, 260, 0), (260, 280, 0),
                        (280, 300, 0), (300, 320, 0)]:
        chk("价格带", f"空白带 {lo_}-{hi_} 元 SKU 数", int(bvc.get(pd.Interval(lo_, hi_), 0)), v)
    chk("价格带", "100元以上 SKU 数", int(band["100元以上"]), 10)

    # --- 3.3 品牌数量口径 ---
    all_brand_counts = brands["brand"].value_counts()
    chk("品牌格局", "品牌层 distinct 品牌数", int(len(all_brand_counts)), 26)
    chk("品牌格局", "非瑞幸品牌数", int(len(all_brand_counts)) - 1, 25)
    chk("品牌格局", "非瑞幸品牌 SKU 合计", int(all_brand_counts.drop("瑞幸").sum()), 94)
    chk("品牌格局", "非瑞幸品牌单个最大 SKU 数", int(all_brand_counts.drop("瑞幸").max()), 13)


    # 口径自检：value_counts().nunique() 数的是"不同计数值的个数"，不是品牌数。
    # 用两个独立方式确认品牌数，避免断言本身写错对象。
    chk("口径自检", "品牌数(直接nunique)", int(brands["brand"].nunique()), 26)
    chk("口径自检", "品牌数(value_counts长度)", int(len(brands["brand"].value_counts())), 26)
    chk("口径自检", "品牌层SKU总数", int(len(brands)), 158)
    # --- 3.4 商用价格带分布 ---
    ct = pd.crosstab(df["price_band"], df["is_b2b"])
    b2b_total = int((df["is_b2b"] == 1).sum())
    in_10_50 = int(ct.loc[["10-20元", "20-30元", "30-50元"], 1].sum())
    chk("家用商用", "商用落在10-50元带", in_10_50, 34)
    chk("家用商用", "商用总数", b2b_total, 38)
    chk("家用商用", "商用在0-10元带", int(ct.loc["0-10元", 1]), 3)
    chk("家用商用", "商用在50-100元带", int(ct.loc["50-100元", 1]), 1)

    # --- 标题长度：确认采集端 100 字符截取未触发（单位成本缺口的归因）---
    chk("规格", "品类内标题最长字符数", int(df["title"].str.len().max()), 42)
    chk("规格", "标题长度>=100 的商品数(截取未触发)", int((df["title"].str.len() >= 100).sum()), 0)

    # --- 3.7 选品结论引用的数字 ---
    chk("结论引用", "CR1(瑞幸占品牌层)", round(bcount.iloc[0] / len(brands), 3), 0.405)
    chk("结论引用", "品牌层 SKU 合计", len(brands), 158)

    failed = [c for c in checks if not c[4]]
    print("=" * 66)
    print(f"README 数字校验：共 {len(checks)} 项，不一致 {len(failed)} 项")
    print("=" * 66)
    if failed:
        cur = None
        for section, name, got, want, _ in failed:
            if section != cur:
                print(f"\n[{section}]")
                cur = section
            print(f"  ✗ {name}: 实际 {got} / README 写 {want}")
        print()
        print("请同步 README 或重新运行分析脚本。")
        return 1
    print("全部一致。README 中的关键数字与 data/processed/ 实际数据吻合。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
