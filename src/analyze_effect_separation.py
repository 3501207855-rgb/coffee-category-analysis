# -*- coding: utf-8 -*-
"""按四个预定对照报告已观测差异。无法单独识别日期、时刻和登录环境的贡献。"""
import os
import sys

import pandas as pd

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SRC_DIR)

from panel import cells
import analyze_crossday as ac  # noqa: E402  复用取数与价格口径

ROOT = os.path.dirname(SRC_DIR)
TAB = os.path.join(ROOT, "output", "tables")

# 对比组：(组名, 天因素, 时刻因素, 前侧批次文件, 后侧批次文件, 说明)
GROUPS = [
    ("A", "同日", "近似同刻（41 分钟）",
     "mc_taobao_20261215_cron01.csv", "mc_taobao_20261215_cron02.csv",
     "12-15 11:42 vs 12-15 12:23；同日短间隔的单次观测"),
    ("B", "同日", "相差近 4 小时",
     "mc_taobao_20261215_cron01.csv", "mc_taobao_20261215_cron03.csv",
     "12-15 11:42 vs 12-15 15:30；同日不同时刻"),
    ("C", "跨天", "时刻相近（近 1 小时）",
     "mc_taobao_20261214_cron01.csv", "mc_taobao_20261215_cron03.csv",
     "12-14 16:33 vs 12-15 15:30；跨天时刻相近"),
    ("D", "跨天", "相隔约 19 小时，钟点相差约 4 小时 51 分",
     "mc_taobao_20261214_cron01.csv", "mc_taobao_20261215_cron01.csv",
     "12-14 16:33 vs 12-15 11:42；跨两天、且相差近 19 小时，天效应与时刻效应混合"),
]


def compare(obs, f1, f2):
    """一组对比的同口径数字：逐词价格中位漂移 + 双向复现率。"""
    a = obs[obs["wave"] == f1]
    b = obs[obs["wave"] == f2]
    if not len(a) or not len(b):
        return None
    if (a.platform.nunique() != 1 or b.platform.nunique() != 1
            or a.platform.iloc[0] != b.platform.iloc[0] or cells(a) != cells(b)):
        raise ValueError(f"平台或词页集合不一致，禁止拼接：{f1} / {f2}")
    words = sorted(a.keyword.unique())
    if not words:
        return None

    drifts, ids1, ids2 = [], set(), set()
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
    inter_all = len(ids1 & ids2)
    if len(drifts) != len(words):
        raise ValueError("存在无法计算漂移的词")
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
            raise ValueError(f"缺少有效观测 {gid}")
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
    print("仅报告能观测到的差异，单次同日对照不足以分离日期和时刻。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
