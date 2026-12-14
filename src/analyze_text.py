"""卖点词频、品牌 × 价格带结构、竞品对标。

输入：data/processed/coffee_clean.csv（由 analyze.py 生成）
输出：output/figures/02_selling_points.png、03_brand_priceband.png、output/tables/brand_priceband.csv
"""
import os
import re

import pandas as pd
import jieba
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

CLEAN_CSV = "data/processed/coffee_clean.csv"
FIG_DIR = "output/figures"
TAB_DIR = "output/tables"

# 品类词、平台营销词不计入卖点
STOPWORDS = set("""
咖啡液 浓缩 咖啡 速溶 冷萃 冻干 液 家用 商用 进口 日本 品牌 旗舰店 专柜 正品 新鲜 包邮 现货
即溶 饮品 原料 商用原料 奶茶店 咖啡店 批发 专用 浓缩液 黑咖 拿铁 美式 意式 生椰 摩卡 榛果
无糖 0糖 0脂 零糖 低糖 高倍 超浓 浓咖 冷热 双泡 随身 便携 罐装 瓶装 袋装 条装 盒装 杯装
一盒 一箱 整箱 单盒 体验 尝鲜 下拉领优惠 官方 旗舰 正品保证 新人 尝鲜福利 白领福利
瑞幸 星巴克 隅田川 tims 挪瓦 agf 咖啡 冷萃 浓缩
""".split())

# 卖点词典：把这些有营销含义的词组作为卖点候选
SELLING_POINTS = [
    "0糖0脂", "无糖", "零糖", "低糖", "高蛋白", "高倍浓缩", "浓缩", "超浓", "特浓", "锁鲜",
    "冷萃", "冻干", "生椰", "0卡", "低脂", "无添加", "低乳糖", "乳糖不耐受", "阿拉比卡",
    "日晒", "水洗", "深烘", "浅烘", "中烘", "拼配", "单一产地", "精品", "进口",
    "便携", "随身", "商用", "鲜萃", "小众", "0脂", "3秒速溶", "速溶", "黑咖", "美式", "拿铁",
]


def main():
    df = pd.read_csv(CLEAN_CSV)
    df["title"] = df["title"].fillna("").astype(str)
    os.makedirs(FIG_DIR, exist_ok=True)
    os.makedirs(TAB_DIR, exist_ok=True)

    # ---------- 卖点词频 ----------
    hits = {}
    for t in df["title"]:
        for p in SELLING_POINTS:
            if p in t:
                hits[p] = hits.get(p, 0) + 1
    sp = pd.Series(hits).sort_values(ascending=False)
    sp.to_csv(os.path.join(TAB_DIR, "selling_points.csv"), encoding="utf-8-sig")

    # ---------- 品牌 × 价格带 ----------
    band_order = ["0-10元", "10-20元", "20-30元", "30-50元", "50-100元", "100元以上"]
    top_brands = df["brand"].value_counts().head(6).index.tolist()
    cross = pd.crosstab(df["brand"], df["price_band"]).reindex(columns=band_order, fill_value=0)
    cross = cross[cross.sum(axis=1) > 0]
    cross.to_csv(os.path.join(TAB_DIR, "brand_priceband.csv"), encoding="utf-8-sig")

    # ---------- 竞品对标 ----------
    focus = [b for b in ["瑞幸", "隅田川", "Tims", "AGF", "挪瓦", "知乎知物"] if b in set(df["brand"])]
    bench = df[df["brand"].isin(focus)].groupby("brand").agg(
        sku=("price", "size"),
        价格中位=("price", "median"),
        价格最低=("price", "min"),
        价格最高=("price", "max"),
        销量中位=("sales_min", "median"),
        主力规格=("unit_name", lambda s: s.dropna().mode().iloc[0] if len(s.dropna()) else "-"),
        每100ml中位=("price_per_100ml", "median"),
    ).round(2)
    bench.to_csv(os.path.join(TAB_DIR, "brand_benchmark.csv"), encoding="utf-8-sig")

    print("=" * 66)
    print("卖点词频 / 品牌 × 价格带 / 竞品对标")
    print("=" * 66)
    print("— 卖点词频 TOP15（按含该词的商品数）—")
    print(sp.head(15).to_string())
    print()
    print("— 品牌 × 价格带 交叉表 —")
    print(cross.to_string())
    print()
    print("— 竞品对标 —")
    print(bench.to_string())

    fig, axes = plt.subplots(1, 2, figsize=(15, 5.6))
    sp.head(15).sort_values().plot.barh(ax=axes[0], color="#2f6f6b")
    axes[0].set_title("标题卖点词频 TOP15（含该词的商品数）")
    axes[0].set_xlabel("商品数")
    sub = cross.loc[cross.sum(axis=1).sort_values(ascending=False).index]
    sub.plot(kind="bar", stacked=True, ax=axes[1], colormap="YlOrBr")
    axes[1].set_title("品牌 × 价格带结构")
    axes[1].set_xlabel("")
    axes[1].legend(title="价格带", fontsize=8)
    axes[1].tick_params(axis="x", rotation=20)
    plt.tight_layout()
    out = os.path.join(FIG_DIR, "02_selling_points_brand.png")
    plt.savefig(out, dpi=140)
    plt.close()
    print()
    print("图已保存:", out)


if __name__ == "__main__":
    main()
