# -*- coding: utf-8 -*-
"""多天固定 12 词面板（12-14 / 12-15 / 12-17 / 12-18 / 12-19 / 12-22 / 12-23）的单元测试。

守三类风险：
  1) 新批次没有真正进入分析（数字仍停在旧面板，或者缺批次被静默跳过）；
  2) 面板漏掉某一天 / 某一对（两两对照必须覆盖同平台内全部波次组合）；
  3) 把「逐词中位漂移」读成「同一批商品在涨价」——匹配商品口径必须一起报。

对照号规则：同一平台内按波次顺序两两组合，锚定组（3.8 的 A/D/E/F/G/H/JD）保留字母组别，
其余组别列填对照号（TB-xx / JD-xx）。新增一个采样日会整体重排后面的对照号，
所以这里用「组合内容」而不是固定编号来断言。
"""
import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import analyze_effect_separation as aes  # noqa: E402
import analyze_multiday as am  # noqa: E402

TAB = os.path.join(ROOT, "output", "tables")
RAW = os.path.join(ROOT, "data", "raw_mc")

TB_LABELS = ["12-14 16:33", "12-15 11:42", "12-15 12:23", "12-17 15:31",
             "12-18 16:08", "12-19 15:39", "12-23 11:22"]
JD_LABELS = ["12-15 11:44", "12-17 15:33", "12-18 16:10",
             "12-19 15:41", "12-22 10:03", "12-23 11:24"]


def _read(name):
    p = os.path.join(TAB, name)
    assert os.path.exists(p), "%s 不存在，请先跑 run_pipeline.py" % name
    return pd.read_csv(p, encoding="utf-8-sig")


def test_waves_cover_seven_sampling_days():
    w = _read("mc_multiday_waves.csv")
    tb = w[w["平台"] == "淘宝"]
    jd = w[w["平台"] == "京东"]
    assert list(tb["标签"]) == TB_LABELS
    assert list(jd["标签"]) == JD_LABELS
    assert len(w) == 13
    assert int(w["采样日"].nunique()) == 7


def test_wave_numbers_for_later_days():
    w = _read("mc_multiday_waves.csv")
    row = w[(w["平台"] == "淘宝") & (w["标签"] == "12-17 15:31")].iloc[0]
    assert int(row["观测行数"]) == 580
    assert int(row["唯一商品数"]) == 327
    assert abs(float(row["广告位占比%"]) - 66.9) < 0.05
    assert abs(float(row["品类内价格中位"]) - 20.9) < 0.02
    row = w[(w["平台"] == "淘宝") & (w["标签"] == "12-18 16:08")].iloc[0]
    assert int(row["观测行数"]) == 580
    assert int(row["唯一商品数"]) == 307
    assert abs(float(row["广告位占比%"]) - 65.9) < 0.05
    assert abs(float(row["品类内价格中位"]) - 16.33) < 0.02
    row = w[(w["平台"] == "淘宝") & (w["标签"] == "12-19 15:39")].iloc[0]
    assert int(row["唯一商品数"]) == 323
    assert abs(float(row["广告位占比%"]) - 61.0) < 0.05
    assert abs(float(row["品类内价格中位"]) - 17.74) < 0.02
    row = w[(w["平台"] == "京东") & (w["标签"] == "12-22 10:03")].iloc[0]
    assert int(row["观测行数"]) == 360
    assert int(row["唯一商品数"]) == 116
    assert abs(float(row["广告位占比%"]) - 21.9) < 0.05
    assert abs(float(row["品类内价格中位"]) - 39.0) < 0.02


def test_wave_numbers_for_1223():
    """12-23 两个批次都进面板：淘宝 577 行 / 京东 360 行。"""
    w = _read("mc_multiday_waves.csv")
    tb = w[(w["平台"] == "淘宝") & (w["标签"] == "12-23 11:22")].iloc[0]
    assert int(tb["观测行数"]) == 577
    assert int(tb["唯一商品数"]) == 352
    assert int(tb["品类内商品数"]) == 230
    assert abs(float(tb["广告位占比%"]) - 64.8) < 0.05
    assert abs(float(tb["品类内价格中位"]) - 18.90) < 0.02
    jd = w[(w["平台"] == "京东") & (w["标签"] == "12-23 11:24")].iloc[0]
    assert int(jd["观测行数"]) == 360
    assert int(jd["唯一商品数"]) == 122
    assert int(jd["品类内商品数"]) == 82
    assert abs(float(jd["广告位占比%"]) - 20.6) < 0.05
    assert abs(float(jd["品类内价格中位"]) - 40.00) < 0.02
    assert str(tb["批次文件"]) == "mc_taobao_20261223_cron01.csv"
    assert str(jd["批次文件"]) == "mc_jd_20261223_cron01.csv"


