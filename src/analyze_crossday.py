# -*- coding: utf-8 -*-
"""跨天复检（第 1 次）：2026-12-14 → 2026-12-15 的商品复现率与价格漂移。

这个模块解决什么
----------------
主基线（2026-12-14 15:31–16:35，64 分钟）是一个横截面，
它回答不了「这些结论换个时间点还成不成立」。
跨天复检就是拿定时采集的固定 12 个词，在第二天用同一套口径再采一次，
看两件事：
  1) 商品复现率：昨天的商品今天还在不在搜索结果页里；
  2) 匹配商品的跨天价格漂移：还在的那些商品，价格动了多少。

口径纪律
--------
- 只比较两次定时批次的固定 12 词，不与基线窗口里的 48 词混比
  （那是另一个采样框，词不同、页深不同）。
- 解析口径直接复用 build_multichannel.enrich，与主基线完全一致；
  跨天数字与基线数字因此可以并列而不打架。
- 本模块刻意不受 config.DATA_CUTOFF 约束：跨天复检要看的正是
  截止时间之后采到的第二批。基线数字仍只由 DATA_CUTOFF 控制，
  两者互不影响——这一点必须在文档里写明，否则读者会以为
  「基线已经包含了 12-15 的数据」。
- 复现率同时给两个方向：以首日为基数（首日商品里有多少在次日还在）
  与以次日为基数（次日商品里有多少是首日见过的）。
  两个方向数值不同，单说一个会误导，所以表里两列都给。

输出（output/tables/）
  mc_crossday_overall.csv        总体复现率与匹配商品价格漂移汇总
  mc_crossday_by_keyword.csv     逐词复现率与逐词价格中位对比
  mc_crossday_matched_price.csv  匹配商品的逐条跨天价格变化
"""
import os
import sys

import pandas as pd

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SRC_DIR)

import build_multichannel as bm  # noqa: E402  复用建库解析口径

ROOT = os.path.dirname(SRC_DIR)
TAB = os.path.join(ROOT, "output", "tables")

# 跨天复检的两批数据：两次定时采集，词表固定、页深固定、间隔固定
DAY1 = "2026-12-14"
DAY2 = "2026-12-15"
FILES = {
    (DAY1, "taobao"): "mc_taobao_20261214_cron01.csv",
    (DAY2, "taobao"): "mc_taobao_20261215_cron01.csv",
    (DAY1, "jd"): "mc_jd_s1_b01.csv",
    (DAY2, "jd"): "mc_jd_20261215_cron01.csv",
}


def load_days():
    """读全部已登记批次并按解析口径展开，再切成「天 × 平台」。

    走 build_multichannel.load_mc_raw() + enrich() 而不是自己读 CSV：
    这样跨天数字与主基线数字出自同一套解析函数，不会出现
    「同一批数据两个价格」的问题。load_mc_raw 会对未登记文件报错，
    这条纪律跨天复检同样适用。
    """
    obs = bm.enrich(bm.load_mc_raw())
    obs["day"] = obs["collected_at"].str.slice(0, 10)
    return obs


def item_price(df):
    """商品级价格：同一商品在当天各次观测的中位数。

    与 build_multichannel 的商品层口径一致（价格类字段取各次观测中位数），
    不能用 first：同一天里同一商品可能被多个词命中，价格会有差异。
    """
    return df.groupby(["platform", "item_id"])["price"].median()


def day_frame(obs, platform, day):
    """取「某天某平台的指定批次文件」的观测。

    必须按批次文件（wave）取，不能只按天取：12-14 当天既有 48 词的手工批次，
    又有 12 词的定时批次；只按天取会把 48 词混进来，
    「两天的词表一致」这句话就不成立了。
    """
    fn = FILES[(day, platform)]
    return obs[(obs["platform"] == platform) & (obs["wave"] == fn)]


