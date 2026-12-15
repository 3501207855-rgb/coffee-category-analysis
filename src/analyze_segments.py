# -*- coding: utf-8 -*-
"""子市场分段：把「咖啡液价格中枢 20.1 元」拆成几个真实存在的子市场。

背景：48 个淘宝搜索词的价格中位从 5.48 元（咖啡液 30ml）到 78.16 元（咖啡液 1kg桶装），
相差 14 倍。一个总中位数是把几个定价体制完全不同的子市场揉在一起的结果，
它既不是典型商品的价，也不是典型成交的价。

三个分段维度
------------
A 商品形态（互斥、商品级）：浓缩小包装 / 即饮瓶罐装 / 商用大包装 / 未判定
  —— 唯一能把「价格中枢 + 单位成本 + 品牌结构」讲清楚的维度
B 关键词价格分层（检索视角、词级）：哪些搜索词把高价商品带出来，哪些是低价入口
  —— 商品跨词重复（893 个品类内商品里 326 个出现在多个词下），段计数不可相加
C 数据驱动的关键词聚类（词级）：对每个词的价格画像做 KMeans，k 的敏感性一并报告

事先写在脚本里的假设与多重比较
------------------------------
DECLARED_HYPOTHESES 是写死在脚本里的假设族。
族内用 Benjamini-Hochberg 做 FDR 校正，并报效应量（不只报区间是否重叠）。
其余一切分析都是探索性的，不写成结论。

关于措辞（评审 M3）
------------------
这里不能叫「预注册」。这些假设是在数据采集与分析之后才确定并写进脚本的，
因此不构成独立预注册（pre-registration）。变量名也从 PRE_REGISTERED 改为
DECLARED_HYPOTHESES，避免文档与代码给出比实际更强的保证。
BH-FDR 只控制这一族之内的假阳性比例，不能消除事后选择偏差：
选哪几个假设、怎么定义形态、怎么分层，本身仍是在看过数据之后决定的。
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
    ("H1", "三个判定形态之间的价格中枢不同", "Kruskal-Wallis", "形态", "价格"),
    ("H2", "三个判定形态之间的每100ml单位成本不同", "Kruskal-Wallis", "形态", "每100ml"),
    ("H3", "件数加权中枢与未加权中枢不同", "Permutation", "品类内淘宝", "价格"),
    ("H4", "浓缩小包装 vs 即饮瓶罐装 价格不同", "Mann-Whitney", "形态两两", "价格"),
    ("H5", "商用大包装 vs 即饮瓶罐装 价格不同", "Mann-Whitney", "形态两两", "价格"),
    ("H6", "商用大包装 vs 浓缩小包装 价格不同", "Mann-Whitney", "形态两两", "价格"),
    ("H7", "低价入口词与高价带词带出的商品，每100ml单位成本不同", "Mann-Whitney", "关键词分层", "每100ml"),
]


def bh_fdr(pvals):
    """Benjamini-Hochberg FDR 校正，返回与输入同序的 q 值。"""
    p = np.asarray(pvals, dtype=float)
    n = len(p)
    order = np.argsort(p)
    ranked = p[order]
    q = ranked * n / (np.arange(n) + 1)
    q = np.minimum.accumulate(q[::-1])[::-1]
    out = np.empty(n, dtype=float)
    out[order] = np.clip(q, 0, 1)
    return out


def _share(part, total):
    return round(part / total * 100, 2) if total else None


def build_form_segments(tb):
    """A. 形态分段主表：价格中枢、单位成本、品牌结构、需求权重。"""
    total_units = float(tb["pay_min"].fillna(0).sum())
    total_gmv = float((tb["price"].fillna(0) * tb["pay_min"].fillna(0)).sum())
    rows = []
    for form in DECIDED_FORMS + ["未判定"]:
        s = tb[tb["form"] == form]
        if len(s) == 0:
            continue
        prices = s["price"].astype(float).values
        p, lo, hi, n = ad.boot_median(prices)
        pl, lol, hil, _ = ad.boot_median(prices, groups=s["wave"].values)
        uc = s["price_per_100ml"].dropna().astype(float).values
        if len(uc) >= 5:
            umed, ulo, uhi, un = ad.boot_median(uc)
        else:
            umed = ulo = uhi = un = float("nan")
        ug = s["price_per_100g"].dropna().astype(float).values
        if len(ug) >= 5:
            gmed, glo, ghi, gn = ad.boot_median(ug)
        else:
            gmed = glo = ghi = gn = float("nan")
        bc = s["brand"].value_counts()
        top = bc.head(3)
        brand_txt = "、".join("%s %d%%" % (b, round(100.0 * c / len(s))) for b, c in top.items())
        units = float(s["pay_min"].fillna(0).sum())
        gmv = float((s["price"].fillna(0) * s["pay_min"].fillna(0)).sum())
        rows.append({
            "商品形态": form, "商品数": int(len(s)),
            "商品数占比%": _share(len(s), len(tb)),
            "价格中位": round(p, 2), "CI95下": round(lo, 2), "CI95上": round(hi, 2),
            "分层批次CI95下": round(lol, 2), "分层批次CI95上": round(hil, 2),
            "每100ml可算样本": int(un),
            "每100ml中位": round(umed, 2) if un == un else None,
            "每100ml_CI95下": round(ulo, 2) if ulo == ulo else None,
            "每100ml_CI95上": round(uhi, 2) if uhi == uhi else None,
            "每100g可算样本": int(gn) if gn == gn else None,
            "每100g中位": round(gmed, 2) if gmed == gmed else None,
            "付款件数下界占比%": _share(units, total_units),
            "金额下界占比%": _share(gmv, total_gmv),
            "TOP3品牌及占比": brand_txt,
            "可信等级": "结论" if len(s) >= 30 else "线索",
            "口径": "形态互斥、商品级；件数与金额为付款下界口径",
        })
    return pd.DataFrame(rows)


def build_keyword_tiers(tb):
    """B. 关键词价格分层：哪些词带高价商品，哪些是低价入口。"""
    kw = (tb.groupby("keyword")
          .agg(n=("price", "size"), median=("price", "median"))
          .reset_index()
          .sort_values("median").reset_index(drop=True))
    q33 = float(kw["median"].quantile(1.0 / 3.0))
    q67 = float(kw["median"].quantile(2.0 / 3.0))

    def tier(m):
        if m <= q33:
            return "低价入口"
        if m <= q67:
            return "中价主流"
        return "高价带"

    kw["tier"] = kw["median"].map(tier)
    total_units = float(tb["pay_min"].fillna(0).sum())
    total_gmv = float((tb["price"].fillna(0) * tb["pay_min"].fillna(0)).sum())
    rows = []
    for t in ["低价入口", "中价主流", "高价带"]:
        words = kw.loc[kw["tier"] == t, "keyword"].tolist()
        ids = set(tb.loc[tb["keyword"].isin(words), "item_id"].astype(str))
        s = tb[tb["item_id"].astype(str).isin(ids)]
        prices = s["price"].astype(float).values
        p, lo, hi, n = ad.boot_median(prices)
        units = float(s["pay_min"].fillna(0).sum())
        gmv = float((s["price"].fillna(0) * s["pay_min"].fillna(0)).sum())
        med_list = kw.loc[kw["tier"] == t].sort_values("median")
        rows.append({
            "分段": t, "词数": len(words),
            "词中位价阈值": "≤%.2f" % q33 if t == "低价入口"
                          else ("%.2f~%.2f" % (q33, q67) if t == "中价主流"
                                else ">%.2f" % q67),
            "去重商品数": int(len(s)),
            "段内价格中位": round(p, 2), "CI95下": round(lo, 2), "CI95上": round(hi, 2),
            "付款件数下界占比%": _share(units, total_units),
            "金额下界占比%": _share(gmv, total_gmv),
            "词中位价最低3个": "、".join("%s(%.2f)" % (k, v) for k, v in
                                       med_list.head(3)[["keyword", "median"]].values),
            "词中位价最高3个": "、".join("%s(%.2f)" % (k, v) for k, v in
                                       med_list.tail(3)[["keyword", "median"]].values),
            "词列表": "、".join(words),
            "说明": "商品跨词重复，段内按去重商品计；各段商品数不可相加",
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
    total_units = float(tb["pay_min"].fillna(0).sum())
    total_gmv = float((tb["price"].fillna(0) * tb["pay_min"].fillna(0)).sum())
    rows = []
    for c in sorted(set(labels)):
        words = feats.loc[feats["cluster"] == c, "keyword"].tolist()
        ids = set(tb.loc[tb["keyword"].isin(words), "item_id"].astype(str))
        s = tb[tb["item_id"].astype(str).isin(ids)]
        p, lo, hi, n = ad.boot_median(s["price"].astype(float).values)
        units = float(s["pay_min"].fillna(0).sum())
        gmv = float((s["price"].fillna(0) * s["pay_min"].fillna(0)).sum())
        rows.append({
            "聚类": "C%d" % (c + 1), "k": k_best, "轮廓系数": round(sil_best, 4),
            "词数": len(words), "去重商品数": int(len(s)),
            "簇内价格中位": round(p, 2), "CI95下": round(lo, 2), "CI95上": round(hi, 2),
            "付款件数下界占比%": _share(units, total_units),
            "金额下界占比%": _share(gmv, total_gmv),
            "词列表": "、".join(words),
            "说明": "数据驱动聚类，探索性；词内样本量小的词只作线索",
        })
    sens = pd.DataFrame(sens_rows)
    return pd.DataFrame(rows), sens, feats


def silhouette_score_safe(X, labels):
    try:
        from sklearn.metrics import silhouette_score
        if len(set(labels)) < 2:
            return float("nan")
        return silhouette_score(X, labels)
    except Exception:
        return float("nan")


def build_tests(tb, kw):
    """事先写在脚本里的假设族 + BH-FDR 校正 + 效应量。"""
    rows = []
    decided = tb[tb["form"].isin(DECIDED_FORMS)]

    groups = [g["price"].dropna().values for _, g in decided.groupby("form")]
    h, p1 = stats.kruskal(*groups)
    k = len(groups)
    n = sum(len(x) for x in groups)
    eps2 = (h - k + 1) / (n - k)
    rows.append({"假设": "H1", "内容": DECLARED_HYPOTHESES[0][1], "检验": "Kruskal-Wallis",
                 "样本量": n, "统计量": round(float(h), 3), "p值": float(p1),
                 "效应量": "epsilon²=%.3f" % eps2,
                 "效应量值": round(float(eps2), 4),
                 "说明": "含三个判定形态，不含未判定"})

    g2 = [g["price_per_100ml"].dropna().values for _, g in decided.groupby("form")]
    g2 = [x for x in g2 if len(x) >= 3]
    if len(g2) >= 2:
        h2, p2 = stats.kruskal(*g2)
        n2 = sum(len(x) for x in g2)
        eps2_2 = (h2 - len(g2) + 1) / (n2 - len(g2))
        rows.append({"假设": "H2", "内容": DECLARED_HYPOTHESES[1][1], "检验": "Kruskal-Wallis",
                     "样本量": n2, "统计量": round(float(h2), 3), "p值": float(p2),
                     "效应量": "epsilon²=%.3f" % eps2_2,
                     "效应量值": round(float(eps2_2), 4),
                     "说明": "仅可算整件量的商品"})

    sub = tb[tb["pay_min"].notna() & tb["price"].notna()].copy()
    obs = ad.weighted_median(sub["price"].values, sub["pay_min"].values) - float(sub["price"].median())
    rng = np.random.default_rng(SEED)
    w = sub["pay_min"].values.copy()
    perm_vals = np.empty(PERM_N)
    for i in range(PERM_N):
        rng.shuffle(w)
        perm_vals[i] = abs(ad.weighted_median(sub["price"].values, w) - float(sub["price"].median()))
    p3 = float((np.sum(perm_vals >= abs(obs)) + 1) / (PERM_N + 1))
    rows.append({"假设": "H3", "内容": DECLARED_HYPOTHESES[2][1], "检验": "Permutation",
                 "样本量": len(sub), "统计量": round(float(obs), 3), "p值": p3,
                 "效应量": "加权-未加权中位差=%.2f 元" % obs,
                 "效应量值": round(float(obs), 4),
                 "说明": "打乱权重 %d 次；差额为负表示成交重心更便宜" % PERM_N})

    pairs = [("H4", "浓缩小包装", "即饮瓶罐装"), ("H5", "商用大包装", "即饮瓶罐装"),
             ("H6", "商用大包装", "浓缩小包装")]
    for hid, a, b in pairs:
        xa = decided.loc[decided["form"] == a, "price"].dropna().values
        xb = decided.loc[decided["form"] == b, "price"].dropna().values
        if len(xa) < 5 or len(xb) < 5:
            continue
        u, pp = stats.mannwhitneyu(xa, xb, alternative="two-sided")
        rb = 2.0 * u / (len(xa) * len(xb)) - 1.0
        rows.append({"假设": hid, "内容": DECLARED_HYPOTHESES[int(hid[1]) - 1][1],
                     "检验": "Mann-Whitney", "样本量": len(xa) + len(xb),
                     "统计量": round(float(u), 1), "p值": float(pp),
                     "效应量": "秩二列相关 r=%.3f" % rb, "效应量值": round(float(rb), 4),
                     "说明": "%s n=%d vs %s n=%d" % (a, len(xa), b, len(xb))})

    if "tier" in kw.columns:
        # 非循环检验：分层依据是价格中位价，所以这里检验的是「单位成本」而不是价格
        lo_words = set(kw.loc[kw["tier"] == "低价入口", "keyword"])
        hi_words = set(kw.loc[kw["tier"] == "高价带", "keyword"])
        xa = tb.loc[tb["keyword"].isin(lo_words), "price_per_100ml"].dropna().values
        xb = tb.loc[tb["keyword"].isin(hi_words), "price_per_100ml"].dropna().values
        if len(xa) >= 5 and len(xb) >= 5:
            u, pp = stats.mannwhitneyu(xa, xb, alternative="two-sided")
            rb = 2.0 * u / (len(xa) * len(xb)) - 1.0
            rows.append({"假设": "H7", "内容": DECLARED_HYPOTHESES[6][1], "检验": "Mann-Whitney",
                         "样本量": len(xa) + len(xb), "统计量": round(float(u), 1), "p值": float(pp),
                         "效应量": "秩二列相关 r=%.3f" % rb, "效应量值": round(float(rb), 4),
                         "说明": "低价入口词 n=%d vs 高价带词 n=%d 的每100ml单位成本" % (len(xa), len(xb))})

    df = pd.DataFrame(rows)
    df["FDR_q值"] = [round(float(x), 4) for x in bh_fdr(df["p值"].values)]
    df["判定"] = np.where(df["FDR_q值"] < 0.05, "通过FDR", "未通过FDR")
    return df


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
                 "付款件数下界占比%", "金额下界占比%"]].to_string(index=False))
    print("== 关键词分层 ==")
    print(tiers[["分段", "词数", "去重商品数", "段内价格中位", "付款件数下界占比%", "金额下界占比%"]].to_string(index=False))
    print("== 事先声明的假设族 ==")
    print(tests[["假设", "检验", "样本量", "统计量", "p值", "FDR_q值", "效应量", "判定"]].to_string(index=False))
    print("== k 敏感性 ==")
    print(sens.to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
