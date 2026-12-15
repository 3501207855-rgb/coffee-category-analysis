# -*- coding: utf-8 -*-
"""需求侧口径：把「铺了多少货」和「钱花在哪里」分开算。

为什么要有这个脚本
------------------
此前的结论全部是供给侧：893 个商品的价格分布说明商家铺了多少货，
不能说明钱花在哪里。列表页其实还给了销量文案，但它有两种，必须分开解析：

  「N+人付款」= 付款件数（成交侧信号）
  「N+人看过」= 浏览件数（曝光侧信号）

看过是流量、付款才是成交，混用会把曝光当需求。所以这里把两者分开，
只用付款做需求权重。

三套口径并排报告
----------------
  商品数占比 = 有多少个商品落在该价格带（供给侧）
  件数占比   = 付款件数下界的占比（需求件，粗权重）
  金额占比   = 价格 × 付款件数下界 的占比（需求金额的下界）

口径警告（引用本表任何结论时必须一起写上）
--------------------------------------------
1. 销量文案是「商品上线至今累计」付款数，不是采样窗口内的成交。
   基线数据只覆盖 2026-12-14 的一个 64 分钟窗口，所以这是存量成交，不是当日成交。
2. 带 + 的值是下界（「3000+人付款」= 至少 3000）。截断恰好发生在高销量商品上，
   件数权重被系统性压缩，因此加权中枢是保守估计（偏向下界方向）。
3. 覆盖率不是 100%，缺失是否与价格/形态相关先查 mc_sales_coverage.csv；
   缺失机制未知时不能把加权结果说成「全品类」。
4. 不能用来判断品牌强弱、市场份额、销量排名，也不能当成交额真值。
"""

import os
import sys

import numpy as np
import pandas as pd

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SRC_DIR)
import config  # noqa: E402  数据截止时间切片
import quality  # noqa: E402

ROOT = os.path.dirname(SRC_DIR)
PROC = os.path.join(ROOT, "data", "processed")
TAB = os.path.join(ROOT, "output", "tables")

BOOT_N = 2000
BOOT_SEED = 20261214
BANDS = ["0-10元", "10-20元", "20-30元", "30-50元", "50-100元", "100元以上"]


def weighted_median(values, weights):
    """加权中位数：权重和的一半落在哪一档价格。"""
    v = np.asarray(values, dtype=float)
    w = np.asarray(weights, dtype=float)
    keep = (v == v) & (w == w) & (w > 0)
    v, w = v[keep], w[keep]
    if len(v) == 0:
        return float("nan")
    order = np.argsort(v, kind="mergesort")
    v, w = v[order], w[order]
    cum = np.cumsum(w)
    if cum[-1] <= 0:
        return float("nan")
    idx = int(np.searchsorted(cum, 0.5 * cum[-1], side="left"))
    return float(v[min(idx, len(v) - 1)])


def boot_median(values, weights=None, groups=None, n_boot=BOOT_N, seed=BOOT_SEED):
    """中位数的 bootstrap 区间。

    groups 非空时用分层（cluster）bootstrap：先有放回地重采样批次，
    再在每个被抽中的批次内重采样商品。基线的 15 个批次是同一次 session 内
    64 分钟的重复，不是彼此独立的样本；只在商品层重采样会把区间算窄。
    """
    v = np.asarray(values, dtype=float)
    keep = v == v
    v = v[keep]
    w = np.asarray(weights, dtype=float)[keep] if weights is not None else None
    g = np.asarray(groups)[keep] if groups is not None else None
    if len(v) < 5:
        return float("nan"), float("nan"), float("nan"), len(v)
    # 先排序再重采样：区间只取决于数值集合，与数据行序无关（与 analyze_quality 同口径）
    order = np.argsort(v, kind="mergesort")
    v = v[order]
    if w is not None:
        w = w[order]
    if g is not None:
        g = g[order]
    point = float(np.median(v)) if w is None else weighted_median(v, w)
    rng = np.random.default_rng(seed)
    meds = []
    for _ in range(n_boot):
        if g is None:
            idx = rng.integers(0, len(v), size=len(v))
        else:
            uniq = np.unique(g)
            pick = rng.choice(uniq, size=len(uniq), replace=True)
            chunks = []
            for u in pick:
                pool = np.where(g == u)[0]
                chunks.append(rng.choice(pool, size=len(pool), replace=True))
            idx = np.concatenate(chunks)
        if w is None:
            meds.append(float(np.median(v[idx])))
        else:
            m = weighted_median(v[idx], w[idx])
            if m == m:
                meds.append(m)
    if not meds:
        return float("nan"), float("nan"), float("nan"), len(v)
    meds = np.asarray(meds, dtype=float)
    return point, float(np.quantile(meds, 0.025)), float(np.quantile(meds, 0.975)), len(v)