def build_overall(d1, d2, platform):
    """总体复现率 + 匹配商品价格漂移汇总。"""
    s1 = set(d1["item_id"])
    s2 = set(d2["item_id"])
    inter = s1 & s2

    p1 = item_price(d1)
    p2 = item_price(d2)

    rows = []

    def add(metric, value, note):
        rows.append({"指标": metric, "值": value, "说明": note})

    add("平台", "淘宝" if platform == "taobao" else "京东",
        "跨天复检只比较定时批次的固定词表")
    add("首日(%s)观测行数" % DAY1, int(len(d1)), "定时批次原始行数")
    add("次日(%s)观测行数" % DAY2, int(len(d2)), "定时批次原始行数")
    add("首日唯一商品数", int(len(s1)), "按商品ID去重")
    add("次日唯一商品数", int(len(s2)), "按商品ID去重")
    add("两日都出现的商品数", int(len(inter)), "首日集合 ∩ 次日集合")
    add("复现率（首日为基数）", round(len(inter) / len(s1) * 100, 1) if s1 else None,
        "首日商品里有多少在次日还在结果页")
    add("复现率（次日为基数）", round(len(inter) / len(s2) * 100, 1) if s2 else None,
        "次日商品里有多少是首日见过的")
    add("次日新出现的商品数", int(len(s2 - s1)), "首日没采到、次日采到的")
    add("次日未再出现的商品数", int(len(s1 - s2)), "首日采到、次日没再出现的")
    add("复检词数", int(d1["keyword"].nunique()), "两天词表一致")

    # 匹配商品的跨天价格漂移
    # 注意：inter 是 set，迭代顺序不固定，直接遍历会让输出文件行序每次不同
    # （重跑一次 git status 就变脏）。必须排序后再遍历，保证输出可复现。
    drift = []
    for item in sorted(inter):
        a = p1.get((platform, item))
        b = p2.get((platform, item))
        if a is None or b is None or a != a or b != b or a <= 0:
            continue
        drift.append({"item_id": item, "首日价格": float(a), "次日价格": float(b),
                      "绝对变化": round(float(b) - float(a), 2),
                      "相对变化%": round((float(b) - float(a)) / float(a) * 100, 2)})
    if drift:
        dd = pd.DataFrame(drift)
        changed = int((dd["相对变化%"].abs() > 0.01).sum())
        add("匹配商品数", int(len(dd)), "两日都出现且两天都有价格")
        add("匹配商品中价格变过的数量", changed, "相对变化绝对值 > 0.01%")
        add("匹配商品中价格变过的占比%", round(changed / len(dd) * 100, 1), "")
        add("匹配商品相对变化中位%", round(float(dd["相对变化%"].median()), 2),
            "有涨有跌时的中间位置")
        add("匹配商品相对变化绝对值中位%", round(float(dd["相对变化%"].abs().median()), 2),
            "价格动了多少的典型幅度")
        add("匹配商品相对变化绝对值最大%", round(float(dd["相对变化%"].abs().max()), 2), "")
        add("匹配商品首日价格中位", round(float(dd["首日价格"].median()), 2), "")
        add("匹配商品次日价格中位", round(float(dd["次日价格"].median()), 2), "")
    return pd.DataFrame(rows), (pd.DataFrame(drift) if drift else pd.DataFrame())


def build_by_keyword(obs):
    """逐词复现率 + 逐词价格中位对比（两天各一行口径）。"""
    rows = []
    for platform in ["taobao", "jd"]:
        d1 = day_frame(obs, platform, DAY1)
        d2 = day_frame(obs, platform, DAY2)
        if not len(d1) or not len(d2):
            continue
        words = sorted(set(d1["keyword"].unique()) & set(d2["keyword"].unique()))
        for kw in words:
            a = d1[d1["keyword"] == kw]
            b = d2[d2["keyword"] == kw]
            ids1 = set(a["item_id"])
            ids2 = set(b["item_id"])
            inter = ids1 & ids2
            ia = a[a["in_scope"] == 1]
            ib = b[b["in_scope"] == 1]
            m1 = float(a["price"].median()) if a["price"].notna().any() else None
            m2 = float(b["price"].median()) if b["price"].notna().any() else None
            rows.append({
                "平台": "淘宝" if platform == "taobao" else "京东",
                "搜索词": kw,
                "首日商品数": int(len(ids1)),
                "次日商品数": int(len(ids2)),
                "两日都出现": int(len(inter)),
                "复现率（首日为基数）": round(len(inter) / len(ids1) * 100, 1) if ids1 else None,
                "复现率（次日为基数）": round(len(inter) / len(ids2) * 100, 1) if ids2 else None,
                "首日价格中位": round(m1, 2) if m1 is not None else None,
                "次日价格中位": round(m2, 2) if m2 is not None else None,
                "价格中位漂移%": round((m2 - m1) / m1 * 100, 2) if (m1 and m2) else None,
                "首日品类内商品数": int(len(ia)),
                "次日品类内商品数": int(len(ib)),
                "首日品类内价格中位": round(float(ia["price"].median()), 2) if len(ia) else None,
                "次日品类内价格中位": round(float(ib["price"].median()), 2) if len(ib) else None,
                "可信等级": "结论" if platform == "taobao" and len(ids1) >= 40 else "线索",
            })
    return pd.DataFrame(rows)


def main():
    os.makedirs(TAB, exist_ok=True)
    obs = load_days()

    d1 = day_frame(obs, "taobao", DAY1)
    d2 = day_frame(obs, "taobao", DAY2)
    overall, matched = build_overall(d1, d2, "taobao")
    by_kw = build_by_keyword(obs)

    overall.to_csv(os.path.join(TAB, "mc_crossday_overall.csv"), index=False,
                   encoding="utf-8-sig", lineterminator="\n")
    by_kw.to_csv(os.path.join(TAB, "mc_crossday_by_keyword.csv"), index=False,
                 encoding="utf-8-sig", lineterminator="\n")
    if len(matched):
        matched.to_csv(os.path.join(TAB, "mc_crossday_matched_price.csv"), index=False,
                       encoding="utf-8-sig", lineterminator="\n")

    print("== 跨天复检总体（%s → %s，淘宝定时批次）==" % (DAY1, DAY2))
    print(overall.to_string(index=False))
    print()
    print("== 逐词 ==")
    cols = ["平台", "搜索词", "首日商品数", "次日商品数", "两日都出现",
            "复现率（首日为基数）", "复现率（次日为基数）",
            "首日价格中位", "次日价格中位", "价格中位漂移%"]
    print(by_kw[cols].to_string(index=False))
    tb = by_kw[by_kw["平台"] == "淘宝"]
    if len(tb):
        r = tb["复现率（次日为基数）"]
        print()
        print("淘宝逐词复现率（次日为基数）：最低 %.1f%% / 最高 %.1f%%" % (r.min(), r.max()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
