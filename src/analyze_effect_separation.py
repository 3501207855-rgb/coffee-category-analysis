# -*- coding: utf-8 -*-
"""天效应 / 时刻效应的分离检验（第 1 次粗筛）。

问题
----
跨天复检只能观察到「天」与「时刻」混在一起的变化：
12-14 的定时批次在 16:33，12-15 的在 11:42，两者既差一天也差了近 19 小时。
因此「跨天差异」里始终混着「时刻效应」。

做法
----
用同一批 12 个搜索词的多组对比，按「天」与「时刻」两个因子交叉：

    A  12-15 11:42 vs 12-15 12:23   同日、相差 41 分钟  -> 近似同刻的同日噪声下限
    B  12-15 11:42 vs 12-15 15:30   同日、相差近 4 小时  -> 纯时刻效应
    C  12-14 16:33 vs 12-15 15:30   跨天、时刻相近      -> 近似纯天效应
    D  12-14 16:33 vs 12-15 11:42   跨天、相差近 19 小时 -> 天效应 + 时刻效应混合

判断规则（只能做方向性判断，见文件末尾「不能做什么」）
----------------------------------------------------
  * 若 A 的漂移量级已经接近 D，说明大部分差异来自采样时刻抖动而非跨天；
  * 若 C 明显大于 A，才谈得上「存在天效应」的可能。

不能做什么（必须与结果一起写出来）
----------------------------------
  1. 这是量级对照，不是统计推断：不报显著性、不报置信区间。
     每一组只有 12 个词、每天 1-2 个时段，样本量根本不支持推断。
  2. 每组的复现率与漂移都按同一公式计算，才能横向比大小；
     但「同样公式」不等于「可以互相替代」。
  3. 今天只能做一次粗筛。多积累几天、每天两个时段之后，
     才谈得上把它写成方法。

输出
  output/tables/mc_effect_separation.csv  四组对照的同口径数字
"""
import os
import sys

import pandas as pd

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SRC_DIR)

import analyze_crossday as ac  # noqa: E402  复用取数与价格口径

ROOT = os.path.dirname(SRC_DIR)
TAB = os.path.join(ROOT, "output", "tables")

# 对比组：(组名, 天因素, 时刻因素, 前侧批次文件, 后侧批次文件, 说明)
GROUPS = [
    ("A", "同日", "近似同刻（41 分钟）",
     "mc_taobao_20261215_cron01.csv", "mc_taobao_20261215_cron02.csv",
     "12-15 11:42 vs 12-15 12:23；同一天、相隔 41 分钟，作为同日噪声下限"),
    ("B", "同日", "相差近 4 小时",
     "mc_taobao_20261215_cron01.csv", "mc_taobao_20261215_cron03.csv",
     "12-15 11:42 vs 12-15 15:30；同一天、纯时刻效应（近 4 小时）"),
    ("C", "跨天", "时刻相近（近 1 小时）",
     "mc_taobao_20261214_cron01.csv", "mc_taobao_20261215_cron03.csv",
     "12-14 16:33 vs 12-15 15:30；跨两天、时刻相近，近似纯天效应"),
    ("D", "跨天", "相差近 19 小时",
     "mc_taobao_20261214_cron01.csv", "mc_taobao_20261215_cron01.csv",
     "12-14 16:33 vs 12-15 11:42；跨两天、且相差近 19 小时，天效应与时刻效应混合"),
]


