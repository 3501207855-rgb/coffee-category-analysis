"""冻结候选后追踪搜索页能否再见。分母分开计，未命中不补价，不把换词当成下架。"""
from itertools import combinations
from math import comb
from pathlib import Path

import pandas as pd

import build_multichannel as bm
import config
import panel

TABLES = Path(__file__).resolve().parents[1] / "output/tables"


def prepare(raw):
    """只跟踪淘宝。波次须完整落在截止线之后，跨线采集批次不能与自身比较。"""
    frame = raw.loc[raw.platform.eq("taobao")].copy()
    frame["wave"] = frame["source_file"]
    # 记录号按原始 CSV 数据记录的顺序计数（表头为 1），在过滤 ID 前生成。
    frame["csv_record"] = frame.groupby("source_file", sort=False).cumcount() + 2
    frame["price"] = pd.to_numeric(frame.price, errors="raise")
    audit = panel.catalog(frame)
    cutoff = pd.Timestamp(config.DATA_CUTOFF)
    baseline = config.slice_by_cutoff(frame)
    fixed = audit.loc[audit["进入面板"].eq("是")].copy()
    pre = fixed.loc[pd.to_datetime(fixed["末条时间"]) <= cutoff, "批次文件"].tolist()
    later = fixed.loc[pd.to_datetime(fixed["首条时间"]) > cutoff, "批次文件"].tolist()
    if not pre or not later:
        raise ValueError("需要截止时点前后的完整淘宝波次")
    post = frame[frame.wave.isin(later)]
    return baseline, pre, [(fn, post[post.wave.eq(fn)]) for fn in later]


def price_fields(frame):
    """偶数行的中位数未必是某次展示过的价格。未出现的波次只保留 0 行。"""
    if frame.empty:
        return {"展示次数": 0, "最低展示价": None, "最高展示价": None, "展示价中位": None,
                "中位价曾展示": "无记录"}
    prices = frame.price
    median = round(float(prices.median()), 4)
    return {"展示次数": len(prices), "最低展示价": prices.min(), "最高展示价": prices.max(),
            "展示价中位": median, "中位价曾展示": "是" if prices.round(4).eq(median).any() else "否"}


def trace(frame, queue, reference, phase):
    """可反查每个候选的原始行。ID 一律作为字符串保留。"""
    rows = frame.loc[frame.item_id.isin(queue.item_id)].copy()
    rows["阶段"] = phase
    rows["基线同词"] = ["是" if (i, k) in reference else "否" for i, k in zip(rows.item_id, rows.keyword)]
    title = queue.set_index("item_id").title
    rows["标题同基线"] = rows.title.eq(rows.item_id.map(title)).map({True: "是", False: "否"})
    return rows[["item_id", "阶段", "source_file", "csv_record", "collected_at", "keyword",
                 "page", "price", "is_ad", "基线同词", "标题同基线", "sales", "shop", "title"]]