def enrich_scope(scope):
    """把品类内商品表补成分析口径（需求侧字段 + 商品形态）。

    与 load_scope 分开的原因：留一法稳健性检查要在「去掉某个批次」之后
    重新聚合商品层，聚合结果是一个内存里的表而不是落盘文件，
    所以补字段这一步必须能接受外部传入的表。
    """
    tb = scope[(scope["platform"] == "taobao") & (scope["in_scope"] == 1)].copy()
    tb["price"] = pd.to_numeric(tb["price"], errors="coerce")
    detail = tb["sales"].map(quality.parse_sales_detail)
    tb["sales_kind"] = [d[0] for d in detail]
    tb["pay_min"] = [d[1] if d[0] == "付款" else None for d in detail]
    tb["pay_censored"] = [d[2] if d[0] == "付款" else None for d in detail]
    tb["view_min"] = [d[1] if d[0] == "看过" else None for d in detail]
    tb["form"] = [quality.product_form(r["title"], r.get("unit_name"),
                                        r.get("spec_value"), r.get("spec_unit"))
                  for _, r in tb.iterrows()]
    if "pay_min" in scope.columns:
        stored = scope[(scope["platform"] == "taobao") & (scope["in_scope"] == 1)]
        recomputed = tb["pay_min"].reset_index(drop=True)
        base = stored["pay_min"].reset_index(drop=True) if "pay_min" in stored else None
        if base is not None:
            diff = int(((base.fillna(-1) != recomputed.fillna(-1))).sum())
            if diff:
                print("[警告] 存量 pay_min 与本次解析不一致:", diff, "行")
    return tb


def load_scope():
    """读品类内商品表，按销量文案的两种口径补字段。"""
    scope = pd.read_csv(os.path.join(PROC, "mc_inscope.csv"), encoding="utf-8-sig")
    scope = config.slice_by_cutoff(scope)
    return enrich_scope(scope)


def _stat_row(name, defn, df, weight_col=None, note=""):
    d = df[df["price"].notna()].copy()
    if weight_col is not None:
        d = d[d[weight_col].notna() & (d[weight_col] > 0)]
    vals = d["price"].astype(float).values
    w = d[weight_col].astype(float).values if weight_col else None
    g = d["wave"].values
    p, lo, hi, n = boot_median(vals, weights=w, groups=None)
    pl, lol, hil, _ = boot_median(vals, weights=w, groups=g)
    return {
        "口径": name, "定义": defn, "商品数": int(len(d)),
        "点估计(元)": round(float(p), 2) if p == p else None,
        "商品层CI95下": round(lo, 2) if lo == lo else None,
        "商品层CI95上": round(hi, 2) if hi == hi else None,
        "分层批次CI95下": round(lol, 2) if lol == lol else None,
        "分层批次CI95上": round(hil, 2) if hil == hil else None,
        "分层区间宽度": round(hil - lol, 2) if (lol == lol and hil == hil) else None,
        "说明": note,
    }