def test_pairs_cover_all_combinations():
    p = _read("mc_multiday_pairs.csv").set_index("组别")
    assert len(p) == 36
    assert int((p["平台"] == "淘宝").sum()) == 21
    assert int((p["平台"] == "京东").sum()) == 15
    for gid in ["A", "D", "E", "F", "G", "H", "JD"]:
        assert gid in p.index, gid
    # 对照号覆盖同平台内全部波次组合；组别列对锚定组保留字母，其余填对照号
    ids = set(p["对照号"])
    for gid in ["TB-%02d" % i for i in range(1, 22)]:
        assert gid in ids, gid
    for gid in ["JD-%02d" % i for i in range(1, 16)]:
        assert gid in ids, gid
    anchored = {"D": "TB-01", "H": "TB-02", "E": "TB-03", "A": "TB-07",
                "F": "TB-08", "G": "TB-12", "JD": "JD-01"}
    for gid, pid in anchored.items():
        assert p.loc[gid, "对照号"] == pid, gid
    tb_rows = p[p["平台"] == "淘宝"]
    jd_rows = p[p["平台"] == "京东"]
    assert list(tb_rows["词数"]) == [12] * 21
    assert list(jd_rows["词数"]) == [6] * 15
    # 每个（前侧, 后侧）组合只出现一次
    combos = list(zip(tb_rows["前侧"], tb_rows["后侧"]))
    assert len(combos) == len(set(combos)) == 21


def test_pairs_cover_every_wave_pair():
    """两两对照必须覆盖同平台内全部波次组合，不能漏某一天。"""
    p = _read("mc_multiday_pairs.csv")
    for plat, labels in [("淘宝", TB_LABELS), ("京东", JD_LABELS)]:
        sub = p[p["平台"] == plat]
        got = set(zip(sub["前侧"], sub["后侧"]))
        want = set((labels[i], labels[j])
                   for i in range(len(labels)) for j in range(i + 1, len(labels)))
        assert got == want, plat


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


def test_reproduction_rate_recovers_after_1217():
    """12-17 是异常点：之后的重合率回升，且逐词中位漂移转负（价格回落）。"""
    p = _read("mc_multiday_pairs.csv").set_index("组别")
    assert abs(float(p.loc["TB-16", "复现率（前侧为基数）"]) - 68.2) < 0.05
    assert abs(float(p.loc["TB-16", "复现率（后侧为基数）"]) - 72.6) < 0.05
    assert abs(float(p.loc["TB-17", "复现率（前侧为基数）"]) - 57.5) < 0.05
    assert abs(float(p.loc["TB-19", "复现率（前侧为基数）"]) - 65.5) < 0.05
    assert float(p.loc["TB-16", "逐词价格中位漂移中位%"]) < 0
    assert float(p.loc["TB-17", "逐词价格中位漂移中位%"]) < 0
    # 与 12-15 的低重合相比，12-17→12-18/12-19 明显回升
    assert float(p.loc["TB-16", "复现率（前侧为基数）"]) > float(p.loc["F", "复现率（前侧为基数）"]) * 2
    # 但与 12-14/12-15 的跨天对照相比仍然低
    assert float(p.loc["TB-05", "复现率（前侧为基数）"]) < 30.0


