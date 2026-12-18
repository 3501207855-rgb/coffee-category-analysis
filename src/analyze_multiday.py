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
3) F 组构成对照 mc_multiday_shift_support.csv：匹配 / 新换入商品各自的观测行
   价格中位、广告位占比的行口径与唯一商品口径、把 12-17 广告行占比按
   12-15 水平重加权后的整体加权中位。只用来看「换血 vs 广告位」的量级方向，
   不是正式的贡献分解模型。
4) 逐词价格中位与复现率直接复用 analyze_effect_separation.compare()，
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


def weighted_median(values, weights):
    """加权中位：按值升序排列后，累计权重首次达到总权重 50% 的那个值。"""
    d = pd.DataFrame({"v": values, "w": weights}).sort_values("v")
    cw = d["w"].cumsum() / d["w"].sum()
    return float(d.loc[cw >= 0.5, "v"].iloc[0])


def shift_support_rows(obs):
    """F 组（12-15 11:42 → 12-17 15:31）的构成对照：换入商品与广告位占比。

    用来回答「12-17 的中位价抬升是不是同一批商品在普遍调价」：
    - 匹配商品与新换入商品各自的观测行价格中位；
    - 广告位占比的观测行口径与唯一商品口径；
    - 把 12-17 的广告行占比按 12-15 的水平重加权后，整体加权中位还能降多少。
    这是观测行口径的构成对照，不是正式的贡献分解模型。
    """
    f15 = "mc_taobao_20261215_cron01.csv"
    f17 = "mc_taobao_20261217_cron01.csv"
    a = obs[(obs["platform"] == "taobao") & (obs["wave"] == f15)].copy()
    b = obs[(obs["platform"] == "taobao") & (obs["wave"] == f17)].copy()
    if not len(a) or not len(b):
        return pd.DataFrame(columns=["对照", "指标", "数值", "单位", "口径"])
    matched = set(b["item_id"]) & set(a["item_id"])
    new = set(b["item_id"]) - set(a["item_id"])
    rb = b[b["item_id"].isin(matched)]
    rn = b[b["item_id"].isin(new)]
    ad_a = pd.to_numeric(a["is_ad"], errors="coerce").fillna(0)
    ad_b = pd.to_numeric(b["is_ad"], errors="coerce").fillna(0)
    share_a = float(ad_a.mean())
    share_b = float(ad_b.mean())
    # 把 12-17 的广告行占比调整到 12-15 的水平，组内价格分布不变
    w = pd.Series(1.0, index=b.index)
    if share_b > 0 and share_b < 1:
        w[ad_b == 1] = share_a / share_b
        w[ad_b == 0] = (1 - share_a) / (1 - share_b)
    reweighted = weighted_median(b["price"].to_numpy(), w.to_numpy())
    ad_item = b.groupby("item_id")["is_ad"].apply(
        lambda s: (pd.to_numeric(s, errors="coerce").fillna(0) > 0).any())
    rows = [
        ("12-17 匹配商品观测行数", len(rb), "行",
         "12-17 观测行里 item_id 出现在 12-15 11:42 批次的"),
        ("12-17 匹配商品行价格中位", round(float(rb["price"].median()), 2), "元",
         "上一行这些观测行的 price 中位"),
        ("12-17 新换入商品数", len(new), "个",
         "12-17 唯一商品 − 12-15 11:42 唯一商品"),
        ("12-17 新换入商品观测行数", len(rn), "行",
         "12-17 观测行里 item_id 未出现在 12-15 11:42 批次的"),
        ("12-17 新换入商品行价格中位", round(float(rn["price"].median()), 2), "元",
         "上一行这些观测行的 price 中位"),
        ("12-17 广告位行占比", round(share_b * 100, 1), "%",
         "%d/%d 行" % (int((ad_b == 1).sum()), len(b))),
        ("12-17 广告位唯一商品占比", round(float(ad_item.mean()) * 100, 1), "%",
         "%d/%d 个商品（任一行为广告即算）" % (int(ad_item.sum()), len(ad_item))),
        ("12-15 广告位行占比", round(share_a * 100, 1), "%",
         "%d/%d 行" % (int((ad_a == 1).sum()), len(a))),
        ("12-17 观测行价格中位", round(float(b["price"].median()), 2), "元",
         "%d 行" % len(b)),
        ("12-17 重加权后价格加权中位", round(reweighted, 2), "元",
         "把 12-17 的广告行占比按 12-15 的水平重加权（组内分布不变；加权中位=累计权重≥50% 的首个价格）"),
        ("12-15 观测行价格中位", round(float(a["price"].median()), 2), "元",
         "%d 行" % len(a)),
    ]
    return pd.DataFrame([{"对照": "F", "指标": k, "数值": v, "单位": u, "口径": note}
                         for k, v, u, note in rows])


def main():
    os.makedirs(TAB, exist_ok=True)
    obs = ac.load_days()
    waves = wave_rows(obs)
    pairs = pd.concat([
        pair_rows(obs, "taobao", TB_PAIRS, "淘宝"),
        pair_rows(obs, "jd", JD_PAIRS, "京东"),
    ], ignore_index=True)

    support = shift_support_rows(obs)

    waves.to_csv(os.path.join(TAB, "mc_multiday_waves.csv"), index=False,
                 encoding="utf-8-sig", lineterminator="\n")
    pairs.to_csv(os.path.join(TAB, "mc_multiday_pairs.csv"), index=False,
                 encoding="utf-8-sig", lineterminator="\n")
    support.to_csv(os.path.join(TAB, "mc_multiday_shift_support.csv"), index=False,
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
    print()
    print("== F 组构成对照（12-15 11:42 → 12-17 15:31，观测行口径）==")
    print(support[["指标", "数值", "单位"]].to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
