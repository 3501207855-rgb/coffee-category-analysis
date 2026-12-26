"""淘宝链接的价格带对账、20 元阈值敏感性和同标称规格核价队列。"""
from pathlib import Path

import pandas as pd

from analyze import price_band
from analyze_demand import BANDS, load_scope

TABLES = Path(__file__).resolve().parents[1] / "output" / "tables"
GROUP = ["brand", "spec_value", "spec_unit", "unit_count", "total_ml", "boxes"]


def band_changes(tb):
    """只输出同一链接因改用中位价而跨档的记录，保留首次展示的来源。"""
    frame = tb.copy()
    frame["first_band"] = frame.first_price.map(price_band)
    frame["cross_20"] = "未跨20元"
    frame.loc[frame.price.lt(20) & frame.first_price.ge(20), "cross_20"] = "移入20元以下"
    frame.loc[frame.price.ge(20) & frame.first_price.lt(20), "cross_20"] = "移出20元以下"
    cols = ["item_id", "first_price", "price", "first_band", "price_band", "cross_20",
            "observations", "keyword_hits", "collected_at", "source_file", "keyword", "title"]
    return frame.loc[frame.first_band.ne(frame.price_band), cols].sort_values(["cross_20", "item_id"])


def exposure_tables(tb, observations):
    """同一批链接分别取最小/最大展示价，给出单次选价的样本内计数范围。"""
    keys = tb.set_index("item_id")
    if not keys.index.is_unique or keys.empty:
        raise ValueError("每个基线 ID 应仅出现一次，且总体不能为空")
    data = observations[observations.platform.eq("taobao") & observations.item_id.isin(keys.index)]
    grouped = data.groupby("item_id").price
    frame = grouped.agg(["size", "count", "nunique", "min", "max", "median"])
    if (set(frame.index) != set(keys.index) or frame["count"].ne(frame["size"]).any()
            or frame["size"].ne(keys.observations.reindex(frame.index)).any()
            or frame["median"].sub(keys.price.reindex(frame.index)).abs().gt(1e-8).any()):
        raise ValueError("展示记录和候选链接的分母或中位价不符")
    frame["first"] = keys.first_price
    represented = data.loc[data.price.eq(data.item_id.map(frame["median"])), "item_id"]
    frame["中位数曾展示"] = frame.index.isin(represented).astype(int)
    summary = []
    for value in [10, 20, 30, 50, 100]:
        always = frame["max"] < value
        ever = frame["min"] < value
        crosses = ever & ~always
        median_below = frame["median"] < value
        difference = frame["first"].lt(value) != median_below
        summary.append({"阈值元": value, "链接数": len(frame), "每次均低于": always.sum(),
                        "两侧都出现": crosses.sum(), "没有低于": (~ever).sum(), "至少一次低于": ever.sum(),
                        "中位价低于": median_below.sum(), "首次与中位分处两侧": difference.sum(),
                        "下限%": round(always.mean()*100, 2), "上限%": round(ever.mean()*100, 2)})
        frame[f"跨{value}元"] = crosses.astype(int)
    frame["title"] = keys.title
    varying = frame.loc[frame["nunique"].gt(1)].drop(columns="count").reset_index()
    varying = varying.rename(columns={"size": "展示行数", "nunique": "展示价种数", "min": "最低展示价",
                                      "max": "最高展示价", "first": "首次展示价", "median": "展示价中位"})
    return pd.DataFrame(summary), varying


def sensitivity(tb):
    """逐项说明分母、价格定义和严格小于的阈值，保留等于 20 的链接。"""
    clean = tb.loc[~tb.suspect_any]
    scenarios = [
        ("首次展示价", tb.first_price),
        ("链接中位价", tb.price),
        ("剔除任一质量标记", clean.price),
        ("再剔除临期及首次为广告位", clean.loc[~clean.is_expiry & clean.is_ad.eq(0), "price"]),
        ("仅首次为非广告位", tb.loc[tb.is_ad.eq(0), "price"]),
    ]
    rows = []
    for name, vals in scenarios:
        v = vals.dropna()
        rows.append({"口径": name, "链接数": len(v), "低于20元": int(v.lt(20).sum()),
                     "等于20元": int(v.eq(20).sum()), "高于20元": int(v.gt(20).sum()),
                     "低于20元占比%": round(100 * v.lt(20).mean(), 2),
                     "中位价": round(v.median(), 3) if len(v) else None,
                     **v.map(price_band).value_counts().reindex(BANDS, fill_value=0).to_dict()})
    return pd.DataFrame(rows)


def form_sensitivity(tb):
    """量化形态之间的换算覆盖差异，以及大包装单件假设的影响。"""
    frame = tb[tb.price_per_100ml.notna()]
    cases = [("整件量可算", frame), ("再剔除质量标记", frame[~frame.suspect_any]),
             ("仅件数明确", frame[frame.count_known.eq(1)]),
             ("仅推定单件", frame[frame.count_known.ne(1)])]
    results = []
    for form, base in tb.groupby("form"):
        for label, subset in cases:
            selected = subset[subset.form.eq(form)]
            results.append({
                "淘宝形态": form, "情景": label, "形态总链接数": len(base),
                "有效链接数": len(selected), "覆盖率%": round(len(selected) * 100 / len(base), 2),
                "链接价格中位": round(selected.price.median(), 3) if len(selected) else None,
                "标称整件毫升中位": selected.total_ml.median() if len(selected) else None,
                "每100ml中位": round(selected.price_per_100ml.median(), 3) if len(selected) else None,
            })
    return pd.DataFrame(results)


