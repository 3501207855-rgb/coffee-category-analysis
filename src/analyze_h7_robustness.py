# -*- coding: utf-8 -*-
"""H7 的留一法（leave-one-batch-out）稳健性检查。

为什么需要这个模块
------------------
H7「低价入口词与高价带词带出的商品，每 100ml 单位成本不同」在扩样后
从未通过 FDR 变成通过 FDR（q 从 0.0667 变成 0.0132，见 README 3.4）。
一个会因样本量改变而翻转的显著性结论，不能直接写进结论层。

本模块做什么
------------
把基线的 15 个采样批次逐个留出（每次拿掉 1 个批次），在每一折里从头
重建整条链路再重算 H7：

  1. 观测级表去掉该批次；
  2. 重新做质量标记与商品层聚合（行身份取最早一次观测、价格取中位数）；
  3. 重新解析需求侧字段与商品形态；
  4. 重新做关键词价格分层（低价入口 / 中价主流 / 高价带）——
     分层阈值来自当折数据，所以留出一个批次会改变分层，
     进而改变 H7 两组的成员；
  5. 重算整个假设族（H1-H7）的 p 值，再整族做 BH-FDR 校正，
     取出 H7 的 q 值与效应量。

为什么不能在成品表上删行
------------------------
只从 mc_inscope.csv 里删行是错的：商品的价格中位数、最早一次观测的身份、
关键词归属都会因为少一个批次而改变；而且 q 值是族内相对量，
族里任何一个假设的 p 值变了，H7 的 q 值也会跟着变。
所以每一折都必须从观测级表重新聚合。

输出
----
output/tables/mc_h7_leave_one_batch_out.csv
"""
import os
import sys

import numpy as np
import pandas as pd
from scipy import stats

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SRC_DIR)

import analyze_demand as ad  # noqa: E402
import analyze_segments as seg  # noqa: E402
import build_multichannel as bm  # noqa: E402
import config  # noqa: E402
import quality  # noqa: E402

ROOT = os.path.dirname(SRC_DIR)
TAB = os.path.join(ROOT, "output", "tables")
BOOT_SEED = 20261215
BOOT_N = 500


def rebuild(obs):
    """从观测级表重建商品层与假设族所需的全部口径。

    与主链路的顺序完全一致：质量标记 -> 商品层聚合 -> 品类内口径 ->
    关键词分层 -> 假设族 + BH-FDR。
    """
    obs = quality.flag_quality(obs)
    _sku, scope = bm.build_sku_scope(obs)
    tb = ad.enrich_scope(scope)
    _tiers, kw, _q33, _q67 = seg.build_keyword_tiers(tb)
    tests = seg.build_tests(tb, kw)
    return tb, kw, tests


def h7_row(tests):
    """从假设族结果表里取 H7 那一行。"""
    hit = tests[tests["假设"] == "H7"]
    if not len(hit):
        return None
    r = hit.iloc[0]
    return {
        "H7样本量": int(r["样本量"]),
        "H7_p值": float(r["p值"]),
        "H7_FDR_q值": float(r["FDR_q值"]),
        "H7_效应量r": float(r["效应量值"]),
        "H7_判定": str(r["判定"]),
    }


def group_sizes(tb, kw):
    """H7 两组的样本量：低价入口词 vs 高价带词（按当折分层）。"""
    if "tier" not in kw.columns:
        return None, None
    lo = set(kw.loc[kw["tier"] == "低价入口", "keyword"])
    hi = set(kw.loc[kw["tier"] == "高价带", "keyword"])
    xa = tb.loc[tb["keyword"].isin(lo), "price_per_100ml"].dropna()
    xb = tb.loc[tb["keyword"].isin(hi), "price_per_100ml"].dropna()
    return int(len(xa)), int(len(xb))


