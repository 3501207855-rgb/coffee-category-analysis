# -*- coding: utf-8 -*-
"""按批次登记和固定词页生成面板。历史编号只用于引用，不能决定准入。"""
import os
import sys

import pandas as pd

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SRC_DIR)

import panel
import composition
import analyze_crossday as ac  # noqa: E402
import analyze_effect_separation as aes  # noqa: E402

ROOT = os.path.dirname(SRC_DIR)
TAB = os.path.join(ROOT, "output", "tables")

# 旧版对照号已被文档引用。固定这批 ID 的映射，后续新增或缺失波次不重排旧编号。
LEGACY = {
    "TB": ("20261214_01", "20261215_01", "20261215_02", "20261217_01",
           "20261218_01", "20261219_01", "20261223_01"),
    "JD": ("20261215_01", "20261217_01", "20261218_01", "20261219_01",
           "20261222_01", "20261223_01"),
}


def wave_key(filename):
    match = panel.CRON.fullmatch(filename)
    return f"{match[2]}_{match[3]}"


# 锚定组：字母沿用 3.8 分离对照的说法，键为（前侧文件, 后侧文件）
TB_ANCHORED = {
    ("mc_taobao_20261214_cron01.csv", "mc_taobao_20261215_cron01.csv"): "D",
    ("mc_taobao_20261214_cron01.csv", "mc_taobao_20261215_cron02.csv"): "H",
    ("mc_taobao_20261214_cron01.csv", "mc_taobao_20261217_cron01.csv"): "E",
    ("mc_taobao_20261215_cron01.csv", "mc_taobao_20261215_cron02.csv"): "A",
    ("mc_taobao_20261215_cron01.csv", "mc_taobao_20261217_cron01.csv"): "F",
    ("mc_taobao_20261215_cron02.csv", "mc_taobao_20261217_cron01.csv"): "G",
}
JD_ANCHORED = {
    ("mc_jd_20261215_cron01.csv", "mc_jd_20261217_cron01.csv"): "JD",
}

# 构成对照块：(组别, 前侧文件, 后侧文件, 后侧标签前缀, 前侧标签前缀, 平台键)
# 平台键用 obs 里的英文值（taobao/jd），中文名只出现在打印与口径说明里。
SUPPORT_BLOCKS = [
    ("F", "mc_taobao_20261215_cron01.csv", "mc_taobao_20261217_cron01.csv",
     "12-17", "12-15", "taobao"),
    ("N", "mc_taobao_20261214_cron01.csv", "mc_taobao_20261219_cron01.csv",
     "12-19", "12-14", "taobao"),
    ("J", "mc_jd_20261215_cron01.csv", "mc_jd_20261222_cron01.csv",
     "JD 12-22", "JD 12-15", "jd"),
    ("T", "mc_taobao_20261217_cron01.csv", "mc_taobao_20261223_cron01.csv",
     "12-23", "12-17", "taobao"),
    ("K", "mc_jd_20261222_cron01.csv", "mc_jd_20261223_cron01.csv",
     "JD 12-23", "JD 12-22", "jd"),
]


def all_pairs(waves, anchored, prefix):
    """同一平台内全部波次两两对照；锚定组保留字母，其余用对照号。"""
    out = []
    from itertools import combinations
    old = {pair: f"{prefix}-{i:02d}" for i, pair in enumerate(combinations(LEGACY[prefix], 2), 1)}
    for i in range(len(waves)):
        for j in range(i + 1, len(waves)):
            l1, f1 = waves[i]
            l2, f2 = waves[j]
            k1, k2 = wave_key(f1), wave_key(f2)
            pid = old.get((k1, k2), f"{prefix}-{k1}-{k2}")
            gid = anchored.get((f1, f2), pid)
            out.append((l1, f1, l2, f2, gid, pid))
    return out


def clock_diff_hours(t1, t2):
    """两个时刻的钟点差（取一天内的最短距离，小时）。"""
    m1 = t1.hour * 60 + t1.minute
    m2 = t2.hour * 60 + t2.minute
    d = abs(m1 - m2)
    d = min(d, 1440 - d)
    return round(d / 60.0, 1)


