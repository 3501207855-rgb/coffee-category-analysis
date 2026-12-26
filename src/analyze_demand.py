# -*- coding: utf-8 -*-
"""淘宝付款文案的加权敏感性。

N 是首次列表文案显示的人数，加号表示截断，统计周期未知。
P 是链接多次展示的价格中位。P 和 N 并不对应同一笔交易。
P×N 只用来检查加大高价权重的影响，无法估计销售额或其下界。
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
    """链接重采样，或按首次命中的批次做两层重采样。区间仅作样本内敏感性描述。"""
    v = np.asarray(values, dtype=float)
    keep = np.isfinite(v)
    if weights is not None:
        w = np.asarray(weights, dtype=float)
        keep &= np.isfinite(w) & (w > 0)
    v = v[keep]
    w = np.asarray(weights, dtype=float)[keep] if weights is not None else None
    g = np.asarray(groups)[keep] if groups is not None else None
    point = (weighted_median(v, w) if w is not None else float(np.median(v))) if len(v) else np.nan
    if len(v) < 5 or (g is not None and len(np.unique(g)) < 2):
        return point, np.nan, np.nan, len(v)
    # 价格相同的链接按权重、批次打破并列，减少输入行序造成的模拟波动。
    order = np.lexsort((g if g is not None else v, w if w is not None else v, v))
    v = v[order]
    if w is not None:
        w = w[order]
    if g is not None:
        g = g[order]
    rng = np.random.default_rng(seed)
    if g is not None:
        uniq = np.unique(g)
        pools = {u: np.flatnonzero(g == u) for u in uniq}
    meds = []
    for _ in range(n_boot):
        if g is None:
            idx = rng.integers(0, len(v), size=len(v))
        else:
            pick = rng.choice(uniq, size=len(uniq), replace=True)
            chunks = []
            for u in pick:
                pool = pools[u]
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
                raise ValueError(f"付款文案解析与建库时不一致，共 {diff} 行")
    return tb


def load_scope():
    """读品类内商品表，按销量文案的两种口径补字段。"""
    scope = pd.read_csv(os.path.join(PROC, "mc_inscope.csv"), dtype={"item_id": str}, encoding="utf-8-sig")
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
        "口径": name, "定义": defn, "商品数": n, "首次批次数": d.wave.nunique(),
        "点估计(元)": round(float(p), 2) if p == p else None,
        "商品层CI95下": round(lo, 2) if lo == lo else None,
        "商品层CI95上": round(hi, 2) if hi == hi else None,
        "分层批次CI95下": round(lol, 2) if lol == lol else None,
        "分层批次CI95上": round(hil, 2) if hil == hil else None,
        "分层区间宽度": round(hil - lol, 2) if (lol == lol and hil == hil) else None,
        "说明": note,
    }


def build_demand_weighted(tb):
    """先拆覆盖与正权重筛选，再在相同链接上比较权重。"""
    known = tb[tb.pay_min.notna()]
    pos = known[known.pay_min.gt(0)].copy()
    pos["pxn"] = pos.price * pos.pay_min
    pos["doubled"] = pos.pay_min * np.where(pos.pay_censored.eq(1), 2, 1)
    no_plus = pos[pos.pay_censored.eq(0)]
    plus = pos[pos.pay_censored.eq(1)]
    return pd.DataFrame([
        _stat_row("全部链接", "每个链接等权", tb, note="基线供给结构"),
        _stat_row("有付款文案", "含 0 人付款，链接等权", known, note="观察覆盖差异"),
        _stat_row("正权重等权", "N > 0，链接等权", pos, note="以下两项的同样本对照"),
        _stat_row("按 N 加权", "N > 0，权重 N", pos, "pay_min", "付款文案的显示值，周期未知"),
        _stat_row("按 P×N 加权", "N > 0，权重 P×N", pos, "pxn", "高价权重压力测试"),
        _stat_row("不带加号", "N > 0 且无 +", no_plus, "pay_min", "子集改变"),
        _stat_row("带加号翻倍", "仅有 + 的权重乘 2", pos, "doubled", "假设情景，无上下界含义"),
        _stat_row("仅带加号", "仅保留带 + 的链接", plus, "pay_min", "子集改变"),
    ])


def build_priceband(tb):
    """每档分别报告链接、显示人数和 P×N 权重。"""
    rows = []
    sub = tb[tb["pay_min"].notna()].copy()
    total_n = float(sub["pay_min"].sum())
    total_pxn = float((sub["price"] * sub["pay_min"]).sum())
    for band in BANDS:
        s = tb[tb["price_band"] == band]
        c = sub[sub["price_band"] == band]
        count_n = float(c["pay_min"].sum()) if len(c) else 0.0
        pxn = float((c["price"] * c["pay_min"]).sum()) if len(c) else 0.0
        rows.append({
            "价格带": band,
            "商品数": int(len(s)),
            "商品数占比%": round(len(s) / len(tb) * 100, 2) if len(tb) else None,
            "有付款文案商品数": int(len(c)),
            "付款文案覆盖率%": round(len(c) / len(s) * 100, 2) if len(s) else None,
            "正权重链接数": int(c.pay_min.gt(0).sum()),
            "N合计": int(count_n),
            "N权重占比%": round(count_n / total_n * 100, 2) if total_n else None,
            "P×N合计": round(pxn, 2),
            "P×N权重占比%": round(pxn / total_pxn * 100, 2) if total_pxn else None,
        })
    df = pd.DataFrame(rows)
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
    """在正权重链接内剔除 P×N 头部，固定其余链接做等权对照。"""
    s = tb[tb.pay_min.gt(0) & tb.price.notna()].copy()
    s["pxn"] = s["price"] * s["pay_min"]
    s = s.sort_values(["pxn", "item_id"], ascending=[False, True]).reset_index(drop=True)
    tot_pxn = float(s["pxn"].sum())
    tot_n = float(s["pay_min"].sum())
    top = []
    for i, r in s.head(10).iterrows():
        top.append({
            "排名": i + 1, "item_id": r["item_id"], "品牌": r["brand"], "形态": r["form"],
            "标题": str(r["title"])[:36],
            "价格": round(float(r["price"]), 2),
            "N": int(r["pay_min"]),
            "P×N合计": round(float(r["pxn"]), 2),
            "P×N权重占比%": round(float(r["pxn"]) / tot_pxn * 100, 2),
            "N权重占比%": round(float(r["pay_min"]) / tot_n * 100, 2),
        })
    sens = []
    for k in [0, 1, 5, 20]:
        t = s.iloc[k:]
        med = weighted_median(t["price"].values, t["pxn"].values)
        sens.append({
            "情形": "去掉P×N权重前 %d 个商品" % k,
            "剩余商品数": int(len(t)),
            "P×N加权中位(元)": round(float(med), 2) if med == med else None,
            "与未加权中位差(元)": round(float(med) - float(t["price"].median()), 2) if med == med else None,
            "说明": "去掉头部商品后重算P×N加权中位",
        })
    if s.empty:
        return pd.DataFrame(top), pd.DataFrame(sens)
    n1 = max(1, int(len(s) * 0.01))
    sens.append({
        "情形": "汇总 · 头部集中度",
        "剩余商品数": int(len(s)),
        "P×N加权中位(元)": None,
        "与未加权中位差(元)": None,
        "说明": "Top10 商品占P×N权重 %.1f%%；前 %d 个占 %.1f%%" % (
            100 * float(s["pxn"].head(10).sum()) / tot_pxn, n1,
            100 * float(s["pxn"].head(n1).sum()) / tot_pxn),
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