def review_pool(tb):
    """严格限制到已知品牌、件数明确的毫升多件装，并保留包装层级。"""
    valid = (tb.brand.notna() & tb.brand.ne("未识别") & tb.spec_unit.eq("ml")
             & tb.unit_count.gt(1) & tb.count_known.eq(1) & tb.total_ml.gt(0)
             & tb.price_per_100ml.notna() & ~tb.spec_conflict & ~tb.pack_ambiguous)
    x = tb.loc[valid].copy()
    x["boxes"] = x.pack_outer.fillna(1).astype(int)
    return x


def review_queue(tb):
    """相同标签不保证同款、同店或同优惠条件。"""
    x = review_pool(tb)
    grouped = x.groupby(GROUP, sort=False).price
    x["links"] = grouped.transform("size")
    x["min_price"] = grouped.transform("min")
    x["max_price"] = grouped.transform("max")
    x["spread_ratio"] = (x.max_price / x.min_price).round(2)
    x = x.loc[x.links.ge(2)].copy()
    x["review_status"] = "待核默认规格、优惠门槛及结算价"
    same = x.shop_clean.notna() & x.shop_clean.ne("") & x.duplicated(["shop_clean", "title"], keep=False)
    x["same_shop_title"] = same
    x["watch"] = [
        "、".join(k for k, yes in zip(["同店同标题", "临期或清仓", "价格标记", "店名缺失", "多层包装"],
                                     [r.same_shop_title, r.is_expiry, r.suspect_any,
                                      pd.isna(r.shop_clean) or not r.shop_clean, r.boxes > 1]) if yes)
        or "常规核价" for r in x.itertuples()
    ]
    cols = [*GROUP, "links", "min_price", "max_price", "spread_ratio", "item_id",
            "price", "price_per_100ml", "shop_clean", "unit_name", "observations",
            "first_price", "source_file", "keyword", "collected_at", "review_status", "title",
            "same_shop_title", "is_expiry", "suspect_any", "watch"]
    return x[cols].sort_values(
        ["spread_ratio", *GROUP, "price", "item_id"], ascending=[False] + [True] * (len(GROUP) + 2)
    )


def review_filter(tb):
    """每一步以上一步为分母。组内至少两个 ID，并不要求店铺不同。"""
    brand = tb[tb.brand.notna() & tb.brand.ne("未识别")]
    pool = review_pool(tb)
    queue = review_queue(tb)
    stages = [
        ("淘宝标题含咖啡液", tb, "按链接计数，保留最早标题"),
        ("品牌可识别", brand, "仅作品牌线索，不认定授权"),
        ("毫升多件装可换算", pool, "件数明确、总量可算、无规格冲突"),
        ("同组至少两个链接", queue, "按品牌、单件容量、总件数和外层包装分组"),
    ]
    prev, rows = len(tb), []
    for name, frame, meaning in stages:
        rows.append({"筛选步骤": name, "上步链接数": prev, "保留链接数": len(frame),
                     "本步排除": prev - len(frame), "口径": meaning})
        prev = len(frame)
    return pd.DataFrame(rows)


def pack_audit(tb):
    """把多层乘法和无法确认的复合标题单列，便于复核时间与名义容量。"""
    rows = tb[tb.pack_ambiguous | tb.pack_outer.gt(1)].copy()
    rows["决策"] = rows.apply(lambda r: "混写或多档，暂停换算" if r.pack_ambiguous else
                           ("仅展开件数，单件量未知" if pd.isna(r.total_ml) and pd.isna(r.total_g)
                            else "按多件总量换算，结算规格待核"), axis=1)
    return rows[["item_id", "title", "pack_inner", "pack_outer", "unit_count",
                 "total_ml", "total_g", "决策", "keyword", "source_file"]].sort_values("item_id")


def main():
    tb = load_scope()
    TABLES.mkdir(exist_ok=True, parents=True)
    obs = pd.read_csv(TABLES.parents[1] / "data/processed/mc_obs.csv",
                      encoding="utf-8-sig", dtype={"item_id": str})
    limits, varying = exposure_tables(tb, obs)
    outputs = [("mc_price_bounds", limits), ("mc_price_variation", varying)]
    builders = [("mc_priceband_reconciliation", band_changes),
                        ("mc_price_threshold", sensitivity), ("mc_price_review", review_queue),
                        ("mc_form_sensitivity", form_sensitivity), ("mc_review_filter", review_filter),
                        ("mc_pack_audit", pack_audit)]
    outputs.extend((name, build(tb)) for name, build in builders)
    for name, result in outputs:
        result.to_csv(TABLES / f"{name}.csv", index=False, encoding="utf-8-sig", lineterminator="\n")
        print(name, len(result))


if __name__ == "__main__":
    main()