def test_1217_price_spike_is_absorbed_by_1223():
    """12-23 把 12-17 的价格冲高消化掉了：漂移回到 -3.16%，复现率回升到 68.5%/63.6%。"""
    p = _read("mc_multiday_pairs.csv").set_index("组别")
    tb18 = p.loc["TB-18"]
    assert tb18["前侧"] == "12-17 15:31" and tb18["后侧"] == "12-23 11:22"
    assert abs(float(tb18["逐词价格中位漂移绝对值中位%"]) - 5.47) < 0.01
    assert abs(float(tb18["逐词价格中位漂移中位%"]) + 3.16) < 0.01
    assert abs(float(tb18["复现率（前侧为基数）"]) - 68.5) < 0.05
    assert abs(float(tb18["复现率（后侧为基数）"]) - 63.6) < 0.05
    assert int(tb18["两批都出现的商品数"]) == 224
    # 与更早的基线日比，12-23 反而漂得更多——不能写成「越来越稳」
    assert float(p.loc["TB-06", "逐词价格中位漂移绝对值中位%"]) > 30.0
    assert float(p.loc["TB-11", "逐词价格中位漂移绝对值中位%"]) > 33.0
    assert float(p.loc["TB-15", "逐词价格中位漂移绝对值中位%"]) > 32.0
    assert float(p.loc["TB-06", "复现率（前侧为基数）"]) < 30.0


def test_jd_1223_price_up_is_structure_not_ads():
    """京东 12-22 → 12-23 中位上行到 43.90，但重加权后不变，抬升来自换入高价商品。"""
    p = _read("mc_multiday_pairs.csv").set_index("组别")
    jd15 = p.loc["JD-15"]
    assert jd15["前侧"] == "12-22 10:03" and jd15["后侧"] == "12-23 11:24"
    assert abs(float(jd15["逐词价格中位漂移绝对值中位%"]) - 6.18) < 0.01
    assert abs(float(jd15["复现率（前侧为基数）"]) - 71.6) < 0.05
    assert abs(float(jd15["复现率（后侧为基数）"]) - 68.0) < 0.05


def test_long_gap_pairs_are_calmer_than_1217():
    p = _read("mc_multiday_pairs.csv").set_index("组别")
    assert abs(float(p.loc["TB-05", "逐词价格中位漂移绝对值中位%"]) - 21.90) < 0.01
    assert abs(float(p.loc["TB-04", "逐词价格中位漂移绝对值中位%"]) - 17.05) < 0.01
    assert abs(float(p.loc["JD-04", "逐词价格中位漂移绝对值中位%"]) - 19.10) < 0.01
    assert abs(float(p.loc["JD-13", "逐词价格中位漂移绝对值中位%"]) - 9.49) < 0.01
    # 不涉及 12-17 的淘宝对照，漂移都明显小于 F/G
    for gid in ["TB-04", "TB-05", "TB-09", "TB-10", "TB-13", "TB-14", "TB-19"]:
        assert float(p.loc[gid, "逐词价格中位漂移绝对值中位%"]) < 25.0


def test_shift_support_blocks_f_n_j_t_k():
    s = _read("mc_multiday_shift_support.csv").set_index(["对照", "指标"])
    assert set(s.index.get_level_values(0)) == {"F", "N", "J", "T", "K"}
    # F 组（12-15 → 12-17）数字不变
    assert abs(float(s.loc[("F", "12-17 匹配商品行价格中位"), "数值"]) - 12.80) < 0.02
    assert abs(float(s.loc[("F", "12-17 新换入商品行价格中位"), "数值"]) - 25.90) < 0.02
    assert abs(float(s.loc[("F", "12-17 重加权后价格加权中位"), "数值"]) - 18.90) < 0.02
    # N 组（12-14 → 12-19）：整体中位反而略低，结构上仍是换入更贵商品
    assert abs(float(s.loc[("N", "12-19 观测行价格中位"), "数值"]) - 16.74) < 0.02
    assert abs(float(s.loc[("N", "12-14 观测行价格中位"), "数值"]) - 17.60) < 0.02
    assert float(s.loc[("N", "12-19 观测行价格中位"), "数值"]) < float(s.loc[("N", "12-14 观测行价格中位"), "数值"])
    assert float(s.loc[("N", "12-19 新换入商品行价格中位"), "数值"]) > float(s.loc[("N", "12-19 匹配商品行价格中位"), "数值"])
    # J 组（京东 12-15 → 12-22）：抬升不是广告位结构造成的
    assert abs(float(s.loc[("J", "JD 12-22 观测行价格中位"), "数值"]) - 40.00) < 0.02
    assert abs(float(s.loc[("J", "JD 12-22 重加权后价格加权中位"), "数值"]) - 39.90) < 0.02
    # T 组（淘宝 12-17 → 12-23）：12-17 的高价被消化，整体中位低于 12-17
    assert abs(float(s.loc[("T", "12-23 观测行价格中位"), "数值"]) - 17.98) < 0.02
    assert abs(float(s.loc[("T", "12-17 观测行价格中位"), "数值"]) - 20.80) < 0.02
    assert float(s.loc[("T", "12-23 观测行价格中位"), "数值"]) < float(s.loc[("T", "12-17 观测行价格中位"), "数值"])
    assert abs(float(s.loc[("T", "12-23 重加权后价格加权中位"), "数值"]) - 18.90) < 0.02
    # K 组（京东 12-22 → 12-23）：中位继续上行，但重加权后不变
    assert abs(float(s.loc[("K", "JD 12-23 观测行价格中位"), "数值"]) - 43.90) < 0.02
    assert abs(float(s.loc[("K", "JD 12-23 重加权后价格加权中位"), "数值"]) - 43.90) < 0.02
    assert float(s.loc[("K", "JD 12-23 新换入商品行价格中位"), "数值"]) > float(s.loc[("K", "JD 12-23 匹配商品行价格中位"), "数值"])


