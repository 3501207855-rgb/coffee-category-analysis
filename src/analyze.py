"""咖啡液品类结构分析：清洗 → 字段解析 → 价格带/规格/品牌结构。

输入：data/raw/*.csv（淘宝搜索结果页原始采集）
输出：data/processed/coffee_clean.csv、output/figures/*.png、控制台摘要

口径说明（写进 README，结论必须与之一致）：
- price 为页面展示的实付价（促销后），单位元。
- sales_min 取页面"X+人付款"的下界，非真实成交件数，仅可做同口径相对比较。
- 规格从商品标题正则抽取，标题被平台截断的按缺失处理，不猜测。
"""
import glob
import os
import re

import pandas as pd

RAW_DIR = "data/raw"
OUT_DIR = "data/processed"
FIG_DIR = "output/figures"

# 品牌关键词：标题中先命中者即为品牌，避免"瑞幸浓缩/瑞幸咖啡浓缩"被拆成三个品牌
BRAND_KEYWORDS = [
    "瑞幸", "luckin", "隅田川", "AGF", "挪瓦", "NOWWA", "知乎知物", "三顿半", "永璞",
    "seesaw", "Seesaw", "库迪", "COTTI", "cotti", "Manner", "MANNER", "雀巢", "NESCAFÉ",
    "nescafe", "星巴克", "STARBUCKS", "costa", "COSTA", "贝纳颂", "元气森林", "燃茶",
    "麦斯威尔", "MAXIM", "maxim", "菲诺", "茅台", "illy", "ILLY", "辛鹿", "Sinloy",
    "摩可纳", "Moccona", "moccona", "chillglass", "Tims", "tims", "花田萃", "谷本",
]

B2B_KEYWORDS = ["商用", "奶茶店", "咖啡店", "餐饮", "1kg", "1KG", "1L", "1升", "批发", "1斤", "大桶"]

PRICE_BANDS = ["0-10元", "10-20元", "20-30元", "30-50元", "50-100元", "100元以上", "未知"]

# 这些词是品类/形态词，不能当品牌
BLOCK_BRAND_WORDS = {
    "浓缩", "超浓缩", "冷萃", "速溶", "即溶", "冻干", "咖啡", "咖啡液", "液", "黑咖", "咖啡粉",
    "拿铁", "美式", "意式", "商用", "家用", "冷热", "浓缩液", "摩卡", "榛果", "巧克力", "原味",
    "无糖", "零糖", "低糖", "0糖", "0脂", "高倍", "超浓", "浓咖",
}


def parse_sales(text):
    """'60万+人付款' -> 600000；'1000+人付款' -> 1000；无值 -> None"""
    t = str(text).replace("人付款", "").replace("+", "").strip()
    if not t:
        return None
    mult = 1
    for suffix, m in (("万", 10000), ("亿", 100000000)):
        if t.endswith(suffix):
            mult = m
            t = t[:-1]
            break
    try:
        return int(float(t) * mult)
    except ValueError:
        return None


def parse_brand(title):
    t = str(title)
    low = t.lower()
    for kw in BRAND_KEYWORDS:
        if kw.lower() in low:
            return "瑞幸" if kw.lower() == "luckin" else kw
    # 兜底：去掉方括号前缀后，取首个产品关键词之前的部分
    core = re.sub(r"^[\[【（(][^\]】）)]*[\]】）)]\s*", "", t).strip()
    for stop in ("咖啡液", "浓缩", "冷萃", "速溶", "咖啡", "液", "冻干"):
        idx = core.find(stop)
        if idx > 0:
            cand = core[:idx]
            cand = re.sub(r"[，,。!！:：|\-_/\\+0-9A-Za-z\u4e00-\u9fa5]*$", "", cand) if cand.endswith("进口") else cand
            cand = cand.replace("日本进口", "").replace("进口", "").strip()
            if (1 < len(cand) <= 8 and cand not in BLOCK_BRAND_WORDS
                    and not re.search(r"[0-9倍xX*]", cand)):
                return cand
    return "未识别"


