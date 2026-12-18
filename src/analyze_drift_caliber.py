# -*- coding: utf-8 -*-
"""同口径漂移对照：把「同日跨批次」与「跨天」放进同一个度量里比大小。

为什么要重算
------------
README 3.5 之前把两个口径不同的数字并列：
  * 同日跨批次 10.90%：逐词在 4-5 个批次上的价格中位极差 (max-min)/min 的中位数；
  * 跨天 12.46%：逐词首日与次日价格中位之差 |m2-m1|/m1 的中位数。
一个是极差、一个是两点差，公式不同，不能直接比大小。

本模块统一成同一个度量
----------------------
逐词价格中位在两个时点之间的相对变化 |m2-m1|/m1，词表固定为跨天复检用的
那 12 个词，然后在三种情形下分别计算：

  S1 同日 · 12-14 基线内相邻批次对（逐词各批次中位按时间排序后的相邻两点）
  S2 同日 · 12-15 近邻两批（11:42 与 12:23，相隔 41 分钟）
  D  跨天 · 12-14 16:33 与 12-15 11:42（约 19 小时）

另外把旧口径（极差）单列一行，明确标注「口径不同，仅作对照」。

输出
----
output/tables/mc_drift_caliber.csv
"""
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
CROSSDAY_WORDS = ["咖啡液", "咖啡液 1kg", "冷萃咖啡液", "咖啡液胶囊", "咖啡液商用",
                  "意式咖啡液", "咖啡液 家用", "咖啡液 瓶装", "浓缩咖啡液",
                  "加浓美式", "速溶咖啡液", "浓缩液"]


def wave_medians(obs, wave, words=None):
    """一个批次内、逐词的商品价格中位（观测级，不按商品去重）。"""
    sub = obs[(obs["platform"] == "taobao") & (obs["wave"] == wave)]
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
                     "相对变化%": round((float(m2) - float(m1)) / float(m1) * 100, 2)})
    if not rows:
        return None
    d = pd.Series([r["相对变化%"] for r in rows])
    return {"口径": label, "天因素": day_factor, "时刻差说明": time_note,
            "词数": len(d),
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

    # S1 同日：12-14 基线内，逐词相邻批次两点漂移
    per_word = {}
    for kw, sub in base[(base["platform"] == "taobao")].groupby("keyword"):
        if kw not in CROSSDAY_WORDS:
            continue
        per = sub.groupby("wave")["price"].median().dropna()
        if len(per) >= 2:
            per_word[kw] = per
    all_pairs = []
    for kw, per in per_word.items():
        items = list(per.items())
        for i in range(len(items) - 1):
            all_pairs.append((kw, items[i][1], items[i + 1][1]))
    s1_detail = pd.DataFrame(all_pairs, columns=["搜索词", "前侧价格中位", "后侧价格中位"])
    s1_detail["相对变化%"] = ((s1_detail["后侧价格中位"] - s1_detail["前侧价格中位"])
                       / s1_detail["前侧价格中位"] * 100).round(2)
    s1 = {"口径": "S1 同日 · 12-14 基线内相邻批次对", "天因素": "无（同一批 15:31–16:35）",
          "时刻差说明": "相邻批次，间隔 0–2 分钟",
          "词数": int(s1_detail["搜索词"].nunique()),
          "漂移绝对值中位%": round(float(s1_detail["相对变化%"].abs().median()), 2),
          "漂移中位%": round(float(s1_detail["相对变化%"].median()), 2),
          "漂移绝对值最大%": round(float(s1_detail["相对变化%"].abs().max()), 2),
          "漂移>5%的词数": int((s1_detail["相对变化%"].abs() > 5).sum()),
          "度量口径": "逐词价格中位两点相对变化 |m2-m1|/m1",
          "逐词明细": "（%d 个「词 × 相邻批次」对，见 mc_drift_caliber_detail.csv）"
                   % len(s1_detail)}

    # S1b 同日：逐词最早批次 vs 最晚批次（两点度量，间隔 29–62 分钟）
    # 这一行才是与「跨天约 19 小时」可比的那一行：度量相同，
    # 差别只在两点之间隔了 29–62 分钟还是约 19 小时。
    fb_pairs = []
    for kw, per in per_word.items():
        items = list(per.items())
        fb_pairs.append((kw, items[0][1], items[-1][1]))
    fb_detail = pd.DataFrame(fb_pairs, columns=["搜索词", "前侧价格中位", "后侧价格中位"])
    fb_detail["相对变化%"] = ((fb_detail["后侧价格中位"] - fb_detail["前侧价格中位"])
                      / fb_detail["前侧价格中位"] * 100).round(2)
    s1b = {"口径": "S1b 同日 · 12-14 逐词最早 vs 最晚批次",
           "天因素": "无（同一批 15:31–16:35）",
           "时刻差说明": "逐词最早与最晚批次，间隔 29–62 分钟",
           "词数": int(fb_detail["搜索词"].nunique()),
           "漂移绝对值中位%": round(float(fb_detail["相对变化%"].abs().median()), 2),
           "漂移中位%": round(float(fb_detail["相对变化%"].median()), 2),
           "漂移绝对值最大%": round(float(fb_detail["相对变化%"].abs().max()), 2),
           "漂移>5%的词数": int((fb_detail["相对变化%"].abs() > 5).sum()),
           "度量口径": "逐词价格中位两点相对变化 |m2-m1|/m1",
           "逐词明细": "；".join("%s %.2f→%.2f (%.2f%%)" % (r["搜索词"], r["前侧价格中位"],
                                                     r["后侧价格中位"], r["相对变化%"])
                             for _i, r in fb_detail.iterrows())}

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
               "时刻差说明": "逐词全部批次的最早与最晚中位之差",
               "词数": int(len(old_df)),
               "漂移绝对值中位%": round(float(old_df["极差%"].median()), 2),
               "漂移中位%": round(float(old_df["极差%"].median()), 2),
               "漂移绝对值最大%": round(float(old_df["极差%"].max()), 2),
               "漂移>5%的词数": int((old_df["极差%"] > 5).sum()),
               "度量口径": "【口径不同】逐词 (max-min)/min 极差，不是两点相对变化，"
                       "不可与 S1/S2/C 直接比大小",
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
    print("旧口径那一行仅作对照：它的度量是极差，不能与上面三行直接比大小。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