def test_compare_reuses_effect_separation_word_drift():
    obs = am.ac.load_days()
    r = aes.compare(obs, "mc_taobao_20261215_cron01.csv", "mc_taobao_20261217_cron01.csv")
    assert r is not None
    assert int(r["可比词数"]) == 12
    assert abs(float(r["逐词价格中位漂移绝对值中位%"]) - 55.37) < 0.01


def test_new_batches_are_registered_include_1():
    bt = pd.read_csv(os.path.join(RAW, "_batches.csv"), encoding="utf-8-sig")
    bt = bt.set_index("file")
    kinds = {
        "mc_taobao_20261217_cron01.csv": "正式批次（定时采集）",
        "mc_jd_20261217_cron01.csv": "正式批次（定时采集）",
        "mc_taobao_20261218_cron01.csv": "正式批次",
        "mc_jd_20261218_cron01.csv": "正式批次",
        "mc_taobao_20261219_cron01.csv": "正式批次",
        "mc_jd_20261219_cron01.csv": "正式批次",
        "mc_jd_20261222_cron01.csv": "正式批次（定时采集）",
        "mc_taobao_20261223_cron01.csv": "正式批次（定时采集）",
        "mc_jd_20261223_cron01.csv": "正式批次（定时采集）",
    }
    for fn, kind in kinds.items():
        assert fn in bt.index, fn
        assert int(bt.loc[fn, "include"]) == 1, fn
        assert bt.loc[fn, "kind"] == kind, fn


def test_1222_taobao_batch_absent_because_login_wall():
    """12-22 淘宝命中登录墙，按采集纪律整平台跳过：不生成文件、不登记。"""
    assert not os.path.exists(os.path.join(RAW, "mc_taobao_20261222_cron01.csv"))
    bt = pd.read_csv(os.path.join(RAW, "_batches.csv"), encoding="utf-8-sig")
    assert "mc_taobao_20261222_cron01.csv" not in set(bt["file"])
    # 京东侧照常产出并登记
    assert os.path.exists(os.path.join(RAW, "mc_jd_20261222_cron01.csv"))


def test_1223_batches_exist_and_have_identifiers():
    """12-23 两个批次都落盘，且每行都带 item_id 与价格（可复现的最小要求）。"""
    for fn, n in [("mc_taobao_20261223_cron01.csv", 577), ("mc_jd_20261223_cron01.csv", 360)]:
        p = os.path.join(RAW, fn)
        assert os.path.exists(p), fn
        d = pd.read_csv(p, encoding="utf-8-sig")
        assert len(d) == n, fn
        assert list(d.columns)[:4] == ["platform", "keyword", "page", "collected_at"], fn
        assert d["item_id"].notna().all(), fn
        assert d["price"].notna().all(), fn