def wave_rows(obs, audit):
    rows = []
    for platform, name in panel.NAMES.items():
        waves = panel.eligible(audit, platform)
        for label, fn in waves:
            sub = obs[(obs["platform"] == platform) & (obs["wave"] == fn)]
            if not len(sub):
                raise ValueError(f"缺少波次 {fn}")
            ins = sub[sub["in_scope"] == 1]
            scoped = composition.per_link(sub, scoped=True)
            ad = pd.to_numeric(sub["is_ad"], errors="coerce").fillna(0)
            rows.append({
                "平台": name,
                "采样日": label.split(" ")[0],
                "标签": label,
                "批次文件": fn,
                "首条时间": str(sub["collected_at"].min())[:19],
                "末条时间": str(sub["collected_at"].max())[:19],
                "观测行数": int(len(sub)),
                "唯一商品数": int(sub["item_id"].nunique()),
                "品类内商品数": len(scoped),
                "链接价格中位": composition.median(composition.per_link(sub)),
                "品类内链接价格中位": composition.median(scoped),
                "价格中位": round(float(sub["price"].median()), 2),
                "品类内价格中位": round(float(ins["price"].median()), 2) if len(ins) else None,
                "广告位占比%": round(float(ad.mean()) * 100, 1),
            })
    return pd.DataFrame(rows)


