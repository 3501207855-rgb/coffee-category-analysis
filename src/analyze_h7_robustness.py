# -*- coding: utf-8 -*-
"""H7 删批重建。比较构成、分组和单位价变化，区分无变化折。

固定分层的两级 bootstrap 对两组同步抽取首次命中批次。
它不包含重新分层的不确定性，留一折也不能视为独立复验。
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
BOOT_N = 2000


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


def h7_inputs(tb, kw):
    """同样的样本量和 p 值也可能来自不同链接，显式比对检验的实际输入。"""
    tier = tb.keyword.map(kw.set_index("keyword").tier)
    ok = tier.isin(["低价入口", "高价带"]) & tb.price_per_100ml.notna()
    return {str(k): (str(t), float(p))
            for k, t, p in zip(tb.loc[ok, "item_id"], tier[ok], tb.loc[ok, "price_per_100ml"])}


def changed_items(reference, candidate):
    return sum(reference.get(key) != candidate.get(key) for key in reference.keys() | candidate.keys())


def boot_r_ci(xa, xb, ga, gb, n_boot=BOOT_N, seed=BOOT_SEED):
    """在两组的批次并集上同步抽取，保留同一批次对两组的共同影响。"""
    groups = np.union1d(ga, gb)
    if min(len(xa), len(xb)) < 5 or len(groups) < 2:
        return None, None
    pools = [{u: np.sort(np.asarray(x, dtype=float)[np.asarray(g) == u]) for u in groups}
             for x, g in [(xa, ga), (xb, gb)]]
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(n_boot):
        pick = rng.choice(groups, size=len(groups), replace=True)
        aa, bb = [np.concatenate([rng.choice(pool[u], size=len(pool[u])) for u in pick])
                  for pool in pools]
        if min(len(aa), len(bb)) < 5:
            continue
        # 平均秩保留并列权重。这里只需要 U，不重复计算 p 值。
        u = stats.rankdata(np.concatenate([aa, bb]))[:len(aa)].sum() - len(aa) * (len(aa) + 1) / 2
        vals.append(2.0 * u / (len(aa) * len(bb)) - 1.0)
    if not vals:
        return None, None
    return tuple(float(x) for x in np.quantile(vals, [0.025, 0.975]))


def main():
    os.makedirs(TAB, exist_ok=True)

    raw = bm.load_mc_raw()
    obs = bm.enrich(raw)
    obs = config.slice_by_cutoff(obs)
    waves = sorted(obs["wave"].unique())

    tb_full, kw_full, tests_full = rebuild(obs)
    full_inputs = h7_inputs(tb_full, kw_full)
    rows = []
    for w in waves:
        sub = obs[obs["wave"] != w]
        tb, kw, tests = rebuild(sub)
        h7 = h7_row(tests)
        if h7 is None:
            raise ValueError(f"缺少 H7 检验行，留出 {w}")
        n_lo, n_hi = group_sizes(tb, kw)
        wave_start = obs.loc[obs["wave"] == w, "collected_at"].min()
        row = {"折类型": "留一", "留出批次": w,
               "留出批次时间": str(wave_start)[:16],
               "剩余批次数": int(sub["wave"].nunique())}
        row.update(h7)
        row["输入变化链接数"] = changed_items(full_inputs, h7_inputs(tb, kw))
        row["是否有效折"] = "是" if row["输入变化链接数"] else "否"
        row["低价入口词商品数"] = n_lo
        row["高价带词商品数"] = n_hi
        rows.append(row)
        print("留出 %-32s q=%s 判定=%s" % (w, h7["H7_FDR_q值"], h7["H7_判定"]))

    # 全样本（不删批次）作为对照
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
    full_row.update({"输入变化链接数": 0, "是否有效折": "—"})
    full_row["低价入口词商品数"] = n_lo
    full_row["高价带词商品数"] = n_hi
    full_row["q值较全样本变化"] = 0.0
    out = pd.concat([pd.DataFrame([full_row]), out], ignore_index=True)

    # 效应量的分层 bootstrap 区间（只对全样本算；留一折的区间意义有限）
    out["H7_效应量r_CI95下"] = None
    out["H7_效应量r_CI95上"] = None
    out.loc[0, "H7_效应量r_CI95下"] = None if ci_lo is None else round(ci_lo, 4)
    out.loc[0, "H7_效应量r_CI95上"] = None if ci_hi is None else round(ci_hi, 4)

    cols = ["折类型", "留出批次", "留出批次时间", "剩余批次数",
            "H7样本量", "低价入口词商品数", "高价带词商品数",
            "H7_p值", "H7_FDR_q值", "H7_效应量r",
            "H7_效应量r_CI95下", "H7_效应量r_CI95上",
            "H7_判定", "q值较全样本变化", "输入变化链接数", "是否有效折"]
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
    print("有效折 %d 折（另有 %d 折的链接、分组与单位价未变）："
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
    if not len(ref_h7):
        raise ValueError("主链路未生成 H7")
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
