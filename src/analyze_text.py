# -*- coding: utf-8 -*-
"""卖点主张分析：主张词频、卖点与价格的对应关系、品牌结构与集中度、竞品对标。

输入：data/processed/coffee_inscope.csv（由 analyze.py 生成，品类内口径）
输出：output/figures/02_selling_points_brand.png
      output/figures/04_claim_price_premium.png
      output/tables/selling_points.csv
      output/tables/claim_price_premium.csv
      output/tables/brand_priceband.csv
      output/tables/brand_benchmark.csv
      output/tables/brand_concentration.csv
      output/tables/brand_claim_profile.csv

分析口径（结论必须与之一致）：
- 标题里的词分三类，不能混在一起数：
    主张词 CLAIMS：品牌用来说服消费者买它的理由（0糖0脂、鲜萃、阿拉比卡、便携…）
    风味词 FLAVORS：口味描述（生椰、美式、榛果、巧克力…）
    品类词 CATEGORY：品类与包装形态本身（浓缩、冷萃、胶囊、瓶装…）
  只把主张词当作"卖点"，否则"浓缩"这种全品类共有的词会淹没真实主张。
- 品牌维度只用 brand_tier == "品牌" 的样本（词典命中），
  长尾店铺与未识别不参与品牌对标，避免把店名当品牌。
- 卖点与价格的关系只做同口径比较：含某主张的商品价格中位数 vs 全体中位数。
  这是相关不是因果——高价商品本身更倾向于用这些词，存在选择偏差，README 已注明。
- 集中度指标基于品牌层 SKU 占比计算，是"被搜索结果暴露的 SKU 集中度"，
  不是市场份额，README 已注明。
"""
import os

import pandas as pd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

IN_CSV = "data/processed/coffee_inscope.csv"
FIG_DIR = "output/figures"
TAB_DIR = "output/tables"

PRICE_BANDS = ["0-10元", "10-20元", "20-30元", "30-50元", "50-100元", "100元以上"]

# 主张词：品牌用来打动消费者的具体理由
CLAIMS = {
    "健康属性": ["0糖0脂", "0蔗糖", "无糖", "零糖", "低糖", "低脂", "0脂", "0卡", "无添加",
                "低乳糖", "乳糖不耐受", "高蛋白", "无咖啡因"],
    "风味工艺": ["鲜萃", "冷萃", "冰滴", "日晒", "水洗", "深烘", "浅烘", "拼配", "单一产地",
                "精品", "锁鲜", "阿拉比卡", "进口", "高倍浓缩", "20倍", "浓缩工艺"],
    "使用场景": ["便携", "随身", "商用", "奶茶店", "咖啡店", "办公", "学生", "健身",
                "旅行", "户外", "提神", "独立包装", "家庭装", "礼盒"],
    "口味偏好": ["生椰", "摩卡", "榛果", "巧克力", "焦糖", "香草", "柑橘", "蓝莓", "玫瑰",
                "柠檬", "红糖", "太妃", "椰乳", "厚乳"],
}

# 品类词：品类与包装形态，不算卖点
CATEGORY = ["浓缩", "速溶", "即溶", "冻干", "咖啡液", "咖啡", "液", "胶囊", "瓶装", "袋装",
            "条装", "杯装", "盒装", "罐装", "家庭装", "整箱", "盒", "瓶", "袋", "条", "杯",
            "颗粒", "粉", "饮料", "冷热", "冲泡", "原液", "萃取液", "黑咖", "美式", "拿铁"]

FLAVOR_KEYWORDS = ["生椰", "美式", "拿铁", "黑咖", "摩卡", "榛果", "巧克力", "焦糖", "香草",
                   "柑橘", "蓝莓", "玫瑰", "柠檬", "红糖", "太妃", "椰乳", "厚乳", "白芸豆",
                   "荔枝", "可可", "榛子", "柚", "橙", "葡萄干", "柚C", "橙C"]

# 主张溢价分析的最小样本门槛，低于此只报频次不报价格中位
MIN_N_FOR_PREMIUM = 8


def claim_hits(titles):
    """返回 ({主张词: 命中商品数}, {主张组: 命中商品数})"""
    word_hits = {}
    group_hits = {}
    for t in titles:
        s = str(t)
        for group, words in CLAIMS.items():
            group_hit = False
            for w in words:
                if w in s:
                    word_hits[w] = word_hits.get(w, 0) + 1
                    group_hit = True
            if group_hit:
                group_hits[group] = group_hits.get(group, 0) + 1
    return word_hits, group_hits