def compare(obs, f1, f2):
    """一组对比的同口径数字：逐词价格中位漂移 + 双向复现率。"""
    a = obs[obs["wave"] == f1]
    b = obs[obs["wave"] == f2]
    if not len(a) or not len(b):
        return None
    words = sorted(set(a["keyword"].unique()) & set(b["keyword"].unique()))
    if not words:
        return None

    drifts, inter_n, ids1, ids2 = [], 0, set(), set()
    for kw in words:
        sub1 = a[a["keyword"] == kw]
        sub2 = b[b["keyword"] == kw]
        m1 = sub1["price"].median()
        m2 = sub2["price"].median()
        if m1 == m1 and m2 == m2 and m1 > 0:
            drifts.append((m2 - m1) / m1 * 100)
        s1 = set(sub1["item_id"])
        s2 = set(sub2["item_id"])
        ids1 |= s1
        ids2 |= s2
        inter_n += len(s1 & s2)
    inter_all = len(ids1 & ids2)
    if not drifts:
        return None
    d = pd.Series(drifts)
    return {
        "可比词数": len(drifts),
        "逐词价格中位漂移绝对值中位%": round(float(d.abs().median()), 2),
        "逐词价格中位漂移中位%": round(float(d.median()), 2),
        "逐词价格中位漂移绝对值最大%": round(float(d.abs().max()), 2),
        "漂移>5%的词数": int((d.abs() > 5).sum()),
        "前侧唯一商品数": len(ids1),
        "后侧唯一商品数": len(ids2),
        "两批都出现的商品数": inter_all,
        "复现率（前侧为基数）": round(inter_all / len(ids1) * 100, 1) if ids1 else None,
        "复现率（后侧为基数）": round(inter_all / len(ids2) * 100, 1) if ids2 else None,
    }


def main():
    os.makedirs(TAB, exist_ok=True)
    obs = ac.load_days()
    available = set(obs["wave"].unique())

    rows = []
    for gid, day_f, time_f, f1, f2, note in GROUPS:
        if f1 not in available or f2 not in available:
            rows.append({
                "对比组": gid, "天因素": day_f, "时刻因素": time_f,
                "前侧批次": f1, "后侧批次": f2,
                "可比词数": None,
                "逐词价格中位漂移绝对值中位%": None,
                "逐词价格中位漂移中位%": None,
                "逐词价格中位漂移绝对值最大%": None,
                "漂移>5%的词数": None,
                "前侧唯一商品数": None,
                "后侧唯一商品数": None,
                "两批都出现的商品数": None,
                "复现率（前侧为基数）": None,
                "复现率（后侧为基数）": None,
                "说明": note + "｜【缺批次，尚未采集】",
            })
            continue
        res = compare(obs, f1, f2)
        if res is None:
            continue
        row = {"对比组": gid, "天因素": day_f, "时刻因素": time_f,
               "前侧批次": f1, "后侧批次": f2}
        row.update(res)
        row["说明"] = note
        rows.append(row)

    out = pd.DataFrame(rows)
    out.to_csv(os.path.join(TAB, "mc_effect_separation.csv"), index=False,
               encoding="utf-8-sig", lineterminator="\n")
    print("== 天效应 / 时刻效应分离对照（第 1 次粗筛）==")
    print(out[["对比组", "天因素", "时刻因素", "可比词数",
                "逐词价格中位漂移绝对值中位%", "逐词价格中位漂移中位%",
                "逐词价格中位漂移绝对值最大%", "漂移>5%的词数",
                "复现率（前侧为基数）", "复现率（后侧为基数）"]].to_string(index=False))
    print()
    have = out[out["逐词价格中位漂移绝对值中位%"].notna()]
    if len(have):
        a = have[have["对比组"] == "A"]
        c = have[have["对比组"] == "C"]
        d = have[have["对比组"] == "D"]
        if len(a) and len(c):
            am = float(a["逐词价格中位漂移绝对值中位%"].iloc[0])
            cm = float(c["逐词价格中位漂移绝对值中位%"].iloc[0])
            print("A（同日 41 分钟）漂移中位 %.2f%% vs C（跨天时刻相近）漂移中位 %.2f%%" % (am, cm))
            if cm > am * 1.5:
                print("  -> C 明显大于 A：存在天效应的可能（仍只是量级对照，不是统计推断）")
            elif cm <= am * 1.5:
                print("  -> C 未明显大于 A：跨天差异与同日近似同刻的噪声同量级，"
                      "不能把跨天差异归因于「天」")
        if len(d) and len(a):
            dm = float(d["逐词价格中位漂移绝对值中位%"].iloc[0])
            am2 = float(a["逐词价格中位漂移绝对值中位%"].iloc[0])
            print("A（同日 41 分钟）%.2f%% vs D（跨天且差近 19 小时）%.2f%%" % (am2, dm))
            if dm <= am2 * 1.5:
                print("  -> D 未明显大于 A：大部分差异来自采样时刻抖动，而非跨天")
    print()
    print("提醒：这是量级对照，不是统计推断——不报显著性、不报区间。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
