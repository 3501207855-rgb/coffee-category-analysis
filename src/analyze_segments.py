# -*- coding: utf-8 -*-
"""形态、首次命中词分段与七项探索性比较。

同一数据参与了选题、阈值和检验。BH 只调整这七个名义 p 值，
不解决选择偏差、链接依赖、关键词分层和单位价共享分子的情况。
"""
import os
import sys

import numpy as np
import pandas as pd
from scipy import stats

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SRC_DIR)
import analyze_demand as ad  # noqa: E402
import quality  # noqa: E402

ROOT = os.path.dirname(SRC_DIR)
TAB = os.path.join(ROOT, "output", "tables")
SEED = 20261214
PERM_N = 2000
DECIDED_FORMS = ["浓缩小包装", "即饮瓶罐装", "商用大包装"]

# 事先写在脚本里的假设族（写死在这里；注意不是独立预注册，见文件头说明）
DECLARED_HYPOTHESES = [
    ("H1", "三种形态展示价的秩分布差异", "Kruskal-Wallis", "形态", "价格"),
    ("H2", "三种形态每100ml展示价的秩分布差异", "Kruskal-Wallis", "形态", "每100ml"),
    ("H3", "正权重链接内 N 加权与等权中位价之差", "Permutation", "品类内淘宝", "价格"),
    ("H4", "浓缩小包装 vs 即饮瓶罐装 价格不同", "Mann-Whitney", "形态两两", "价格"),
    ("H5", "商用大包装 vs 即饮瓶罐装 价格不同", "Mann-Whitney", "形态两两", "价格"),
    ("H6", "商用大包装 vs 浓缩小包装 价格不同", "Mann-Whitney", "形态两两", "价格"),
    ("H7", "首次命中词低价组与高价组的每100ml展示价秩差异", "Mann-Whitney", "关键词分层", "每100ml"),
]


def bh_fdr(pvals):
    """Benjamini-Hochberg FDR 校正，返回与输入同序的 q 值。"""
    return stats.false_discovery_control(np.asarray(pvals, dtype=float), method="bh")


def _share(part, total):
    return round(part / total * 100, 2) if total else None


def build_form_segments(tb):
    """A. 形态分段主表：价格中枢、单位成本、品牌结构、需求权重。"""
    total_count_n = float(tb["pay_min"].fillna(0).sum())
    total_pxn = float((tb["price"].fillna(0) * tb["pay_min"].fillna(0)).sum())
    rows = []
    for form in DECIDED_FORMS + ["未判定"]:
        s = tb[tb["form"] == form]
        if len(s) == 0:
            continue
        prices = s["price"].astype(float).values
        p, lo, hi, n = ad.boot_median(prices)
        pl, lol, hil, _ = ad.boot_median(prices, groups=s["wave"].values)
        uc = s["price_per_100ml"].dropna().astype(float).values
        umed, ulo, uhi, un = ad.boot_median(uc)
        ug = s["price_per_100g"].dropna().astype(float).values
        gmed, glo, ghi, gn = ad.boot_median(ug)
        bc = s["brand"].value_counts()
        top = bc.head(3)
        brand_txt = "、".join("%s %d%%" % (b, round(100.0 * c / len(s))) for b, c in top.items())
        count_n = float(s["pay_min"].fillna(0).sum())
        pxn = float((s["price"].fillna(0) * s["pay_min"].fillna(0)).sum())
        rows.append({
            "商品形态": form, "商品数": int(len(s)),
            "商品数占比%": _share(len(s), len(tb)),
            "价格中位": round(p, 2), "CI95下": round(lo, 2), "CI95上": round(hi, 2),
            "分层批次CI95下": round(lol, 2), "分层批次CI95上": round(hil, 2),
            "每100ml可算样本": int(un),
            "每100ml中位": round(umed, 3) if un else None,
            "每100ml_CI95下": round(ulo, 2) if ulo == ulo else None,
            "每100ml_CI95上": round(uhi, 2) if uhi == uhi else None,
            "每100g可算样本": int(gn) if gn == gn else None,
            "每100g中位": round(gmed, 3) if gn else None,
            "N权重占比%": _share(count_n, total_count_n),
            "P×N权重占比%": _share(pxn, total_pxn),
            "TOP3品牌及占比": brand_txt,
            "每100ml覆盖率%": _share(un, len(s)),
            "口径": "形态互斥，每个链接计一次。N 为付款文案显示值",
        })
    return pd.DataFrame(rows)