def follow(queue, base, pre_files, post_waves):
    if queue.item_id.duplicated().any() or queue.empty:
        raise ValueError("核价清单必须包含唯一且非空的链接")
    if not post_waves:
        raise ValueError("没有可供比较的后续波次")
    base = base.loc[base.platform.eq("taobao") & base.item_id.isin(queue.item_id)].copy()
    groups = {i: g for i, g in base.groupby("item_id")}
    if set(groups) != set(queue.item_id):
        raise ValueError("候选缺少对应的淘宝基线记录")
    seen_words = set(zip(base.item_id, base.keyword))
    pre_panel = set(base.loc[base.source_file.isin(pre_files), "item_id"])
    sources = [trace(base, queue, seen_words, "基线")]
    waves = []
    for name, wave in post_waves:
        if (wave.empty or not wave.platform.eq("taobao").all()
                or not wave.source_file.eq(name).all()
                or config.observation_times(wave.collected_at).min() <= pd.Timestamp(config.DATA_CUTOFF)):
            raise ValueError(f"无效后续批次 {name}")
        notes = trace(wave, queue, seen_words, "复检")
        sources.append(notes)
        waves.append((name, wave.collected_at.min(), set(wave.keyword),
                      {i: g for i, g in notes.groupby("item_id")}))
    names = [w[0] for w in waves]
    if len(set(names)) != len(names):
        raise ValueError("重复的后续批次")
    visits, summary = [], []
    for row in queue.itertuples(index=False):
        before = groups[row.item_id]
        ref = set(before.keyword)
        base_stats = price_fields(before)
        if abs(base_stats["展示价中位"] - row.price) > 1e-7 or len(before) != row.observations:
            raise ValueError(f"基线展示与清单不符 {row.item_id}")
        hits = []
        covered = set()
        for name, stamp, words, lookup in waves:
            revisited = ref & words
            covered.update(revisited)
            later = lookup.get(row.item_id, before.iloc[:0])
            repeated = set(later.keyword) & ref
            rec = {"item_id": row.item_id, "批次文件": name, "波次开始": stamp, "复采原词数": len(revisited),
                   "同词再次命中数": len(repeated), "命中搜索词": "、".join(sorted(set(later.keyword))),
                   "同词搜索词": "、".join(sorted(repeated)), **price_fields(later)}
            if not later.empty:
                hits.append(rec)
            visits.append(rec)
        nw = sum(h["同词再次命中数"] > 0 for h in hits)
        summary.append({
            "item_id": row.item_id, "品牌": row.brand, "单件毫升": row.spec_value, "总件数": row.unit_count,
            "基线展示中位": row.price, "基线中位曾展示": base_stats["中位价曾展示"],
            "命中基线固定批": "是" if row.item_id in pre_panel else "否",
            "基线搜索词": "、".join(sorted(ref)), "复采原词": "、".join(sorted(covered)),
            "复采原词数": len(covered), "后续完整波次": len(waves),
            "再次命中波次": len(hits), "其中同词波次": nw,
            "再次命中天数": len({h["波次开始"][:10] for h in hits}),
            "后续展示行数": sum(h["展示次数"] for h in hits),
            "波次内多价次数": sum(h["最低展示价"] != h["最高展示价"] for h in hits),
            "最近命中波次": hits[-1]["波次开始"] if hits else "",
            "观察状态": ("原词再次命中" if nw else "仅其他词命中" if hits else
                        "原词复采未命中" if covered else "原词未复采"),
            "核查提示": row.watch,
        })
    data = pd.concat(sources, ignore_index=True)
    data = data.sort_values(["item_id", "collected_at", "source_file", "csv_record"], kind="stable")
    return pd.DataFrame(summary), pd.DataFrame(visits), data


def best_sets(words, budget):
    """完整枚举。每个搜索词成本相同，每个目标最多计一次，保留全部并列组合。"""
    if not 1 <= budget <= min(len(words), 3):
        raise ValueError("本次补词预算为 1 至 3 个不同的词，且不能超过可选词数")
    best, choices = -1, []
    for selected in combinations(sorted(words), budget):
        covered = set().union(*(words[w] for w in selected))
        if len(covered) > best:
            best, choices = len(covered), []
        if len(covered) == best:
            choices.append((selected, covered))
    return choices


def search_plan(queue, summary, history):
    """回看原词从未复采的链接，只用基线第一页的命中关系，不看后续价格或是否再见。"""
    target = set(summary.loc[summary["复采原词数"].eq(0), "item_id"])
    data = history.loc[history["阶段"].eq("基线") & history.item_id.isin(target)
                       & history.page.astype(str).eq("1")]
    by_word = {word: set(group.item_id) for word, group in data.groupby("keyword")}
    rows = []
    for grouping in ("商品ID", "同店同标题合并"):
        # 店名缺失的记录不能相互合并。店名和标题只是排查重复工作的线索。
        keys = {r.item_id: (("店名标题", r.shop_clean, r.title)
                           if grouping != "商品ID" and pd.notna(r.shop_clean) and r.shop_clean
                           else ("链接", r.item_id)) for r in queue.itertuples()}
        possibilities = {w: {keys[i] for i in ids} for w, ids in by_word.items()}
        denominator = len({keys[i] for i in target})
        for budget in range(1, min(len(possibilities), 3) + 1):
            choices = best_sets(possibilities, budget)
            for words, hits in choices:
                ids = set().union(*(by_word[w] for w in words))
                records = data[data.keyword.isin(words)]
                rows.append({
                    "计数口径": grouping, "可增补词数": budget, "备选词数": len(possibilities),
                    "遍历组合数": comb(len(possibilities), budget), "并列最优组合数": len(choices),
                    "词组": "、".join(words), "目标数": denominator, "基线覆盖": len(hits),
                    "基线未覆盖": denominator - len(hits), "基线覆盖率%": round(100 * len(hits) / denominator, 2),
                    "基线涉及批次数": records.source_file.nunique(),
                    "涉及文件": "、".join(sorted(set(records.source_file))),
                    "覆盖商品ID": "、".join(sorted(ids)),
                })
    columns = ["计数口径", "可增补词数", "备选词数", "遍历组合数", "并列最优组合数", "词组",
               "目标数", "基线覆盖", "基线未覆盖", "基线覆盖率%", "基线涉及批次数", "涉及文件", "覆盖商品ID"]
    return pd.DataFrame(rows, columns=columns)