def parse_spec(title):
    """抽取单件容量/克重、每件颗数、整包件数"""
    t = str(title)
    unit_ml = re.search(r"(\d+(?:\.\d+)?)\s*(?:ml|ML|毫升)", t)
    unit_g = re.search(r"(\d+(?:\.\d+)?)\s*(?:g|G|克)", t)
    kg = re.search(r"(\d+(?:\.\d+)?)\s*(?:kg|KG|千克|斤)", t)
    pack_ml = re.search(r"(\d+(?:\.\d+)?)\s*(?:ml|ML|毫升)\s*[\*x×]\s*(\d+)", t)
    cnt = re.search(r"(\d+)\s*(颗|条|袋|杯|包|瓶|盒|罐)", t)
    pack_cnt = re.search(r"[\*x×]\s*(\d+)\s*(颗|条|袋|杯|包|瓶|盒|罐)", t)

    spec_value = None
    spec_unit = None
    if pack_ml:
        spec_value, spec_unit = pack_ml.group(1), "ml"
    elif unit_ml:
        spec_value, spec_unit = unit_ml.group(1), "ml"
    elif unit_g:
        spec_value, spec_unit = unit_g.group(1), "g"
    elif kg:
        spec_value, spec_unit = kg.group(1), "kg"

    return {
        "spec_value": spec_value,
        "spec_unit": spec_unit,
        "unit_count": cnt.group(1) if cnt else None,
        "unit_name": cnt.group(2) if cnt else None,
        "pack_count": pack_cnt.group(1) if pack_cnt else None,
        "pack_name": pack_cnt.group(2) if pack_cnt else None,
    }


def total_ml(row):
    """整件总容量（ml），仅在能确定时给出"""
    if row["spec_unit"] != "ml" or not row["spec_value"]:
        return None
    per = float(row["spec_value"])
    uc = row["unit_count"]
    pc = row["pack_count"]
    uc = int(uc) if uc is not None and str(uc) != "nan" else None
    pc = int(pc) if pc is not None and str(pc) != "nan" else None
    if row["unit_name"] and uc:
        return per * uc
    if pc:
        return per * pc
    return per


def price_band(p):
    if pd.isna(p):
        return "未知"
    if p < 10:
        return "0-10元"
    if p < 20:
        return "10-20元"
    if p < 30:
        return "20-30元"
    if p < 50:
        return "30-50元"
    if p < 100:
        return "50-100元"
    return "100元以上"


COLUMNS = ["keyword", "title", "price", "sales", "shop", "item_id", "is_ad"]


def load_raw():
    """读取所有原始采集 CSV。

    多关键词采集的文件带 keyword 列（记录该商品由哪个搜索词命中），
    早期单关键词文件没有该列，统一补为 '咖啡液' 以便合并。
    """
    frames = []
    for path in sorted(glob.glob(os.path.join(RAW_DIR, "*.csv"))):
        df = pd.read_csv(path, dtype=str).fillna("")
        for col in COLUMNS:
            if col not in df.columns:
                df[col] = "咖啡液" if col == "keyword" else ""
        df = df[COLUMNS]
        df["source_file"] = os.path.basename(path)
        frames.append(df)
    if not frames:
        raise SystemExit("data/raw 下没有采集到的 csv")
    return pd.concat(frames, ignore_index=True)


