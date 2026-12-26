# -*- coding: utf-8 -*-
"""逐词以实际采集时间排序，对照同日和跨日的两点相对变化。"""
import os
import sys

import numpy as np
import pandas as pd

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SRC_DIR)

import build_multichannel as bm  # noqa: E402
import config  # noqa: E402

ROOT = os.path.dirname(SRC_DIR)
TAB = os.path.join(ROOT, "output", "tables")

W12_14 = "mc_taobao_20261214_cron01.csv"
W12_15A = "mc_taobao_20261215_cron01.csv"
W12_15B = "mc_taobao_20261215_cron02.csv"
from panel import TB_WORDS as CROSSDAY_WORDS, DESIGN, cells

CALIBER = "逐词价格中位两点相对变化 |m2-m1|/m1"


def ordered_changes(base, first_last=False):
    """以词×批次的最早观测时刻排序。同一词重复命中会产生多个相邻对。"""
    x = base.loc[base.platform.eq("taobao") & base.keyword.isin(CROSSDAY_WORDS)]
    points = (x.groupby(["keyword", "wave"], as_index=False)
              .agg(start=("collected_at", "min"), median=("price", "median"))
              .sort_values(["keyword", "start", "wave"]))
    if set(points.keyword) != set(CROSSDAY_WORDS):
        raise ValueError("基线未覆盖全部面板词")
    rows = []
    for word, group in points.groupby("keyword"):
        if len(group) < 2:
            raise ValueError(f"基线缺少重复观测 {word}")
        times = list(group.itertuples())
        pairs = [(times[0], times[-1])] if first_last else zip(times, times[1:])
        for a, b in pairs:
            gap = (pd.Timestamp(b.start) - pd.Timestamp(a.start)).total_seconds() / 60
            rows.append({"搜索词": word, "前侧批次": a.wave, "后侧批次": b.wave,
                         "前侧时间": a.start, "后侧时间": b.start, "间隔分钟": round(gap, 2),
                         "前侧价格中位": round(a.median, 5), "后侧价格中位": round(b.median, 5),
                         "相对变化%": (b.median - a.median) / a.median * 100})
    return pd.DataFrame(rows)


def summarize_changes(frame, name, file):
    delta = frame["相对变化%"]
    exceed = delta.abs().round(9).gt(5)
    gap = frame["间隔分钟"]
    return {"口径": name, "天因素": "同日", "时刻差说明": f"逐词间隔 {gap.min():.2f}–{gap.max():.2f} 分钟",
            "词数": frame["搜索词"].nunique(), "对照数": len(frame), "超5%的对照数": exceed.sum(),
            "漂移绝对值中位%": round(float(delta.abs().median()), 2),
            "漂移中位%": round(float(delta.median()), 2), "漂移绝对值最大%": round(float(delta.abs().max()), 2),
            "漂移>5%的词数": frame.loc[exceed, "搜索词"].nunique(),
            "度量口径": CALIBER, "逐词明细": file}


def wave_medians(obs, wave, words=None):
    """一个批次内、逐词的商品价格中位（观测级，不按商品去重）。"""
    sub = obs[(obs["platform"] == "taobao") & (obs["wave"] == wave)]
    if cells(sub) != DESIGN["taobao"]:
        raise ValueError(f"波次词页不完整 {wave}")
    if words is not None:
        sub = sub[sub["keyword"].isin(words)]
    return sub.groupby("keyword")["price"].median()


def drift_rows(pairs, label, day_factor, time_note, caliber):
    """把一组「前侧/后侧」逐词价格中位变成统一口径的漂移数字。"""
    rows = []
    for kw, (m1, m2) in sorted(pairs.items()):
        if not (m1 == m1 and m2 == m2) or m1 <= 0:
            continue
        rows.append({"搜索词": kw, "前侧价格中位": round(float(m1), 2),
                     "后侧价格中位": round(float(m2), 2),
                     "相对变化%": (float(m2) - float(m1)) / float(m1) * 100})
    if not rows:
        return None
    d = pd.Series([r["相对变化%"] for r in rows])
    return {"口径": label, "天因素": day_factor, "时刻差说明": time_note,
            "词数": len(d), "对照数": len(d), "超5%的对照数": int(d.abs().round(9).gt(5).sum()),
            "漂移绝对值中位%": round(float(d.abs().median()), 2),
            "漂移中位%": round(float(d.median()), 2),
            "漂移绝对值最大%": round(float(d.abs().max()), 2),
            "漂移>5%的词数": int((d.abs() > 5).sum()),
            "度量口径": caliber,
            "逐词明细": "；".join("%s %.2f→%.2f (%.2f%%)" % (r["搜索词"], r["前侧价格中位"],
                                                      r["后侧价格中位"], r["相对变化%"])
                              for r in rows)}