def boot_r_ci(xa, xb, ga, gb, n_boot=BOOT_N, seed=BOOT_SEED):
    """H7 效应量（秩二列相关 r）的分层 bootstrap 区间。

    分层：先重采样批次，再在批次内重采样商品。基线的 15 个批次是同一次
    session 里 64 分钟的重复，不是彼此独立的样本；只在商品层重采样会把
    区间算窄。
    """
    xa = np.asarray(xa, dtype=float)
    xb = np.asarray(xb, dtype=float)
    ga = np.asarray(ga)
    gb = np.asarray(gb)
    if len(xa) < 5 or len(xb) < 5:
        return None, None
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(n_boot):
        chunks_a, chunks_b = [], []
        for vals_src, groups_src, chunks in ((xa, ga, chunks_a), (xb, gb, chunks_b)):
            uniq = np.unique(groups_src)
            pick = rng.choice(uniq, size=len(uniq), replace=True)
            for u in pick:
                pool = np.where(groups_src == u)[0]
                chunks.append(vals_src[rng.choice(pool, size=len(pool), replace=True)])
        aa = np.concatenate(chunks_a)
        bb = np.concatenate(chunks_b)
        if len(aa) < 5 or len(bb) < 5:
            continue
        u, _p = stats.mannwhitneyu(aa, bb, alternative="two-sided")
        vals.append(2.0 * u / (len(aa) * len(bb)) - 1.0)
    if not vals:
        return None, None
    arr = np.asarray(vals)
    return float(np.quantile(arr, 0.025)), float(np.quantile(arr, 0.975))


