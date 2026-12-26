"""淘宝链接的价格带对账、20 元阈值敏感性和同标称规格核价队列。"""
from pathlib import Path

import pandas as pd

from analyze import price_band
from analyze_demand import BANDS, load_scope

TABLES = Path(__file__).resolve().parents[1] / "output" / "tables"
GROUP = ["brand", "spec_value", "spec_unit", "unit_count", "total_ml"]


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


def review_queue(tb):
    """仅匹配可解析的多件毫升装。相同标签不保证同款、同店或同优惠条件。"""
    x = tb.loc[tb.brand.ne("未识别") & tb.spec_unit.eq("ml") & tb.unit_count.gt(1)
               & tb.total_ml.gt(0) & tb.price_per_100ml.notna() & ~tb.spec_conflict].copy()
    grouped = x.groupby(GROUP, sort=False).price
    x["links"] = grouped.transform("size")
    x["min_price"] = grouped.transform("min")
    x["max_price"] = grouped.transform("max")
    x["spread_ratio"] = (x.max_price / x.min_price).round(2)
    x = x.loc[x.links.ge(2)].copy()
    x["review_status"] = "待核默认规格、优惠门槛及结算价"
    cols = [*GROUP, "links", "min_price", "max_price", "spread_ratio", "item_id",
            "price", "price_per_100ml", "shop_clean", "unit_name", "observations",
            "first_price", "source_file", "keyword", "collected_at", "review_status", "title"]
    return x[cols].sort_values(
        ["spread_ratio", *GROUP, "price", "item_id"], ascending=[False] + [True] * (len(GROUP) + 2)
    )


def main():
    tb = load_scope()
    TABLES.mkdir(exist_ok=True, parents=True)
    for name, build in [("mc_priceband_reconciliation", band_changes),
                        ("mc_price_threshold", sensitivity), ("mc_price_review", review_queue),
                        ("mc_form_sensitivity", form_sensitivity)]:
        result = build(tb)
        result.to_csv(TABLES / f"{name}.csv", index=False, encoding="utf-8-sig", lineterminator="\n")
        print(name, len(result))


if __name__ == "__main__":
    main()
