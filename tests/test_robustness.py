# -*- coding: utf-8 -*-
"""H7 留一法稳健性、同口径漂移对照、天/时刻分离检验的单元测试。

这批测试守三类风险：
  1) 留一法被"简化"成在成品表上删行——那会漏掉商品聚合、关键词分层、
     整族 BH-FDR 三处必须重建的环节，数字会假稳；
  2) 同口径漂移对照被当成两个不同口径的数字直接比大小；
  3) 分离检验在缺批次时编造数字，或把量级对照说成统计推断。
"""
import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import analyze_demand as ad  # noqa: E402
import analyze_drift_caliber as adc  # noqa: E402
import analyze_h7_robustness as ahr  # noqa: E402
import build_multichannel as bm  # noqa: E402
import config  # noqa: E402

TAB = os.path.join(ROOT, "output", "tables")


def _read_tab(name):
    """读 output/tables 下的结果表；缺产物直接失败（不静默 skip）。"""
    p = os.path.join(TAB, name)
    assert os.path.exists(p), "%s 不存在，请先跑 run_pipeline.py" % name
    return pd.read_csv(p, encoding="utf-8-sig")


def _read_proc(name):
    """读 data/processed 下的商品层/观测层表；缺产物直接失败。"""
    p = os.path.join(ROOT, "data", "processed", name)
    assert os.path.exists(p), "data/processed/%s 不存在，请先跑 run_pipeline.py" % name
    return pd.read_csv(p, encoding="utf-8-sig")


# ---------------------------------------------------------------- 留一法

def test_h7_leave_one_out_covers_every_batch():
    """基线的每一个批次都必须被留出过一次，否则留一法没覆盖全。"""
    d = _read_tab("mc_h7_leave_one_batch_out.csv")
    loo = d[d["折类型"] == "留一"]
    obs = _read_proc("mc_obs.csv")
    waves = set(obs["wave"].unique())
    assert set(loo["留出批次"]) == waves, "留一折未覆盖全部批次"
    assert len(loo) == len(waves)


def test_h7_leave_one_out_rebuilds_instead_of_filtering():
    """每折的样本量必须真的会变——只在成品表删行不会改变商品层聚合结果。

    这条测试是反退化护栏：如果有人把留一法改成"从 mc_inscope.csv 删行"，
    样本量会全都不变，这条测试立刻失败。
    """
    d = _read_tab("mc_h7_leave_one_batch_out.csv")
    loo = d[d["折类型"] == "留一"]
    assert loo["H7样本量"].nunique() > 1, "留一后样本量完全没变，说明没有重建商品层"
    # 删掉京东批次不应影响淘宝侧的 H7（它不参与淘宝口径）
    jd = loo[loo["留出批次"] == "mc_jd_s1_b01.csv"]
    assert len(jd) == 1
    full = d[d["折类型"] == "全样本"].iloc[0]
    assert int(jd["H7样本量"].iloc[0]) == int(full["H7样本量"])


def test_h7_full_sample_matches_main_pipeline():
    """全样本那一折必须与主链路的 mc_segment_tests.csv 完全一致。

    不一致说明留一法用了另一套重建逻辑，结论不可比。
    """
    d = _read_tab("mc_h7_leave_one_batch_out.csv")
    full = d[d["折类型"] == "全样本"].iloc[0]
    ref = _read_tab("mc_segment_tests.csv")
    h7 = ref[ref["假设"] == "H7"].iloc[0]
    assert abs(float(full["H7_p值"]) - float(h7["p值"])) < 1e-12
    assert abs(float(full["H7_FDR_q值"]) - float(h7["FDR_q值"])) < 1e-12


def test_h7_effect_size_ci_is_reported_and_crosses_zero():
    """效应量必须带分层 bootstrap 区间，且本轮结论是区间跨零。

    区间跨零是"H7 不稳定"的证据，必须写进表里而不是省略。
    """
    d = _read_tab("mc_h7_leave_one_batch_out.csv")
    full = d[d["折类型"] == "全样本"].iloc[0]
    lo = float(full["H7_效应量r_CI95下"])
    hi = float(full["H7_效应量r_CI95上"])
    assert lo < 0 < hi, "本轮 H7 的效应量区间应跨零，实际 [%.3f, %.3f]" % (lo, hi)


