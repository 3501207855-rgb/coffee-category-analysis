# -*- coding: utf-8 -*-
"""三天固定 12 词面板（12-14 / 12-15 / 12-17）的单元测试。

守两类风险：
  1) 新批次 12-17 没有真正进入分析（数字仍停在 12-15，或者缺批次被静默跳过）；
  2) 把「逐词中位漂移」读成「同一批商品在涨价」——匹配商品口径必须一起报。
"""
import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import analyze_effect_separation as aes  # noqa: E402
import analyze_multiday as am  # noqa: E402

TAB = os.path.join(ROOT, "output", "tables")


def _read(name):
    p = os.path.join(TAB, name)
    assert os.path.exists(p), "%s 不存在，请先跑 run_pipeline.py" % name
    return pd.read_csv(p, encoding="utf-8-sig")


def test_waves_include_1217_batches():
    w = _read("mc_multiday_waves.csv")
    tb = w[w["平台"] == "淘宝"]
    assert list(tb["标签"]) == ["12-14 16:33", "12-15 11:42", "12-15 12:23", "12-17 15:31"]
    row = tb[tb["标签"] == "12-17 15:31"].iloc[0]
    assert int(row["观测行数"]) == 580
    assert int(row["唯一商品数"]) == 327
    assert abs(float(row["广告位占比%"]) - 66.9) < 0.05
    assert abs(float(row["品类内价格中位"]) - 20.9) < 0.02
    assert len(w[w["平台"] == "京东"]) == 2


def test_pairs_cover_all_six_taobao_pairs_plus_jd():
    p = _read("mc_multiday_pairs.csv").set_index("组别")
    assert len(p) == 7
    assert set(p.index) == {"A", "D", "E", "F", "G", "H", "JD"}
    assert int((p["平台"] == "淘宝").sum()) == 6
    assert list(p.loc[[i for i in p.index if i != "JD"], "词数"]) == [12] * 6
    assert int(p.loc["JD", "词数"]) == 6


def test_anchors_match_effect_separation():
    """A/D 两组必须与 3.8 的分离表一字不差（同一个 compare 实现）。"""
    p = _read("mc_multiday_pairs.csv").set_index("组别")
    s = _read("mc_effect_separation.csv").set_index("对比组")
    for gid in ["A", "D"]:
        assert abs(float(p.loc[gid, "逐词价格中位漂移绝对值中位%"]) -
                   float(s.loc[gid, "逐词价格中位漂移绝对值中位%"])) < 1e-9
        assert abs(float(p.loc[gid, "复现率（前侧为基数）"]) -
                   float(s.loc[gid, "复现率（前侧为基数）"])) < 1e-9


def test_1217_pairs_numbers():
    p = _read("mc_multiday_pairs.csv").set_index("组别")
    assert abs(float(p.loc["E", "逐词价格中位漂移绝对值中位%"]) - 35.25) < 0.01
    assert abs(float(p.loc["F", "逐词价格中位漂移绝对值中位%"]) - 55.37) < 0.01
    assert abs(float(p.loc["G", "逐词价格中位漂移绝对值中位%"]) - 53.82) < 0.01
    assert abs(float(p.loc["F", "复现率（前侧为基数）"]) - 29.7) < 0.05
    assert abs(float(p.loc["F", "复现率（后侧为基数）"]) - 31.5) < 0.05
    assert abs(float(p.loc["E", "时刻差小时"]) - 1.0) < 0.05
    assert abs(float(p.loc["E", "相隔小时"]) - 71.0) < 0.1


def test_matched_items_show_composition_shift_not_repricing():
    """12-17 的逐词中位漂移很大，但匹配商品自身价格中位变化是 0。"""
    p = _read("mc_multiday_pairs.csv").set_index("组别")
    f = p.loc["F"]
    assert int(f["两批都出现的商品数"]) == 103
    assert abs(float(f["匹配商品相对变化绝对值中位%"]) - 0.0) < 1e-9
    assert abs(float(f["匹配商品价格变过占比%"]) - 29.1) < 0.05
    assert int(f["匹配商品变化>30%的数量"]) == 13
    assert float(f["逐词价格中位漂移中位%"]) > 50


def test_jd_same_source_panel_moves_much_less():
    p = _read("mc_multiday_pairs.csv").set_index("组别")
    jd = p.loc["JD"]
    assert abs(float(jd["逐词价格中位漂移绝对值中位%"]) - 12.47) < 0.01
    assert abs(float(jd["逐词价格中位漂移中位%"]) + 12.47) < 0.01
    assert abs(float(jd["复现率（前侧为基数）"]) - 59.2) < 0.05
    assert abs(float(jd["复现率（后侧为基数）"]) - 58.2) < 0.05
    # 京东的复现率应显著高于同日淘宝的 12-17 对照
    assert float(jd["复现率（前侧为基数）"]) > float(p.loc["F", "复现率（前侧为基数）"]) * 1.5


def test_compare_reuses_effect_separation_word_drift():
    obs = am.ac.load_days()
    r = aes.compare(obs, "mc_taobao_20261215_cron01.csv", "mc_taobao_20261217_cron01.csv")
    assert r is not None
    assert int(r["可比词数"]) == 12
    assert abs(float(r["逐词价格中位漂移绝对值中位%"]) - 55.37) < 0.01


def test_1217_batches_are_registered_include_1():
    bt = pd.read_csv(os.path.join(ROOT, "data", "raw_mc", "_batches.csv"), encoding="utf-8-sig")
    bt = bt.set_index("file")
    for fn in ["mc_taobao_20261217_cron01.csv", "mc_jd_20261217_cron01.csv"]:
        assert fn in bt.index, fn
        assert int(bt.loc[fn, "include"]) == 1, fn
    assert bt.loc["mc_taobao_20261217_cron01.csv", "kind"] == "正式批次（定时采集）"
    assert bt.loc["mc_jd_20261217_cron01.csv", "kind"] == "正式批次（定时采集）"