def replay(queue, base, pre_files, post_waves):
    """回放固定词而非未复采的增补词。选词、基准 ID 均只看截止前最后一个完整波次。"""
    candidates = set(queue.item_id)
    if not candidates or len(candidates) != len(queue) or not pre_files or not post_waves:
        raise ValueError("回放需要唯一候选清单、基线词表和后续波次")
    source = base[base.source_file.isin(pre_files)]
    if not set(source.source_file) == set(pre_files):
        raise ValueError("基线固定批次不完整")
    # 不依赖输入文件或行的顺序，时间相同以文件名打破平局。
    reference = max((g.collected_at.max(), name) for name, g in source.groupby("source_file"))[1]
    first = source[source.source_file.eq(reference)]
    cutoff = pd.Timestamp(config.DATA_CUTOFF)
    if config.observation_times(first.collected_at).max() > cutoff:
        raise ValueError("选词波次越过截止线")
    design = sorted(panel.TB_WORDS)
    pairs = list(combinations(design, 2))

    def hits(frame, name):
        if (frame.empty or not frame.platform.eq("taobao").all() or
                not frame.source_file.eq(name).all() or panel.cells(frame) != panel.DESIGN["taobao"]):
            raise ValueError(f"固定词回放只能使用齐全的淘宝词页 {name}")
        ids = {word: set(s.item_id) & candidates for word, s in frame.groupby("keyword")}
        return {pair: ids[pair[0]] | ids[pair[1]] for pair in pairs}

    before = hits(first, reference)
    largest = max(map(len, before.values()))
    frozen = {pair for pair in pairs if len(before[pair]) == largest}
    rows, seen = [], set()
    for name, wave in [(reference, first), *post_waves]:
        if name in seen or (name != reference and config.observation_times(wave.collected_at).min() <= cutoff):
            raise ValueError(f"重复或早于截止线的回放波次 {name}")
        seen.add(name)
        current = hits(wave, name)
        full = set().union(*current.values())
        # 「当次上限」仅用于比较。后续任何波次的最佳词都不能反过来更新 frozen。
        upper = max(map(len, current.values()))
        for pair in pairs:
            ids = current[pair]
            found = ids & before[pair]
            rows.append({
                "基线固定批次": reference, "阶段": "选词" if name == reference else "复检",
                "搜索词甲": pair[0], "搜索词乙": pair[1], "基线并列最优": "是" if pair in frozen else "否",
                "基线两词命中": len(before[pair]), "批次文件": name, "波次开始": wave.collected_at.min(),
                "候选总数": len(candidates), "全部词命中": len(full), "当次两词上限": upper,
                "两词命中": len(ids), "其中基线两词也命中": len(found),
                "两词命中ID": "、".join(sorted(ids)), "其中基线两词也命中ID": "、".join(sorted(found)),
            })
    return pd.DataFrame(rows).sort_values(["波次开始", "批次文件", "搜索词甲", "搜索词乙"], ignore_index=True)


def main():
    queue = pd.read_csv(TABLES / "mc_price_review.csv", dtype={"item_id": str}, keep_default_na=False)
    inputs = prepare(bm.load_mc_raw())
    summary, waves, history = follow(queue, *inputs)
    fixed = replay(queue, *inputs)
    plan = search_plan(queue, summary, history)
    for name, data in [("mc_review_followup", summary), ("mc_review_waves", waves),
                       ("mc_review_trace", history), ("mc_review_query_plan", plan),
                       ("mc_review_replay", fixed)]:
        data.to_csv(TABLES / f"{name}.csv", encoding="utf-8-sig", index=False, lineterminator="\n")
        print(name, len(data))


if __name__ == "__main__":
    main()