def test_h7_effective_folds_exclude_uninformative_batches():
    """15 折里有 3 折留出后与全样本完全相同，有效折是 12 折，4/12 不通过。"""
    d = _read_tab("mc_h7_leave_one_batch_out.csv")
    loo = d[d["折类型"] == "留一"]
    eff = loo[loo["是否有效折"] == "是"]
    noop = loo[loo["是否有效折"] == "否"]
    assert len(eff) == 12, "有效折应为 12，实际 %d" % len(eff)
    assert set(noop["留出批次"]) == {
        "mc_jd_s1_b01.csv", "mc_taobao_s3_b10.csv", "mc_taobao_s3_b11.csv"}
    assert int((eff["H7_判定"] == "未通过FDR").sum()) == 4


def test_h7_leave_one_out_has_unstable_folds():
    """留一法必须能检出"有折不通过"——若全部通过就说明检验没起作用。"""
    d = _read_tab("mc_h7_leave_one_batch_out.csv")
    loo = d[d["折类型"] == "留一"]
    n_fail = int((loo["H7_判定"] == "未通过FDR").sum())
    assert n_fail > 0, "留一法没有任何一折不通过，判定可能没真正重算"


def test_h7_rebuild_function_is_reusable():
    """rebuild() 必须能从观测级表重建出假设族，而不是直接吃成品表。"""
    obs = bm.enrich(bm.load_mc_raw())
    obs = config.slice_by_cutoff(obs)
    sub = obs[obs["wave"] != "mc_taobao_s2_b07.csv"]
    tb, kw, tests = ahr.rebuild(sub)
    assert "H7" in set(tests["假设"])
    assert "tier" in kw.columns
    assert len(tb) > 0


# ---------------------------------------------------------------- 同口径漂移

def test_drift_caliber_uses_one_metric_for_all_comparable_rows():
    """可比的行必须用同一个度量公式，否则比大小没有意义。"""
    d = _read_tab("mc_drift_caliber.csv")
    comparable = d[d["口径"].str.startswith(("S1", "S2", "D "))]
    metrics = set(comparable["度量口径"])
    assert len(metrics) == 1, "可比的行用了不同度量：%s" % metrics
    assert "两点相对变化" in list(metrics)[0]


def test_drift_caliber_old_caliber_row_is_marked_incomparable():
    """旧口径（极差）那一行必须明确标注不可直接比大小。"""
    d = _read_tab("mc_drift_caliber.csv")
    old = d[d["口径"].str.startswith("旧口径")]
    assert len(old) == 1
    assert "口径不同" in str(old.iloc[0]["度量口径"])
    # 旧口径的行数必须与可比行区分开，不能混进同一批
    assert not str(old.iloc[0]["度量口径"]).startswith("逐词价格中位两点相对变化")


def test_drift_caliber_uses_the_same_twelve_words():
    """跨天与同日的行必须用同一批 12 个词，否则量级不可比。"""
    d = _read_tab("mc_drift_caliber.csv")
    rows = d[d["口径"].str.startswith(("S1b", "S2", "D "))]
    assert set(rows["词数"]) == {12}


def test_drift_caliber_crossday_row_is_named_d():
    """跨天行必须叫 D（与 3.8 / 3.9 的 D 组同名），不能占用缺批次的 C。"""
    d = _read_tab("mc_drift_caliber.csv")
    names = [str(x) for x in d["口径"]]
    assert any(x.startswith("D 跨天") for x in names)
    assert not any(x.startswith("C 跨天") for x in names)