def build_demand_weighted(tb):
    """供给侧 vs 需求侧：中枢对比表。"""
    rows = []
    rows.append(_stat_row("未加权 · 全部品类内商品", "商品数分布（供给侧）", tb,
                           None, "此前 README 的 20.1 元就是这个数"))
    sub = tb[tb["pay_min"].notna()]
    rows.append(_stat_row("未加权 · 仅有付款文案的商品", "同一子集的商品数分布", sub,
                           None, "与下面三行同子集，可直接比"))
    rows.append(_stat_row("件数加权 · 付款件数下界", "按付款件数下界加权", sub, "pay_min",
                           "需求侧；截断压缩权重，是保守估计"))
    gm = sub.copy()
    gm["gmv_lower"] = gm["price"] * gm["pay_min"]
    rows.append(_stat_row("金额加权 · 价格×付款件数下界", "按金额下界加权", gm, "gmv_lower",
                           "最接近「钱花在哪」，仍是下界"))
    exact = sub[sub["pay_censored"] == 0]
    rows.append(_stat_row("件数加权 · 仅精确值文案", "只保留没有 + 的文案", exact, "pay_min",
                           "去掉截断影响后的稳健性"))
    x2 = sub.copy()
    x2["pay_min_x2"] = x2["pay_min"] * np.where(x2["pay_censored"] == 1, 2, 1)
    rows.append(_stat_row("件数加权 · 截断值按 2× 假设", "只把带 + 的截断值翻倍", x2, "pay_min_x2",
                           "敏感性：截断方向的上界"))
    cens = sub[sub["pay_censored"] == 1]
    rows.append(_stat_row("件数加权 · 仅带 + 的截断商品", "只保留截断文案", cens, "pay_min",
                           "截断集中在高销量商品，单独看它们"))
    exact0 = exact[exact["pay_min"] > 0]
    rows.append(_stat_row("件数加权 · 仅精确值且有成交", "去掉 0 人付款", exact0, "pay_min",
                           "稳健性"))
    return pd.DataFrame(rows)


def build_priceband(tb):
    """价格带 × 三套口径：铺了多少货 vs 卖了多少件 vs 钱花在哪里。"""
    rows = []
    sub = tb[tb["pay_min"].notna()].copy()
    total_units = float(sub["pay_min"].sum())
    total_gmv = float((sub["price"] * sub["pay_min"]).sum())
    for band in BANDS:
        s = tb[tb["price_band"] == band]
        c = sub[sub["price_band"] == band]
        units = float(c["pay_min"].sum()) if len(c) else 0.0
        gmv = float((c["price"] * c["pay_min"]).sum()) if len(c) else 0.0
        rows.append({
            "价格带": band,
            "商品数": int(len(s)),
            "商品数占比%": round(len(s) / len(tb) * 100, 2) if len(tb) else None,
            "有付款文案商品数": int(len(c)),
            "付款文案覆盖率%": round(len(c) / len(s) * 100, 2) if len(s) else None,
            "付款件数下界": int(units),
            "件数占比%": round(units / total_units * 100, 2) if total_units else None,
            "金额下界(元)": round(gmv, 2),
            "金额占比%": round(gmv / total_gmv * 100, 2) if total_gmv else None,
        })
    df = pd.DataFrame(rows)
    df.attrs["denominator"] = "件数与金额口径的分母 = 仅有付款文案的 %d 个商品" % len(sub)
    return df


def build_coverage(tb):
    """覆盖率检查：没有销量文案的商品，是不是集中在某个价格带或形态上。"""
    rows = []
    for dim, key in [("价格带", "price_band"), ("商品形态", "form")]:
        for val, s in tb.groupby(key):
            c = s[s["pay_min"].notna()]
            rows.append({
                "分层维度": dim, "分组": val, "商品数": int(len(s)),
                "有付款文案": int(len(c)),
                "覆盖率%": round(len(c) / len(s) * 100, 2) if len(s) else None,
                "仅看过文案": int((s["sales_kind"] == "看过").sum()),
                "无文案": int((s["sales_kind"] == "").sum()),
                "组内价格中位": round(float(s["price"].median()), 2) if s["price"].notna().any() else None,
                "组内有文案子集价格中位": round(float(c["price"].median()), 2) if len(c) else None,
            })
    return pd.DataFrame(rows)


