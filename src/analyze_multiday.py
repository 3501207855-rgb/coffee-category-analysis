# -*- coding: utf-8 -*-
"""三天固定 12 词面板（2026-12-14 / 12-15 / 12-17）的跨天对照。

为什么新增这个模块
------------------
12-15 15:30 与 12-16 的定时批次没有产出，12-17 15:31 采到了一份新的
淘宝 12 词批次（580 行）与京东 6 词批次（360 行）。它们落在 DATA_CUTOFF
之外，不改基线；但让「固定 12 词面板」从 2 天变成 3 天，并多出 12-17
15:31 这个与 12-14 16:33 时刻相近（差约 1 小时）的跨天观测。

本模块做什么
------------
1) 波次概览 mc_multiday_waves.csv：每个固定面板批次的观测行数、唯一商品数、
   价格中位、品类内价格中位、广告位占比。用来看「12-17 贵了」是同一批商品
   涨价，还是结果集里换进了更贵/更多的广告位商品。
2) 两两对照 mc_multiday_pairs.csv：淘宝 4 个批次（6 对）与京东 2 个定时批次
   （1 对）的逐词价格中位漂移、双向复现率、匹配商品价格变化与时刻差。
   - A = 12-15 11:42 vs 12-15 12:23（同日 41 分钟，3.8 的 A 组）
   - D = 12-14 16:33 vs 12-15 11:42（跨天近 19 小时，3.8 的 D 组）
   - E = 12-14 16:33 vs 12-17 15:31（跨天约 71 小时，时刻差约 1 小时）
   - F = 12-15 11:42 vs 12-17 15:31（跨天约 52 小时）
   - G = 12-15 12:23 vs 12-17 15:31（跨天约 51 小时）
   - H = 12-14 16:33 vs 12-15 12:23（跨天近 20 小时）
3) 逐词价格中位与复现率直接复用 analyze_effect_separation.compare()，
   保证与 3.8 的 A/D 组数字一字不差；匹配商品价格变化复用
   analyze_crossday.item_price() 的商品层中位数口径。

不能做什么
----------
- 仍是量级对照，不是统计推断：每组只有 12 个词（京东 6 个词）、
  单个批次，不能报显著性。
- 12-17 同时混着「过了两天」与「双 12 促销周期结束 / 搜索结果构成变化」
  与「广告位占比升高」，不能把 12-17 的漂移直接归因给「天」。
- 京东只有 6 个词，只作线索，不与淘宝并列。
"""
import os
import sys

import pandas as pd

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SRC_DIR)

import analyze_crossday as ac  # noqa: E402
import analyze_effect_separation as aes  # noqa: E402

ROOT = os.path.dirname(SRC_DIR)
TAB = os.path.join(ROOT, "output", "tables")

TB_WAVES = [
    ("12-14 16:33", "mc_taobao_20261214_cron01.csv"),
    ("12-15 11:42", "mc_taobao_20261215_cron01.csv"),
    ("12-15 12:23", "mc_taobao_20261215_cron02.csv"),
    ("12-17 15:31", "mc_taobao_20261217_cron01.csv"),
]
JD_WAVES = [
    ("12-15 11:44", "mc_jd_20261215_cron01.csv"),
    ("12-17 15:33", "mc_jd_20261217_cron01.csv"),
]

# (前侧标签, 前侧文件, 后侧标签, 后侧文件, 组别)
TB_PAIRS = [
    ("12-14 16:33", "mc_taobao_20261214_cron01.csv",
     "12-15 11:42", "mc_taobao_20261215_cron01.csv", "D"),
    ("12-14 16:33", "mc_taobao_20261214_cron01.csv",
     "12-15 12:23", "mc_taobao_20261215_cron02.csv", "H"),
    ("12-14 16:33", "mc_taobao_20261214_cron01.csv",
     "12-17 15:31", "mc_taobao_20261217_cron01.csv", "E"),
    ("12-15 11:42", "mc_taobao_20261215_cron01.csv",
     "12-15 12:23", "mc_taobao_20261215_cron02.csv", "A"),
    ("12-15 11:42", "mc_taobao_20261215_cron01.csv",
     "12-17 15:31", "mc_taobao_20261217_cron01.csv", "F"),
    ("12-15 12:23", "mc_taobao_20261215_cron02.csv",
     "12-17 15:31", "mc_taobao_20261217_cron01.csv", "G"),
]
JD_PAIRS = [
    ("12-15 11:44", "mc_jd_20261215_cron01.csv",
     "12-17 15:33", "mc_jd_20261217_cron01.csv", "JD"),
]


def clock_diff_hours(t1, t2):
    """两个时刻的钟点差（取一天内的最短距离，小时）。"""
    m1 = t1.hour * 60 + t1.minute
    m2 = t2.hour * 60 + t2.minute
    d = abs(m1 - m2)
    d = min(d, 1440 - d)
    return round(d / 60.0, 1)