def test_chronological_drift_matches_actual_timestamps_and_words():
    detail = _read_tab("mc_drift_caliber_detail.csv")
    first = _read_tab("mc_drift_caliber_firstlast.csv").set_index("搜索词")
    assert (pd.to_datetime(detail["前侧时间"]) < pd.to_datetime(detail["后侧时间"])).all()
    assert first.loc["咖啡液", "前侧批次"] == "mc_taobao_d1.csv"
    assert first.loc["咖啡液", "后侧批次"] == "mc_taobao_20261214_cron01.csv"
    d = _read_tab("mc_drift_caliber.csv")
    same = d.loc[d["口径"].str.startswith("S1 ")].iloc[0]
    over = detail["相对变化%"].abs() > 5
    assert same["超5%的对照数"] == over.sum() == 19
    assert same["漂移>5%的词数"] == detail.loc[over, "搜索词"].nunique() == 8
    assert same["对照数"] == len(detail) == 41
    assert same["漂移绝对值中位%"] == 4.66
    assert round(first["相对变化%"].abs().median(), 2) == 5.40
    assert d.loc[d["口径"].str.startswith("D "), "漂移绝对值中位%"].iloc[0] == 12.46


def test_drift_caliber_word_list_is_the_crossday_panel():
    """参与对照的词表必须就是跨天复检用的那 12 个词。"""
    assert len(adc.CROSSDAY_WORDS) == 12
    assert len(set(adc.CROSSDAY_WORDS)) == 12
    ck = _read_tab("mc_crossday_by_keyword.csv")
    tb = set(ck[ck["平台"] == "淘宝"]["搜索词"])
    assert tb == set(adc.CROSSDAY_WORDS)


# ---------------------------------------------------------------- 分离检验

def test_separation_table_has_four_groups():
    d = _read_tab("mc_effect_separation.csv")
    assert set(d["对比组"]) == {"A", "B", "C", "D"}


def test_separation_missing_batches_are_not_invented():
    """缺批次时必须留空并写明"缺批次，尚未采集"，不许编数字。"""
    d = _read_tab("mc_effect_separation.csv").set_index("对比组")
    for gid in ["B", "C"]:
        row = d.loc[gid]
        assert pd.isna(row["逐词价格中位漂移绝对值中位%"]), \
            "%s 组缺批次却填了数字" % gid
        assert "缺批次，尚未采集" in str(row["说明"])


def test_separation_available_groups_have_consistent_word_count():
    """A、D 两组的可比词数必须一致（同一批 12 词），否则不可横向比。"""
    d = _read_tab("mc_effect_separation.csv").set_index("对比组")
    a = d.loc["A"]
    dd = d.loc["D"]
    assert int(a["可比词数"]) == int(dd["可比词数"]) == 12
    assert float(dd["逐词价格中位漂移绝对值中位%"]) > float(a["逐词价格中位漂移绝对值中位%"])


def test_separation_time_gap_description_is_accurate():
    """D 组相隔近 19 小时（16:33 vs 11:42），不能写成"近 5 小时"。"""
    d = _read_tab("mc_effect_separation.csv").set_index("对比组")
    assert "19" in str(d.loc["D", "时刻因素"]), \
        "D 组时刻差描述与实际不符：%s" % d.loc["D", "时刻因素"]


# ---------------------------------------------------------------- 规格归一

def test_spec_normalization_excludes_unknown_and_separates_inferred_count():
    d = _read_tab("mc_crossday_spec_normalized.csv").set_index("口径")
    base = d.loc["对照口径：两日都出现的全部商品"]
    norm = d.loc["规格归一口径：标称整件量和件数一致"]
    rest = d.loc["规格缺失或不一致"]
    strict = d.loc["其中件数明确且整件量一致"]
    for key in ["可比商品数", "价格变过的数量", "漂移>30%的数量"]:
        assert norm[key] + rest[key] == base[key]
    assert (base["可比商品数"], norm["可比商品数"], strict["可比商品数"]) == (209, 51, 22)
    assert (norm["价格变过的数量"], strict["价格变过的数量"]) == (17, 4)


def test_scope_enrichment_is_reusable():
    """enrich_scope 必须能接受外部传入的表（留一法靠它重建）。"""
    scope = pd.read_csv(os.path.join(ROOT, "data", "processed", "mc_inscope.csv"),
                         encoding="utf-8-sig")
    tb = ad.enrich_scope(scope)
    assert len(tb) > 0
    assert "pay_min" in tb.columns and "form" in tb.columns
