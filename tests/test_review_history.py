"""从公开原始记录独立核对待核清单、补词选择与时间线，不用派生表互相证明。"""
import csv
from collections import defaultdict
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from statistics import median
import sys

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import review_history as review
import config

TABLES = ROOT / "output/tables"
RAW = ROOT / "data/raw_mc"


def records(file):
    with file.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def table(name):
    return records(TABLES / f"mc_review_{name}.csv")


def test_review_funnel_and_layered_pack_decisions():
    rows = table("filter")
    assert [int(r["保留链接数"]) for r in rows] == [893, 609, 87, 56]
    assert sum(int(r["本步排除"]) for r in rows) + 56 == 893
    q = records(TABLES / "mc_price_review.csv")
    ids = {r["item_id"] for r in q}
    assert "1073901645166" not in ids
    assert {r["item_id"] for r in q if r["brand"] == "京东京造" and float(r["spec_value"]) == 18} == {
        "846556037931", "802646662542"}
    assert sum(r["same_shop_title"] == "True" for r in q) == 4
    assert all(r["shop_clean"] for r in q if r["same_shop_title"] == "True")
    flagged = {r["item_id"]: r for r in records(TABLES / "mc_pack_audit.csv")}
    assert len(flagged) == 9
    assert float(flagged["1073901645166"]["total_ml"]) == 1080
    assert not flagged["1078338994515"]["total_ml"]
    assert float(flagged["1025841454928"]["total_ml"]) == 4000


def test_trace_is_complete_including_csv_record_positions():
    traces = table("trace")
    queue = {r["item_id"]: r for r in records(TABLES / "mc_price_review.csv")}
    panel = {r["批次文件"] for r in records(TABLES / "mc_multiday_waves.csv") if r["平台"] == "淘宝"}
    by_key = {(r["source_file"], int(r["csv_record"])): r for r in traces}
    assert len(by_key) == len(traces) == 253
    expected = set()
    for f in records(RAW / "_batches.csv"):
        if f["include"] != "1":
            continue
        name = f["file"]
        rows = records(RAW / name)
        post = name in panel and min(r["collected_at"] for r in rows) > config.DATA_CUTOFF
        for seq, row in enumerate(rows, 2):
            if row["platform"] != "taobao" or row["item_id"] not in queue:
                continue
            if not post and row["collected_at"] > config.DATA_CUTOFF:
                continue
            key = name, seq
            expected.add(key)
            got = by_key[key]
            for col in ("item_id", "keyword", "page", "collected_at", "is_ad", "sales", "title", "shop"):
                assert got[col] == row[col], (key, col)
            assert Decimal(got["price"]) == Decimal(row["price"])
            assert got["阶段"] == ("复检" if post else "基线")
    assert expected == set(by_key)
    for i, candidate in queue.items():
        prices = [Decimal(r["price"]) for r in traces if r["item_id"] == i and r["阶段"] == "基线"]
        assert len(prices) == int(candidate["observations"])
        assert median(prices) == Decimal(candidate["price"])


def test_followup_counts_waves_and_days_separately_without_filling_missing_prices():
    s = {r["item_id"]: r for r in table("followup")}
    visits = table("waves")
    assert len(visits) == len({(r["item_id"], r["批次文件"]) for r in visits}) == 56 * 6
    assert sum(int(r["展示次数"]) for r in visits) == 43
    assert sum(int(r["复采原词数"]) > 0 for r in s.values()) == 16
    assert sum(int(r["再次命中波次"]) > 0 for r in s.values()) == 10
    assert sum(int(r["其中同词波次"]) > 0 for r in s.values()) == 7
    assert sum(r["命中基线固定批"] == "是" for r in s.values()) == 14
    for i in ["1064469831329", "1102176831789"]:
        assert s[i]["观察状态"] == "原词未复采"
    assert s["946327174008"]["再次命中天数"] == "1"
    assert s["946327174008"]["再次命中波次"] == "2"
    dec23 = [r for r in visits if "20261223_" in r["批次文件"]]
    assert len(dec23) == len(s) and all(r["展示次数"] == "0" for r in dec23)
    assert all(not r["展示价中位"] and not r["最低展示价"] and not r["最高展示价"] for r in dec23)
    unseen = [r for r in visits if r["中位价曾展示"] == "否"]
    assert len(unseen) == 1
    case = unseen[0]
    assert case["item_id"] == "983368036129" and case["批次文件"] == "mc_taobao_20261218_cron01.csv"
    assert [float(case[k]) for k in ["最低展示价", "展示价中位", "最高展示价"]] == [8.5, 28.15, 47.8]


def test_status_and_plan_are_not_selected_on_future_prices():
    q = pd.DataFrame({"item_id": ["001", "002", "003"], "title": ["A", "A", "A"],
                      "shop_clean": ["", "", ""], "brand": ["甲"]*3, "spec_value": [1]*3,
                      "unit_count": [5]*3, "watch": [""]*3, "price": [1., 2., 3.], "observations": [1]*3})
    base = q[["item_id", "title", "price"]].assign(keyword=["A", "B", "B"], source_file="base.csv",
             csv_record=[2, 3, 4], platform="taobao", page="1", collected_at=config.DATA_CUTOFF,
             sales="", shop="", is_ad="0")
    post = base.iloc[[0, 1]].copy().assign(keyword=["C", "B"], source_file="post.csv",
                                           collected_at="2026-12-18 12:00:00")
    def compute(frame):
        summary, _, history = review.follow(q, base, [], [("post.csv", frame)])
        return summary, review.search_plan(q, summary, history)
    result, plan = compute(post)
    assert result["观察状态"].tolist() == ["仅其他词命中", "原词再次命中", "原词复采未命中"]
    _, changed = compute(post.assign(price=[100., .5]))
    pd.testing.assert_frame_equal(plan, changed)
    assert set(plan["词组"]) == {"A"}
    with pytest.raises(ValueError, match="无效后续批次"):
        compute(post.assign(collected_at=config.DATA_CUTOFF))
    with pytest.raises(ValueError, match="无效后续批次"):
        compute(post.assign(platform="jd"))
    with pytest.raises(ValueError, match="重复的后续"):
        review.follow(q, base, [], [("post.csv", post)] * 2)