def wave_rows(obs):
    rows = []
    for platform, name, waves in [("taobao", "淘宝", TB_WAVES), ("jd", "京东", JD_WAVES)]:
        for label, fn in waves:
            sub = obs[(obs["platform"] == platform) & (obs["wave"] == fn)]
            if not len(sub):
                continue
            ins = sub[sub["in_scope"] == 1]
            ad = pd.to_numeric(sub["is_ad"], errors="coerce").fillna(0)
            rows.append({
                "平台": name,
                "标签": label,
                "批次文件": fn,
                "首条时间": str(sub["collected_at"].min())[:19],
                "末条时间": str(sub["collected_at"].max())[:19],
                "观测行数": int(len(sub)),
                "唯一商品数": int(sub["item_id"].nunique()),
                "品类内商品数": int(ins["item_id"].nunique()),
                "价格中位": round(float(sub["price"].median()), 2),
                "品类内价格中位": round(float(ins["price"].median()), 2) if len(ins) else None,
                "广告位占比%": round(float(ad.mean()) * 100, 1),
            })
    return pd.DataFrame(rows)


def pair_rows(obs, platform, pairs, platform_name):
    rows = []
    for lab1, f1, lab2, f2, gid in pairs:
        sub1 = obs[(obs["platform"] == platform) & (obs["wave"] == f1)]
        sub2 = obs[(obs["platform"] == platform) & (obs["wave"] == f2)]
        if not len(sub1) or not len(sub2):
            continue
        res = aes.compare(obs, f1, f2)
        if res is None:
            continue
        t1 = pd.Timestamp(sub1["collected_at"].min())
        t2 = pd.Timestamp(sub2["collected_at"].min())

        p1 = ac.item_price(sub1)
        p2 = ac.item_price(sub2)
        inter = p1.index.intersection(p2.index)
        rel = ((p2[inter] - p1[inter]) / p1[inter] * 100).dropna()
        changed = int((rel.abs() > 0.01).sum())
        big = int((rel.abs() > 30).sum())

        row = {
            "组别": gid,
            "平台": platform_name,
            "前侧": lab1,
            "后侧": lab2,
            "相隔小时": round((t2 - t1).total_seconds() / 3600.0, 1),
            "时刻差小时": clock_diff_hours(t1, t2),
            "同天": "是" if t1.date() == t2.date() else "否",
            "词数": int(res["可比词数"]),
            "逐词价格中位漂移绝对值中位%": res["逐词价格中位漂移绝对值中位%"],
            "逐词价格中位漂移中位%": res["逐词价格中位漂移中位%"],
            "逐词价格中位漂移绝对值最大%": res["逐词价格中位漂移绝对值最大%"],
            "漂移>5%的词数": int(res["漂移>5%的词数"]),
            "前侧唯一商品数": int(res["前侧唯一商品数"]),
            "后侧唯一商品数": int(res["后侧唯一商品数"]),
            "两批都出现的商品数": int(res["两批都出现的商品数"]),
            "复现率（前侧为基数）": res["复现率（前侧为基数）"],
            "复现率（后侧为基数）": res["复现率（后侧为基数）"],
            "匹配商品价格变过占比%": round(changed / len(rel) * 100, 1) if len(rel) else None,
            "匹配商品相对变化绝对值中位%": round(float(rel.abs().median()), 2) if len(rel) else None,
            "匹配商品相对变化绝对值最大%": round(float(rel.abs().max()), 2) if len(rel) else None,
            "匹配商品变化>30%的数量": big,
        }
        rows.append(row)
    return pd.DataFrame(rows)


def main():
    os.makedirs(TAB, exist_ok=True)
    obs = ac.load_days()
    waves = wave_rows(obs)
    pairs = pd.concat([
        pair_rows(obs, "taobao", TB_PAIRS, "淘宝"),
        pair_rows(obs, "jd", JD_PAIRS, "京东"),
    ], ignore_index=True)

    waves.to_csv(os.path.join(TAB, "mc_multiday_waves.csv"), index=False,
                 encoding="utf-8-sig", lineterminator="\n")
    pairs.to_csv(os.path.join(TAB, "mc_multiday_pairs.csv"), index=False,
                 encoding="utf-8-sig", lineterminator="\n")

    print("== 固定面板波次概览 ==")
    print(waves.to_string(index=False))
    print()
    print("== 两两对照（复现率与逐词价格中位漂移）==")
    show = ["组别", "平台", "前侧", "后侧", "相隔小时", "时刻差小时", "词数",
            "逐词价格中位漂移绝对值中位%", "逐词价格中位漂移中位%",
            "复现率（前侧为基数）", "复现率（后侧为基数）",
            "匹配商品相对变化绝对值中位%"]
    print(pairs[show].to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