def main():
    raw = load_raw()
    df = raw.copy()
    df["price"] = pd.to_numeric(df["price"], errors="coerce")
    df["sales_min"] = df["sales"].map(parse_sales)
    df["brand"] = df["title"].map(parse_brand)
    df = pd.concat([df, df["title"].map(parse_spec).apply(pd.Series)], axis=1)
    df["price_band"] = df["price"].map(price_band)
    df["in_scope"] = df["title"].str.contains("咖啡液", na=False).astype(int)
    df["is_b2b"] = df["title"].apply(lambda t: int(any(k in str(t) for k in B2B_KEYWORDS)))
    df["total_ml"] = df.apply(total_ml, axis=1)
    df["price_per_100ml"] = (df["price"] / df["total_ml"] * 100).round(2)
    df = df.drop_duplicates(subset=["item_id"]).reset_index(drop=True)

    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(FIG_DIR, exist_ok=True)
    df.to_csv(os.path.join(OUT_DIR, "coffee_clean.csv"), index=False, encoding="utf-8-sig")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
    plt.rcParams["axes.unicode_minus"] = False

    known = df[df["price"].notna() & df["sales_min"].notna()]
    unit = df[df["price_per_100ml"].notna()]

    print("=" * 64)
    print("咖啡液品类结构分析 · 数据摘要")
    print("=" * 64)
    print(f"原始行数 / 去重后商品数 : {len(raw)} -> {len(df)}")
    print(f"价格有效 / 销量有效     : {df['price'].notna().sum()} / {df['sales_min'].notna().sum()}")
    print(f"可算单位成本(ml口径)   : {len(unit)}")
    print(f"价格区间               : {df['price'].min()} ~ {df['price'].max()}，中位数 {df['price'].median()}")
    print(f"家用 / 商用标记        : {(df['is_b2b'] == 0).sum()} / {(df['is_b2b'] == 1).sum()}")
    print(f"广告位 / 自然位        : {(df['is_ad'] == '1').sum()} / {(df['is_ad'] != '1').sum()}")
    print(f"标题含「咖啡液」/ 不含 : {df['in_scope'].sum()} / {(1 - df['in_scope']).sum()}")
    print("— 各搜索词命中数 —")
    print(df["keyword"].value_counts().to_string())
    print("  * 广告位商品的 shop 字段是推广位文案（如「百亿补贴品牌优选」），不是真实店铺名，")
    print("    因此店铺维度结论只用自然位样本；价格与销量字段仍为商品实际展示值。")
    print("  * 淘宝搜索结果是被搜索与广告加权后的曝光顺序，不等于市场份额；")
    print("    结论只能表述为「该关键词下的供给结构」，不能表述为「市场格局」。")
    print()
    print("— 价格带 × SKU 数 × 销量中位 —")
    g = known.groupby("price_band").agg(sku=("price", "size"), 销量中位=("sales_min", "median"))
    g = g.reindex(PRICE_BANDS).dropna(how="all")
    print(g.to_string())
    print()
    print("— 品牌 TOP12 —")
    print(df["brand"].value_counts().head(12).to_string())
    print()
    print("— 每 100ml 价格（可算样本）—")
    if len(unit):
        print(f"中位数 {unit['price_per_100ml'].median()} 元，区间 "
              f"{unit['price_per_100ml'].min()} ~ {unit['price_per_100ml'].max()}")
    print()
    print("— 规格形态 —")
    print(df["unit_name"].value_counts().head(8).to_string())
    print()
    print("— 未识别品牌的样本（供人工补充品牌词表）—")
    for t in df[df["brand"] == "未识别"]["title"].head(8):
        print("   ", t[:52])

    fig, axes = plt.subplots(2, 2, figsize=(14, 10))
    vc = df["price_band"].value_counts().reindex(PRICE_BANDS).fillna(0)
    axes[0][0].bar(PRICE_BANDS, vc.values, color="#2f6f6b")
    axes[0][0].set_title("价格带 SKU 分布")
    axes[0][0].set_ylabel("商品数")
    for i, v in enumerate(vc.values):
        axes[0][0].text(i, v + 0.3, str(int(v)), ha="center", fontsize=9)
    axes[0][1].hist(df["price"].dropna(), bins=25, color="#c96f3f")
    axes[0][1].set_title("价格分布（元）")
    axes[0][1].set_xlabel("实付价")
    med = known.groupby("price_band")["sales_min"].median().reindex(PRICE_BANDS)
    axes[1][0].bar(med.index, med.values, color="#4a7ba7")
    axes[1][0].set_title("各价格带销量中位数（人付款，下界）")
    axes[1][0].tick_params(axis="x", rotation=25)
    br = df["brand"].value_counts().head(10)
    axes[1][1].barh(br.index[::-1], br.values[::-1], color="#7a5c9e")
    axes[1][1].set_title("品牌 TOP10（按 SKU 数）")
    plt.tight_layout()
    out = os.path.join(FIG_DIR, "01_price_structure.png")
    plt.savefig(out, dpi=140)
    plt.close()
    print()
    print("图已保存:", out)


if __name__ == "__main__":
    main()