def test_best_set_computes_union_not_sum_and_keeps_ties():
    overlap = {"A": set("abcd"), "B": set("abc"), "C": set("de"), "D": set("ce")}
    assert {words for words, _ in review.best_sets(overlap, 2)} == {("A", "C"), ("A", "D"), ("B", "C")}
    with pytest.raises(ValueError, match="预算"):
        review.best_sets(overlap, 4)


def test_complete_search_budget_and_duplicate_sensitivity():
    target = {r["item_id"] for r in table("followup") if r["复采原词数"] == "0"}
    assert len(target) == 40
    by_word = defaultdict(set)
    for r in table("trace"):
        if r["阶段"] == "基线" and r["item_id"] in target and r["page"] == "1":
            by_word[r["keyword"]].add(r["item_id"])
    all_pairs = {keys: by_word[keys[0]] | by_word[keys[1]] for keys in combinations(sorted(by_word), 2)}
    assert len(all_pairs) == 120
    assert max(map(len, all_pairs.values())) == 24
    assert sum(len(s) == 24 for s in all_pairs.values()) == 1
    plans = table("query_plan")
    two = [r for r in plans if r["可增补词数"] == "2"]
    assert len(two) == 2
    assert {(r["基线覆盖"], r["目标数"]) for r in two} == {("24", "40"), ("22", "38")}
    for r in two:
        keys = tuple(r["词组"].split("、"))
        assert keys == ("咖啡液 18ml", "咖啡液 200ml")
        assert set(r["覆盖商品ID"].split("、")) == all_pairs[keys]
        assert {"1064469831329", "1102176831789"}.issubset(all_pairs[keys])
        assert r["涉及文件"] == "mc_taobao_s2_b03.csv"
    three = [r for r in plans if r["可增补词数"] == "3" and r["计数口径"] == "商品ID"]
    assert len(three) == 2 and all(r["基线覆盖"] == "29" for r in three)


def test_replay_rebuilds_all_pairs_from_raw_including_zero_and_tied_choices():
    ids = {r["item_id"] for r in records(TABLES / "mc_price_review.csv")}
    waves = [w["批次文件"] for w in records(TABLES / "mc_multiday_waves.csv") if w["平台"] == "淘宝"]
    rows = table("replay")
    values = {(r["批次文件"], r["搜索词甲"], r["搜索词乙"]): r for r in rows}
    assert len(values) == len(rows) == 462
    for i, name in enumerate(waves):
        raw = records(RAW / name)
        observed = defaultdict(set)
        for row in raw:
            assert row["page"] == "1"
            observed[row["keyword"]].add(row["item_id"])
        assert len(observed) == 12
        combos = {(a, b): (observed[a] | observed[b]) & ids for a, b in combinations(sorted(observed), 2)}
        best = max(map(len, combos.values()))
        if i == 0:
            training = combos
            choices = {pair for pair, hit in training.items() if len(hit) == best}
            assert choices == {("冷萃咖啡液", "咖啡液"), ("冷萃咖啡液", "浓缩咖啡液")}
        for pair, hits in combos.items():
            data = values[(name, *pair)]
            assert data["基线固定批次"] == waves[0]
            assert data["阶段"] == ("选词" if i == 0 else "复检")
            assert data["基线并列最优"] == ("是" if pair in choices else "否")
            assert int(data["基线两词命中"]) == len(training[pair])
            assert int(data["当次两词上限"]) == best
            assert int(data["全部词命中"]) == len(ids & set.union(*observed.values()))
            assert int(data["两词命中"]) == len(hits)
            assert int(data["其中基线两词也命中"]) == len(hits & training[pair])
            assert data["两词命中ID"] == "、".join(sorted(hits))
            assert data["其中基线两词也命中ID"] == "、".join(sorted(hits & training[pair]))


def test_replay_never_uses_later_hits_to_break_a_training_tie():
    q = pd.DataFrame({"item_id": ["A", "B"]})
    words = sorted(review.panel.TB_WORDS)
    base = pd.DataFrame({"keyword": words, "item_id": ["A", "B"]+["other"]*10,
                         "source_file": "first", "platform": "taobao", "page": "1",
                         "collected_at": config.DATA_CUTOFF})
    post = base.assign(collected_at="2026-12-16 15:30:00", source_file="post")
    changed = post.assign(item_id=["other"]*10 + ["A", "B"])
    def compute(sample):
        return review.replay(q, base, ["first"], [("post", sample)])
    original, new = compute(post), compute(changed)
    assert original["基线并列最优"].equals(new["基线并列最优"])
    result = new[(new["阶段"] == "复检") & (new["基线并列最优"] == "是")].iloc[0]
    assert result["两词命中"] == 0 and result["当次两词上限"] == 2
    with pytest.raises(ValueError, match="齐全"):
        compute(changed.iloc[:-1])
    with pytest.raises(ValueError, match="截止线"):
        compute(post.assign(collected_at=config.DATA_CUTOFF))
    with pytest.raises(ValueError, match="重复"):
        review.replay(q, base, ["first"], [("post", post), ("post", changed)])