def main():
    os.makedirs(TAB, exist_ok=True)
    raw = bm.load_mc_raw()
    obs = bm.enrich(raw)
    base = config.slice_by_cutoff(obs)

    s1_detail = ordered_changes(base)
    fb_detail = ordered_changes(base, first_last=True)
    s1 = summarize_changes(s1_detail, "S1 同日 · 12-14 基线内相邻批次对", "mc_drift_caliber_detail.csv")
    s1b = summarize_changes(fb_detail, "S1b 同日 · 12-14 逐词最早 vs 最晚批次", "mc_drift_caliber_firstlast.csv")

    # S2 同日近邻两批（12-15 11:42 vs 12:23）
    m_a = wave_medians(obs, W12_15A, CROSSDAY_WORDS)
    m_b = wave_medians(obs, W12_15B, CROSSDAY_WORDS)
    s2 = drift_rows({k: (m_a.get(k, np.nan), m_b.get(k, np.nan)) for k in CROSSDAY_WORDS},
                    "S2 同日 · 12-15 近邻两批", "无（同一天）",
                    "11:42 与 12:23，相隔 41 分钟",
                    "逐词价格中位两点相对变化 |m2-m1|/m1")

    # D 跨天（12-14 16:33 vs 12-15 11:42）——与 3.8 / 3.9 的 D 组同名
    m_d1 = wave_medians(obs, W12_14, CROSSDAY_WORDS)
    m_d2 = wave_medians(obs, W12_15A, CROSSDAY_WORDS)
    c = drift_rows({k: (m_d1.get(k, np.nan), m_d2.get(k, np.nan)) for k in CROSSDAY_WORDS},
                   "D 跨天 · 12-14 16:33 vs 12-15 11:42", "有（跨两天）",
                   "相隔约 19 小时",
                   "逐词价格中位两点相对变化 |m2-m1|/m1")

    # 旧口径（极差），单列并明确标注口径不同
    old = []
    for kw, sub in base[(base["platform"] == "taobao") & (base["in_scope"] == 1)].groupby("keyword"):
        if kw not in CROSSDAY_WORDS:
            continue
        per = sub.groupby("wave")["price"].median().dropna()
        if len(per) >= 2:
            old.append((kw, (per.max() - per.min()) / per.min() * 100))
    old_df = pd.DataFrame(old, columns=["搜索词", "极差%"])
    old_row = {"口径": "旧口径 · 同日跨批次极差（仅作对照）",
               "天因素": "无（同一批 15:31–16:35）",
               "时刻差说明": "标题命中子集内，跨批次最高和最低中位价之差",
               "词数": int(len(old_df)),
               "漂移绝对值中位%": round(float(old_df["极差%"].median()), 2),
               "漂移中位%": round(float(old_df["极差%"].median()), 2),
               "漂移绝对值最大%": round(float(old_df["极差%"].max()), 2),
               "漂移>5%的词数": int((old_df["极差%"] > 5).sum()),
               "度量口径": "【口径不同】逐词 (max-min)/min 极差，不是两点相对变化，"
                       "不可与 S1/S2/D 直接比大小",
               "逐词明细": "；".join("%s %.2f%%" % (r["搜索词"], r["极差%"])
                                 for _i, r in old_df.iterrows())}

    out = pd.DataFrame([s1, s1b, s2, c, old_row])
    out.to_csv(os.path.join(TAB, "mc_drift_caliber.csv"), index=False,
                encoding="utf-8-sig", lineterminator="\n")
    s1_detail.to_csv(os.path.join(TAB, "mc_drift_caliber_detail.csv"), index=False,
                     encoding="utf-8-sig", lineterminator="\n")
    fb_detail.to_csv(os.path.join(TAB, "mc_drift_caliber_firstlast.csv"), index=False,
                     encoding="utf-8-sig", lineterminator="\n")

    print("== 同口径漂移对照（统一度量：逐词价格中位两点相对变化）==")
    print(out[["口径", "天因素", "时刻差说明", "词数", "漂移绝对值中位%",
               "漂移中位%", "漂移绝对值最大%", "漂移>5%的词数"]].to_string(index=False))
    print()
    print("旧口径那一行仅作对照：它的度量是极差，不能与两点变化直接比大小。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
