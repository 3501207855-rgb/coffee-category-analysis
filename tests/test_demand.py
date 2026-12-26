# -*- coding: utf-8 -*-
"""需求侧口径与分段逻辑的单元测试。"""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import config  # noqa: E402
import quality  # noqa: E402
import analyze_demand as ad  # noqa: E402
import analyze_segments as seg  # noqa: E402


def test_parse_sales_detail_payment():
    assert quality.parse_sales_detail("3000+人付款") == ("付款", 3000, 1)
    assert quality.parse_sales_detail("68人付款") == ("付款", 68, 0)
    assert quality.parse_sales_detail("20万+") == ("单位未知", 200000, 1)
    assert quality.parse_sales_detail("已售1.2万+件") == ("件数", 12000, 1)
    assert quality.parse_sales_detail("0人付款") == ("付款", 0, 0)


def test_parse_sales_detail_view_is_not_payment():
    """「人看过」必须单独归类，不能混进成交口径。"""
    assert quality.parse_sales_detail("900+人看过") == ("看过", 900, 1)
    assert quality.parse_sales_detail("19人看过") == ("看过", 19, 0)


def test_parse_sales_detail_missing():
    assert quality.parse_sales_detail("") == ("", None, 0)
    assert quality.parse_sales_detail(float("nan")) == ("", None, 0)
    assert quality.parse_sales_detail("暂无") == ("", None, 0)


def test_weighted_median():
    assert ad.weighted_median([10, 20, 30], [1, 1, 1]) == 20
    # 权重全压在低价上时，加权中位必须落到低价
    assert ad.weighted_median([10, 100], [100, 1]) == 10
    # 权重全为 0 时无定义
    assert ad.weighted_median([10, 100], [0, 0]) != ad.weighted_median([10, 100], [0, 0])


def test_boot_median_is_order_independent():
    import numpy as np
    v = np.array([5.0, 9.0, 13.0, 21.0, 34.0, 55.0, 8.0, 12.0])
    g = np.array(["a", "a", "b", "b", "c", "c", "d", "d"])
    p1 = ad.boot_median(v, groups=g, n_boot=200, seed=7)
    p2 = ad.boot_median(v[::-1], groups=g[::-1], n_boot=200, seed=7)
    assert p1[0] == p2[0]
    assert p1[1] == p2[1] and p1[2] == p2[2]


def test_bh_fdr_monotone_and_bounded():
    q = seg.bh_fdr([0.001, 0.01, 0.2, 0.5])
    assert list(q) == sorted(q)
    assert all(0.0 <= x <= 1.0 for x in q)
    assert q[0] <= q[1] <= q[2] <= q[3]


def test_cutoff_slicing():
    import pandas as pd
    df = pd.DataFrame({"collected_at": ["2026-12-14 15:00:00", "2026-12-16 09:00:00"],
                       "x": [1, 2]})
    cut = config.slice_by_cutoff(df)
    assert len(cut) == 1
    assert cut["x"].iloc[0] == 1
    import pytest
    with pytest.raises(KeyError):
        config.slice_by_cutoff(df, col="not_there")




def test_artifacts_respect_cutoff():
    """截止时间之后的数据不得进入观测表与商品表（观测层口径不能分裂）。"""
    import pandas as pd
    for name in ["mc_obs.csv", "mc_sku.csv", "mc_inscope.csv"]:
        path = os.path.join(ROOT, "data", "processed", name)
        if not os.path.exists(path):
            continue
        df = pd.read_csv(path, encoding="utf-8-sig")
        if "collected_at" not in df.columns:
            continue
        late = df[df["collected_at"] > config.DATA_CUTOFF]
        assert len(late) == 0, "%s 含 %d 行截止后的数据" % (name, len(late))


def test_demand_tables_exist():
    tab = os.path.join(ROOT, "output", "tables")
    for name in ["mc_demand_weighted.csv", "mc_priceband_supply_vs_demand.csv",
                 "mc_sales_coverage.csv", "mc_segment_form.csv",
                 "mc_segment_keyword_tiers.csv", "mc_segment_tests.csv",
                 "mc_demand_head_sensitivity.csv"]:
        assert os.path.exists(os.path.join(tab, name)), name