def build_concentration(tb):
    """头部集中度：需求侧中枢是不是被少数爆款撑起来的。

    金额下界 = 价格 × 付款件数下界。少数大爆款可能把金额重心整个拉高，
    所以必须同时报「去掉头部若干个商品后」的中枢：方向稳不稳、幅度靠不靠头部。
    """
    s = tb[tb["pay_min"].notna() & tb["price"].notna()].copy()
    s["gmv_lower"] = s["price"] * s["pay_min"]
    s = s.sort_values("gmv_lower", ascending=False).reset_index(drop=True)
    tot_gmv = float(s["gmv_lower"].sum())
    tot_units = float(s["pay_min"].sum())
    top = []
    for i, r in s.head(10).iterrows():
        top.append({
            "排名": i + 1, "品牌": r["brand"], "形态": r["form"],
            "标题": str(r["title"])[:36],
            "价格": round(float(r["price"]), 2),
            "付款件数下界": int(r["pay_min"]),
            "金额下界(元)": round(float(r["gmv_lower"]), 2),
            "金额占比%": round(float(r["gmv_lower"]) / tot_gmv * 100, 2),
            "件数占比%": round(float(r["pay_min"]) / tot_units * 100, 2),
        })
    sens = []
    for k in [0, 1, 5, 20]:
        t = s.iloc[k:]
        med = weighted_median(t["price"].values, t["gmv_lower"].values)
        sens.append({
            "情形": "去掉金额下界前 %d 个商品" % k,
            "剩余商品数": int(len(t)),
            "金额加权中位(元)": round(float(med), 2) if med == med else None,
            "与未加权中位差(元)": round(float(med) - float(t["price"].median()), 2) if med == med else None,
            "说明": "去掉头部商品后重算金额加权中位",
        })
    n1 = max(1, int(len(s) * 0.01))
    sens.append({
        "情形": "汇总 · 头部集中度",
        "剩余商品数": int(len(s)),
        "金额加权中位(元)": None,
        "与未加权中位差(元)": None,
        "说明": "Top10 商品占金额下界 %.1f%%；Top1%%（%d 个）占 %.1f%%" % (
            100 * float(s["gmv_lower"].head(10).sum()) / tot_gmv, n1,
            100 * float(s["gmv_lower"].head(n1).sum()) / tot_gmv),
    })
    return pd.DataFrame(top), pd.DataFrame(sens)


def main():
    os.makedirs(TAB, exist_ok=True)
    tb = load_scope()
    w = build_demand_weighted(tb)
    pb = build_priceband(tb)
    cv = build_coverage(tb)
    w.to_csv(os.path.join(TAB, "mc_demand_weighted.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    pb.to_csv(os.path.join(TAB, "mc_priceband_supply_vs_demand.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    cv.to_csv(os.path.join(TAB, "mc_sales_coverage.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    top, hs = build_concentration(tb)
    top.to_csv(os.path.join(TAB, "mc_demand_top.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    hs.to_csv(os.path.join(TAB, "mc_demand_head_sensitivity.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    print("品类内淘宝商品:", len(tb))
    print("付款文案:", int((tb["sales_kind"] == "付款").sum()),
          "| 看过文案:", int((tb["sales_kind"] == "看过").sum()),
          "| 无文案:", int((tb["sales_kind"] == "").sum()))
    print(w[["口径", "商品数", "点估计(元)", "商品层CI95下", "商品层CI95上",
             "分层批次CI95下", "分层批次CI95上"]].to_string(index=False))
    print(pb.to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