def main():
    df = pd.read_csv(IN_CSV, dtype=str)
    df["price"] = pd.to_numeric(df["price"], errors="coerce")
    df["sales_min"] = pd.to_numeric(df["sales_min"], errors="coerce")
    df["price_per_100ml"] = pd.to_numeric(df["price_per_100ml"], errors="coerce")
    df["title"] = df["title"].fillna("")
    os.makedirs(FIG_DIR, exist_ok=True)
    os.makedirs(TAB_DIR, exist_ok=True)

    n_all = len(df)
    brands = df[df["brand_tier"] == "品牌"].copy()
    base_med = df["price"].median()

    print("=" * 70)
    print("卖点 / 风味 / 品牌结构分析")
    print("=" * 70)
    print(f"品类内样本 n={n_all}；参与品牌对标的品牌层样本 n={len(brands)}；全体价格中位数 {base_med} 元")

    # ---------- 主张词频 ----------
    word_hits, group_hits = claim_hits(df["title"])
    sp = pd.Series(word_hits).sort_values(ascending=False)
    sp.rename("商品数").to_csv(os.path.join(TAB_DIR, "selling_points.csv"), encoding="utf-8-sig", lineterminator="\n")
    print()
    print("— 主张词频 TOP15（含该主张的商品数 / 占样本比）—")
    for w, c in sp.head(15).items():
        print(f"   {w:<10} {c:>4}   {c / n_all:.1%}")
    print()
    print("— 主张分组覆盖率 —")
    for g, c in sorted(group_hits.items(), key=lambda x: -x[1]):
        print(f"   {g:<10} {c:>4}   {c / n_all:.1%}")

    # ---------- 风味词频 ----------
    flavor_hits = {}
    for t in df["title"]:
        for w in FLAVOR_KEYWORDS:
            if w in str(t):
                flavor_hits[w] = flavor_hits.get(w, 0) + 1
    fl = pd.Series(flavor_hits).sort_values(ascending=False)
    print()
    print("— 风味词频 TOP10（与主张词分开统计）—")
    for w, c in fl.head(10).items():
        print(f"   {w:<10} {c:>4}   {c / n_all:.1%}")

    # ---------- 卖点与价格 ----------
    rows = []
    for group, words in CLAIMS.items():
        for w in words:
            sub = df[df["title"].str.contains(w, regex=False, na=False)]
            if len(sub) == 0:
                continue
            row = {"主张组": group, "主张词": w, "商品数": len(sub), "覆盖率": round(len(sub) / n_all, 3)}
            if len(sub) >= MIN_N_FOR_PREMIUM:
                med = sub["price"].median()
                row["价格中位"] = round(med, 2)
                row["价差倍数"] = round(med / base_med, 2)
                row["销量下界中位"] = sub["sales_min"].median()
            rows.append(row)
    prem = pd.DataFrame(rows).sort_values(["商品数", "主张词"], ascending=[False, True])
    prem.to_csv(os.path.join(TAB_DIR, "claim_price_premium.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    print()
    print(f"— 卖点与价格（仅样本 ≥{MIN_N_FOR_PREMIUM} 的主张词；价格中位 vs 全体 {base_med} 元）—")
    show = prem[prem["商品数"] >= MIN_N_FOR_PREMIUM].sort_values("价差倍数", ascending=False)
    print(show.to_string(index=False))

    # ---------- 品牌 × 价格带 ----------
    top_brands = brands["brand"].value_counts()
    keep = top_brands[top_brands >= 3].index.tolist()
    cross = pd.crosstab(brands["brand"], brands["price_band"]).reindex(
        index=keep, columns=PRICE_BANDS, fill_value=0)
    cross = cross.loc[:, cross.sum() > 0]
    cross.to_csv(os.path.join(TAB_DIR, "brand_priceband.csv"), encoding="utf-8-sig", lineterminator="\n")
    print()
    print("— 品牌 × 价格带（品牌层，SKU>=3）—")
    print(cross.to_string())

    # ---------- 品牌集中度 ----------
    share = top_brands / len(brands)
    cr3 = round(share.head(3).sum(), 3)
    cr5 = round(share.head(5).sum(), 3)
    hhi = int((share ** 2).sum() * 10000)
    conc = pd.DataFrame([
        {"指标": "品牌层 SKU 数", "值": len(brands)},
        {"指标": "第一品牌 SKU 占比(CR1)", "值": round(share.iloc[0], 3)},
        {"指标": "前三品牌 SKU 占比(CR3)", "值": cr3},
        {"指标": "前五品牌 SKU 占比(CR5)", "值": cr5},
        {"指标": "HHI(以SKU占比计)", "值": hhi},
        {"指标": "第一品牌", "值": top_brands.index[0]},
    ])
    conc.to_csv(os.path.join(TAB_DIR, "brand_concentration.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    print()
    print("— 品牌层 SKU 集中度（注意：是搜索结果暴露的 SKU 集中度，不是市场份额）—")
    print(conc.to_string(index=False))

    # ---------- 竞品对标 ----------
    focus = [b for b in ["瑞幸", "雀巢", "AGF", "UCC", "隅田川", "金猫", "花田萃", "知乎知物",
                         "Tims", "永璞", "摩可纳", "chillglass", "三得利", "JOYINBAG"]
             if b in set(brands["brand"])]
    bench = brands[brands["brand"].isin(focus)].groupby("brand").agg(
        sku=("price", "size"),
        价格中位=("price", "median"),
        价格最低=("price", "min"),
        价格最高=("price", "max"),
        销量中位=("sales_min", "median"),
        主力价格带=("price_band", lambda s: s.value_counts().index[0]),
        主力形态=("unit_name", lambda s: s.dropna().mode().iloc[0] if len(s.dropna()) else "-"),
        每100ml中位=("price_per_100ml", "median"),
    ).round(2)
    bench = bench.sort_values("sku", ascending=False)
    bench.to_csv(os.path.join(TAB_DIR, "brand_benchmark.csv"), encoding="utf-8-sig", lineterminator="\n")
    print()
    print("— 代表品牌对标（品牌层）—")
    print(bench.to_string())

    # ---------- 品牌主张差异 ----------
    print()
    print("— 代表品牌的主张词结构（该品牌商品中含该主张的比例）—")
    prof_rows = []
    for b in focus:
        sub = brands[brands["brand"] == b]
        row = {"brand": b, "sku": len(sub)}
        for group, words in CLAIMS.items():
            hit = sub["title"].apply(lambda s: any(w in s for w in words)).sum()
            row[group] = round(hit / len(sub), 2) if len(sub) else 0
        prof_rows.append(row)
    prof = pd.DataFrame(prof_rows).set_index("brand")
    print(prof.to_string())
    prof.to_csv(os.path.join(TAB_DIR, "brand_claim_profile.csv"), encoding="utf-8-sig", lineterminator="\n")

    # ---------- 图 2：卖点词频 / 品牌价格带 / 主张分组 ----------
    fig, axes = plt.subplots(1, 3, figsize=(19, 6))
    sp.head(12).sort_values().plot.barh(ax=axes[0], color="#2f6f6b")
    axes[0].set_title("主张词频 TOP12（含该主张的商品数）")
    axes[0].set_xlabel("商品数")
    sub = cross.loc[cross.sum(axis=1).sort_values(ascending=False).index]
    sub.plot(kind="bar", stacked=True, ax=axes[1], colormap="YlOrBr")
    axes[1].set_title("品牌 × 价格带结构（品牌层，SKU≥3）")
    axes[1].set_xlabel("")
    axes[1].legend(title="价格带", fontsize=8)
    axes[1].tick_params(axis="x", rotation=30)
    gh = pd.Series(group_hits).sort_values()
    gh.plot.barh(ax=axes[2], color="#c96f3f")
    axes[2].set_title("主张分组覆盖率（占样本比）")
    axes[2].set_xlabel("商品数")
    plt.tight_layout()
    out2 = os.path.join(FIG_DIR, "02_selling_points_brand.png")
    plt.savefig(out2, dpi=140)
    plt.close()

    # ---------- 图 4：卖点与价格 ----------
    fig, ax = plt.subplots(figsize=(11, 6.5))
    show2 = show.sort_values("价差倍数")
    colors = ["#c96f3f" if v >= 1 else "#4a7ba7" for v in show2["价差倍数"]]
    ax.barh(show2["主张词"], show2["价差倍数"], color=colors)
    ax.axvline(1.0, color="black", ls="--", lw=1)
    ax.text(1.0, len(show2) - 0.3, " 全体中位数", fontsize=9, va="top")
    for i, (v, n) in enumerate(zip(show2["价差倍数"], show2["商品数"])):
        ax.text(v, i, f" {v}× (n={n})", va="center", fontsize=9)
    ax.set_xlabel("价格中位数 / 全体价格中位数")
    ax.set_title("卖点与价格：含该主张的商品 vs 全体（样本 ≥8 的主张词）")
    ax.set_xlim(0, max(1.6, show2["价差倍数"].max() * 1.25))
    plt.tight_layout()
    out4 = os.path.join(FIG_DIR, "04_claim_price_premium.png")
    plt.savefig(out4, dpi=140)
    plt.close()

    print()
    print("图已保存:")
    for p in (out2, out4):
        print("  ", p)


if __name__ == "__main__":
    main()