def build_keyword_tiers(tb):
    """B. 关键词价格分层：哪些词带高价商品，哪些是低价入口。"""
    kw = (tb.groupby("keyword")
          .agg(n=("price", "size"), median=("price", "median"))
          .reset_index()
          .sort_values(["median", "keyword"]).reset_index(drop=True))
    q33 = float(kw["median"].quantile(1.0 / 3.0))
    q67 = float(kw["median"].quantile(2.0 / 3.0))

    def tier(m):
        if m <= q33:
            return "低价入口"
        if m <= q67:
            return "中价主流"
        return "高价带"

    kw["tier"] = kw["median"].map(tier)
    total_count_n = float(tb["pay_min"].fillna(0).sum())
    total_pxn = float((tb["price"].fillna(0) * tb["pay_min"].fillna(0)).sum())
    rows = []
    for t in ["低价入口", "中价主流", "高价带"]:
        words = kw.loc[kw["tier"] == t, "keyword"].tolist()
        ids = set(tb.loc[tb["keyword"].isin(words), "item_id"].astype(str))
        s = tb[tb["item_id"].astype(str).isin(ids)]
        prices = s["price"].astype(float).values
        p, lo, hi, n = ad.boot_median(prices)
        count_n = float(s["pay_min"].fillna(0).sum())
        pxn = float((s["price"].fillna(0) * s["pay_min"].fillna(0)).sum())
        med_list = kw.loc[kw["tier"] == t].sort_values(["median", "keyword"])
        rows.append({
            "分段": t, "词数": len(words),
            "词中位价阈值": "≤%.2f" % q33 if t == "低价入口"
                          else ("%.2f~%.2f" % (q33, q67) if t == "中价主流"
                                else ">%.2f" % q67),
            "去重商品数": int(len(s)),
            "段内价格中位": round(p, 2), "CI95下": round(lo, 2), "CI95上": round(hi, 2),
            "N权重占比%": _share(count_n, total_count_n),
            "P×N权重占比%": _share(pxn, total_pxn),
            "词中位价最低3个": "、".join("%s(%.2f)" % (k, v) for k, v in
                                       med_list.head(3)[["keyword", "median"]].values),
            "词中位价最高3个": "、".join("%s(%.2f)" % (k, v) for k, v in
                                       med_list.tail(3)[["keyword", "median"]].values),
            "词列表": "、".join(words),
            "说明": "每个链接仅归入首次命中的词，三组互斥",
        })
    return pd.DataFrame(rows), kw, q33, q67


def build_clusters(tb):
    """C. 关键词价格画像的 KMeans 聚类 + k 敏感性。"""
    from sklearn.cluster import KMeans
    from sklearn.preprocessing import StandardScaler

    kw = (tb.groupby("keyword")
          .agg(n=("price", "size"), median=("price", "median"))
          .reset_index())
    band_share = (pd.crosstab(tb["keyword"], tb["price_band"], normalize="index")
                  .reindex(columns=ad.BANDS, fill_value=0.0))
    feats = kw.merge(band_share.reset_index(), on="keyword", how="left")
    cols = ["median", "n"] + list(ad.BANDS)
    X = feats[cols].astype(float).copy()
    X["median"] = np.log1p(X["median"])
    X["n"] = np.log1p(X["n"])
    Xs = StandardScaler().fit_transform(X.values)
    sens_rows = []
    best = None
    for k in range(2, 7):
        if len(feats) <= k:
            break
        km = KMeans(n_clusters=k, random_state=SEED, n_init=10).fit(Xs)
        labels = km.labels_
        sil = float(silhouette_score_safe(Xs, labels))
        sizes = pd.Series(labels).value_counts().sort_index().tolist()
        meds = [round(float(feats.loc[labels == i, "median"].median()), 2) for i in range(k)]
        sens_rows.append({"k": k, "轮廓系数": round(sil, 4),
                          "各簇词数": "/".join(str(x) for x in sizes),
                          "各簇词中位价": "/".join(str(x) for x in meds)})
        if best is None or sil > best[1] + 1e-9:
            best = (k, sil, labels)
    k_best, sil_best, labels = best
    feats["cluster"] = labels
    total_count_n = float(tb["pay_min"].fillna(0).sum())
    total_pxn = float((tb["price"].fillna(0) * tb["pay_min"].fillna(0)).sum())
    rows = []
    for c in sorted(set(labels)):
        words = feats.loc[feats["cluster"] == c, "keyword"].tolist()
        ids = set(tb.loc[tb["keyword"].isin(words), "item_id"].astype(str))
        s = tb[tb["item_id"].astype(str).isin(ids)]
        p, lo, hi, n = ad.boot_median(s["price"].astype(float).values)
        count_n = float(s["pay_min"].fillna(0).sum())
        pxn = float((s["price"].fillna(0) * s["pay_min"].fillna(0)).sum())
        rows.append({
            "聚类": "C%d" % (c + 1), "k": k_best, "轮廓系数": round(sil_best, 4),
            "词数": len(words), "去重商品数": int(len(s)),
            "簇内价格中位": round(p, 2), "CI95下": round(lo, 2), "CI95上": round(hi, 2),
            "N权重占比%": _share(count_n, total_count_n),
            "P×N权重占比%": _share(pxn, total_pxn),
            "词列表": "、".join(words),
            "说明": "数据驱动聚类，探索性；词内样本量小的词只作线索",
        })
    sens = pd.DataFrame(sens_rows)
    return pd.DataFrame(rows), sens, feats


def silhouette_score_safe(X, labels):
    from sklearn.metrics import silhouette_score
    if len(set(labels)) < 2 or len(set(labels)) >= len(X):
        return float("nan")
    return silhouette_score(X, labels)