def main():
    os.makedirs(TAB, exist_ok=True)

    raw = bm.load_mc_raw()
    obs = bm.enrich(raw)
    obs = config.slice_by_cutoff(obs)
    waves = sorted(obs["wave"].unique())

    rows = []
    for w in waves:
        sub = obs[obs["wave"] != w]
        tb, kw, tests = rebuild(sub)
        h7 = h7_row(tests)
        if h7 is None:
            continue
        n_lo, n_hi = group_sizes(tb, kw)
        wave_start = obs.loc[obs["wave"] == w, "collected_at"].min()
        row = {"折类型": "留一", "留出批次": w,
               "留出批次时间": str(wave_start)[:16],
               "剩余批次数": int(sub["wave"].nunique())}
        row.update(h7)
        row["低价入口词商品数"] = n_lo
        row["高价带词商品数"] = n_hi
        rows.append(row)
        print("留出 %-32s q=%s 判定=%s" % (w, h7["H7_FDR_q值"], h7["H7_判定"]))

    # 全样本（不删批次）作为对照
    tb_full, kw_full, tests_full = rebuild(obs)
    full = h7_row(tests_full)
    n_lo, n_hi = group_sizes(tb_full, kw_full)
    lo_words = set(kw_full.loc[kw_full["tier"] == "低价入口", "keyword"])
    hi_words = set(kw_full.loc[kw_full["tier"] == "高价带", "keyword"])
    sub_lo = tb_full.loc[tb_full["keyword"].isin(lo_words)].dropna(subset=["price_per_100ml"])
    sub_hi = tb_full.loc[tb_full["keyword"].isin(hi_words)].dropna(subset=["price_per_100ml"])
    ci_lo, ci_hi = boot_r_ci(sub_lo["price_per_100ml"].values, sub_hi["price_per_100ml"].values,
                             sub_lo["wave"].values, sub_hi["wave"].values)

    out = pd.DataFrame(rows)
    out["q值较全样本变化"] = (out["H7_FDR_q值"] - full["H7_FDR_q值"]).round(4)

    full_row = {
        "折类型": "全样本", "留出批次": "（不删批次）",
        "留出批次时间": "—", "剩余批次数": int(obs["wave"].nunique()),
    }
    full_row.update(full)
    full_row["低价入口词商品数"] = n_lo
    full_row["高价带词商品数"] = n_hi
    full_row["q值较全样本变化"] = 0.0
    out = pd.concat([pd.DataFrame([full_row]), out], ignore_index=True)

    # 效应量的分层 bootstrap 区间（只对全样本算；留一折的区间意义有限）
    out["H7_效应量r_CI95下"] = None
    out["H7_效应量r_CI95上"] = None
    out.loc[0, "H7_效应量r_CI95下"] = None if ci_lo is None else round(ci_lo, 4)
    out.loc[0, "H7_效应量r_CI95上"] = None if ci_hi is None else round(ci_hi, 4)

    # 有效折：留出该批次后 H7 的样本量或 q 值至少有一个发生变化。
    # 若留出后样本量与 q 值都与全样本完全相同，说明该批次不参与 H7 的估计，
    # 这一折没有提供稳健性信息——报「15 折 / 有效 12 折」，不能把 15 折都算成有效证据。
    full_n = int(full["H7样本量"])
    full_q = float(full["H7_FDR_q值"])
    out["是否有效折"] = "—"
    eff = []
    for _, rr in out[out["折类型"] == "留一"].iterrows():
        changed = (int(rr["H7样本量"]) != full_n or
                   abs(float(rr["H7_FDR_q值"]) - full_q) > 1e-12)
        eff.append("是" if changed else "否")
    out.loc[out["折类型"] == "留一", "是否有效折"] = eff

    cols = ["折类型", "留出批次", "留出批次时间", "剩余批次数",
            "H7样本量", "低价入口词商品数", "高价带词商品数",
            "H7_p值", "H7_FDR_q值", "H7_效应量r",
            "H7_效应量r_CI95下", "H7_效应量r_CI95上",
            "H7_判定", "q值较全样本变化", "是否有效折"]
    out = out[cols]
    out.to_csv(os.path.join(TAB, "mc_h7_leave_one_batch_out.csv"), index=False,
                encoding="utf-8-sig", lineterminator="\n")

    loo = out[out["折类型"] == "留一"]
    n_pass = int((loo["H7_判定"] == "通过FDR").sum())
    loo_eff = loo[loo["是否有效折"] == "是"]
    n_eff = len(loo_eff)
    n_eff_fail = int((loo_eff["H7_判定"] == "未通过FDR").sum())
    print()
    print("== H7 留一法稳健性 ==")
    print("全样本: p=%.6f q=%.4f r=%.3f 判定=%s"
          % (full["H7_p值"], full["H7_FDR_q值"], full["H7_效应量r"], full["H7_判定"]))
    if ci_lo is not None:
        print("全样本效应量 r 的分层 bootstrap 95%% 区间: [%.3f, %.3f]" % (ci_lo, ci_hi))
    print("留一 %d 折：通过 FDR %d 折，未通过 %d 折"
          % (len(loo), n_pass, len(loo) - n_pass))
    print("有效折 %d 折（另有 %d 折留出后样本量与 q 值与全样本相同，不提供稳健性信息）："
          "有效折中未通过 FDR %d 折（%d/%d）"
          % (n_eff, len(loo) - n_eff, n_eff_fail, n_eff_fail, n_eff))
    print("留一 q 值范围: %.4f ~ %.4f" % (loo["H7_FDR_q值"].min(), loo["H7_FDR_q值"].max()))
    print("留一效应量 r 范围: %.3f ~ %.3f" % (loo["H7_效应量r"].min(), loo["H7_效应量r"].max()))
    print()
    print("判定分布:")
    print(loo["H7_判定"].value_counts().to_string())
    print()
    print("最不稳定的几折（q 值离全样本最远）:")
    show = loo.reindex(loo["q值较全样本变化"].abs().sort_values(ascending=False).index)
    print(show[["留出批次", "H7样本量", "H7_p值", "H7_FDR_q值", "H7_效应量r",
                "H7_判定", "q值较全样本变化"]].head(6).to_string(index=False))

    # 自检：全样本这一折必须与主链路的 mc_segment_tests.csv 完全一致
    ref = pd.read_csv(os.path.join(TAB, "mc_segment_tests.csv"), encoding="utf-8-sig")
    ref_h7 = ref[ref["假设"] == "H7"]
    if len(ref_h7):
        rp = float(ref_h7.iloc[0]["p值"])
        rq = float(ref_h7.iloc[0]["FDR_q值"])
        if abs(rp - full["H7_p值"]) > 1e-12 or abs(rq - full["H7_FDR_q值"]) > 1e-12:
            print()
            print("[不一致] 重建的全样本 H7 与 mc_segment_tests.csv 不同："
                  "p %s vs %s / q %s vs %s" % (full["H7_p值"], rp,
                                            full["H7_FDR_q值"], rq))
            return 1
        print("[自检通过] 重建的全样本 H7 与 mc_segment_tests.csv 的 p/q 值完全一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())