def pair_rows(obs, platform, pairs, platform_name):
    rows = []
    for lab1, f1, lab2, f2, gid, pid in pairs:
        sub1 = obs[(obs["platform"] == platform) & (obs["wave"] == f1)]
        sub2 = obs[(obs["platform"] == platform) & (obs["wave"] == f2)]
        if not len(sub1) or not len(sub2):
            raise ValueError(f"缺少对照波次 {pid}")
        res = aes.compare(obs, f1, f2)
        if res is None:
            raise ValueError(f"无法计算 {pid}")
        t1 = pd.Timestamp(sub1["collected_at"].min())
        t2 = pd.Timestamp(sub2["collected_at"].min())

        p1 = ac.item_price(sub1)
        p2 = ac.item_price(sub2)
        inter = p1.index.intersection(p2.index)
        rel = ((p2[inter] - p1[inter]) / p1[inter] * 100).dropna()
        changed = int(rel.round(9).ne(0).sum())
        big = int(rel.abs().round(9).gt(30).sum())

        row = {
            "对照号": pid,
            "组别": gid,
            "前侧批次": f1, "后侧批次": f2, "匹配展示价变化ID数": changed,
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


def shift_support_rows(obs, pairs):
    """构成对照：换入商品与广告位占比。

    用来回答「后侧的中位价抬升是不是同一批商品在普遍调价」：
    - 匹配商品与新换入商品各自的观测行价格中位；
    - 广告位占比的观测行口径与唯一商品口径；
    - 把后侧的广告行占比按前侧水平重加权后，整体加权中位还能降多少。
    这是观测行口径的构成对照，不是正式的贡献分解模型。
    """
    rows = []
    # 五个历史案例中的字母与效应表的组别不完全对应。跨表只按两侧批次找对照号。
    ids = pairs.set_index(["前侧批次", "后侧批次"], verify_integrity=True)["对照号"]
    for gid, fa, fb, post_pfx, pre_pfx, platform in SUPPORT_BLOCKS:
        a = obs[(obs["platform"] == platform) & (obs["wave"] == fa)].copy()
        b = obs[(obs["platform"] == platform) & (obs["wave"] == fb)].copy()
        if not len(a) or not len(b):
            continue
        matched = set(b["item_id"]) & set(a["item_id"])
        new = set(b["item_id"]) - set(a["item_id"])
        rb = b[b["item_id"].isin(matched)]
        rn = b[b["item_id"].isin(new)]
        ad_a = pd.to_numeric(a["is_ad"], errors="coerce").fillna(0)
        ad_b = pd.to_numeric(b["is_ad"], errors="coerce").fillna(0)
        share_a = float(ad_a.mean())
        share_b = float(ad_b.mean())
        reweighted = composition.reweight_ads(a, b)
        ad_item = b.groupby("item_id")["is_ad"].apply(
            lambda s: (pd.to_numeric(s, errors="coerce").fillna(0) > 0).any())
        items = [
            (post_pfx + " 匹配商品观测行数", len(rb), "行",
             post_pfx + " 观测行里 item_id 出现在前侧批次的"),
            (post_pfx + " 匹配商品行价格中位", round(float(rb["price"].median()), 2), "元",
             "上一行这些观测行的 price 中位"),
            (post_pfx + " 新换入商品数", len(new), "个",
             post_pfx + " 唯一商品 − 前侧唯一商品"),
            (post_pfx + " 新换入商品观测行数", len(rn), "行",
             post_pfx + " 观测行里 item_id 未出现在前侧批次的"),
            (post_pfx + " 新换入商品行价格中位", round(float(rn["price"].median()), 2), "元",
             "上一行这些观测行的 price 中位"),
            (post_pfx + " 广告位行占比", round(share_b * 100, 1), "%",
             "%d/%d 行" % (int((ad_b == 1).sum()), len(b))),
            (post_pfx + " 广告位唯一商品占比", round(float(ad_item.mean()) * 100, 1), "%",
             "%d/%d 个商品（任一行为广告即算）" % (int(ad_item.sum()), len(ad_item))),
            (pre_pfx + " 广告位行占比", round(share_a * 100, 1), "%",
             "%d/%d 行" % (int((ad_a == 1).sum()), len(a))),
            (post_pfx + " 观测行价格中位", round(float(b["price"].median()), 2), "元",
             "%d 行" % len(b)),
            (post_pfx + " 重加权后价格加权中位", round(reweighted, 2), "元",
             "把后侧的广告行占比按前侧水平重加权（组内分布不变；加权中位=累计权重≥50% 的首个价格）"),
            (pre_pfx + " 观测行价格中位", round(float(a["price"].median()), 2), "元",
             "%d 行" % len(a)),
        ]
        for k, v, u, note in items:
            rows.append({"对照号": ids.at[(fa, fb)], "对照": gid, "指标": k,
                         "数值": v, "单位": u, "口径": note})
    return pd.DataFrame(rows)


def main():
    os.makedirs(TAB, exist_ok=True)
    obs = ac.load_days()
    audit = panel.catalog(obs)
    waves = wave_rows(obs, audit)
    tb = panel.eligible(audit, "taobao")
    jd = panel.eligible(audit, "jd")
    pairs = pd.concat([
        pair_rows(obs, "taobao", all_pairs(tb, TB_ANCHORED, "TB"), "淘宝"),
        pair_rows(obs, "jd", all_pairs(jd, JD_ANCHORED, "JD"), "京东"),
    ], ignore_index=True)
    accepted = obs[obs.wave.isin(waves["批次文件"])]
    support = shift_support_rows(accepted, pairs)
    links, diagnostics = composition.all_comparisons(accepted, pairs)
    for name, data in [
        ("mc_multiday_eligibility", audit), ("mc_page_overlap", panel.page_audit(obs)),
        ("mc_multiday_composition", links), ("mc_multiday_sensitivity", diagnostics)
    ]:
        data.to_csv(os.path.join(TAB, name + ".csv"), index=False,
                    encoding="utf-8-sig", lineterminator="\n")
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
    show = ["对照号", "组别", "平台", "前侧", "后侧", "相隔小时", "时刻差小时", "词数",
            "逐词价格中位漂移绝对值中位%", "逐词价格中位漂移中位%",
            "复现率（前侧为基数）", "复现率（后侧为基数）",
            "匹配商品相对变化绝对值中位%"]
    print(pairs[show].to_string(index=False))
    print()
    print("== 构成对照（匹配 / 新换入 / 广告位重加权，观测行口径）==")
    print(support[["对照", "指标", "数值", "单位"]].to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