def adjust_family(rows):
    """固定七个位置。不可计算项按 1 参与调整，结果保留缺失，不报通过。"""
    df = pd.DataFrame(rows)
    adjusted = bh_fdr(df["p值"].fillna(1.0))
    df["FDR_q值"] = np.where(df["p值"].isna(), np.nan, adjusted)
    df["判定"] = np.select([df["p值"].isna(), df["FDR_q值"].lt(0.05)],
                           ["不可计算", "通过FDR"], default="未通过FDR")
    return df


def build_tests(tb, kw):
    """保留所有比较、组人数和原始精度。显著性仅作为探索记录。"""
    rows = []
    for hid, name, method, _, metric in DECLARED_HYPOTHESES:
        entry = {"假设": hid, "内容": name, "检验": method, "样本量": 0, "统计量": np.nan,
                 "p值": np.nan, "效应量": "—", "效应量值": np.nan, "说明": "任一组少于 5 个链接"}
        rows.append(entry)
        if hid == "H3":
            sub = tb[tb.pay_min.gt(0) & tb.price.notna()].sort_values("item_id")
            entry["样本量"] = len(sub)
            if len(sub) < 5:
                continue
            v = sub.price.to_numpy(dtype=float)
            w = sub.pay_min.to_numpy(dtype=float)
            base = np.median(v)
            delta = ad.weighted_median(v, w) - base
            rng = np.random.default_rng(SEED)
            exceed = sum(abs(ad.weighted_median(v, rng.permutation(w)) - base) >= abs(delta)
                         for _ in range(PERM_N))
            entry.update({"统计量": delta, "p值": (exceed + 1) / (PERM_N + 1),
                          "效应量": f"中位差={delta:.2f} 元", "效应量值": delta,
                          "说明": f"正权重同样本，假设可交换，置换 {PERM_N} 次"})
            continue
        if hid == "H7":
            tiers = kw.set_index("keyword")["tier"]
            labels = tb.keyword.map(tiers)
            groups = [tb.loc[labels.eq(t), "price_per_100ml"].dropna().to_numpy()
                      for t in ["低价入口", "高价带"]]
        else:
            forms = {"H4": (0, 1), "H5": (2, 1), "H6": (2, 0)}.get(hid, (0, 1, 2))
            col = "price" if metric == "价格" else "price_per_100ml"
            groups = [tb.loc[tb.form.eq(DECIDED_FORMS[i]), col].dropna().to_numpy() for i in forms]
        n = sum(map(len, groups))
        entry["样本量"] = n
        if min(map(len, groups)) < 5:
            continue
        sizes = "/".join(str(len(x)) for x in groups)
        if method == "Kruskal-Wallis":
            if np.unique(np.concatenate(groups)).size == 1:
                entry["说明"] = "所有观测值相同，秩无变异"
                continue
            stat, p = stats.kruskal(*groups)
            effect = stat / (n - 1)
            label = f"秩ε²={effect:.4f}"
            note = f"浓缩/即饮/商用 n={sizes}，H/(n−1)"
        else:
            stat, p = stats.mannwhitneyu(*groups, alternative="two-sided")
            effect = 2 * stat / (len(groups[0]) * len(groups[1])) - 1
            label = f"秩二列相关 r={effect:.4f}"
            note = f"按标题顺序 n={sizes}"
            if hid == "H7":
                note = f"首次命中词低/高组 n={sizes}。同样本分层，价格参与分子"
        entry.update({"统计量": stat, "p值": p, "效应量": label, "效应量值": effect, "说明": note})
    return adjust_family(rows)


def main():
    os.makedirs(TAB, exist_ok=True)
    tb = ad.load_scope()
    forms = build_form_segments(tb)
    tiers, kw, q33, q67 = build_keyword_tiers(tb)
    clusters, sens, feats = build_clusters(tb)
    tests = build_tests(tb, kw)

    forms.to_csv(os.path.join(TAB, "mc_segment_form.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    tiers.to_csv(os.path.join(TAB, "mc_segment_keyword_tiers.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    clusters.to_csv(os.path.join(TAB, "mc_keyword_clusters.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    sens.to_csv(os.path.join(TAB, "mc_keyword_cluster_sensitivity.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    tests.to_csv(os.path.join(TAB, "mc_segment_tests.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")

    print("== 形态分段 ==")
    print(forms[["商品形态", "商品数", "价格中位", "CI95下", "CI95上", "每100ml中位",
                 "N权重占比%", "P×N权重占比%"]].to_string(index=False))
    print("== 关键词分层 ==")
    print(tiers[["分段", "词数", "去重商品数", "段内价格中位", "N权重占比%", "P×N权重占比%"]].to_string(index=False))
    print("== 七项探索性比较 ==")
    print(tests[["假设", "检验", "样本量", "统计量", "p值", "FDR_q值", "效应量", "判定"]].to_string(index=False))
    print("== k 敏感性 ==")
    print(sens.to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
