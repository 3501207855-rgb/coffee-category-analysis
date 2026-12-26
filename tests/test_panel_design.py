"""确保新波次不会悄悄改变旧对照，尤其是命中验证提示而中断的批次。"""
from pathlib import Path
import sys

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import analyze_effect_separation as comparison
import analyze_multiday as multiday
import composition
import panel


def wave(day, platform="jd", cells=None):
    items = sorted(panel.DESIGN[platform] if cells is None else cells)
    return pd.DataFrame([
        dict(platform=platform, keyword=k, page=p, wave=f"mc_{platform}_202612{day}_cron01.csv",
             price=11 + i, item_id=str(i), is_ad="0", in_scope=1,
             collected_at=f"2026-12-{day} 15:30:00")
        for i, (k, p) in enumerate(items)
    ])


@pytest.mark.parametrize("cells", [
    {(kw, p) for kw in panel.JD_WORDS[:2] for p in ("1", "2")},
    {(kw, "1") for kw in panel.JD_WORDS},
    (panel.DESIGN["jd"] - {("咖啡液", "2")}) | {("咖啡液", "3")},
    panel.DESIGN["jd"] | {("咖啡豆", "1")},
])
def test_missing_or_extra_word_page_rejected(cells):
    good, bad = wave("15"), wave("17", cells=cells)
    data = pd.concat([good, bad], ignore_index=True)
    report = panel.catalog(data)
    assert report["进入面板"].tolist() == ["是", "否"]
    assert len(panel.eligible(report, "jd")) == 1
    with pytest.raises(ValueError, match="平台或词页集合"):
        comparison.compare(data, good.wave.iloc[0], bad.wave.iloc[0])


def test_date_mismatch_rejected():
    wrong = wave("17").assign(collected_at="2026-12-18 15:00:00")
    assert panel.inspect_wave(wrong)["进入面板"] == "否"


def test_old_pair_id_is_independent_of_new_or_missing_waves():
    def ids(days):
        periods = panel.eligible(panel.catalog(pd.concat([wave(d, "taobao") for d in days])), "taobao")
        return {(a, b): (group, pair) for _, a, _, b, group, pair in
                multiday.all_pairs(periods, multiday.TB_ANCHORED, "TB")}
    initial, later = ids(["15", "17"]), ids(["14", "15", "17", "24"])
    assert list(initial.values()) == [("F", "TB-08")]
    assert initial.items() <= later.items() and len(later) == 6 and len(set(later.values())) == 6


def test_page_overlap_is_measured_within_search_term():
    rows = wave("15", cells=[("咖啡液", "1"), ("咖啡液", "2"), ("冷萃", "1"), ("冷萃", "2")])
    rows["item_id"] = ["1", "1", "2", "1"]
    audit = panel.page_audit(rows)
    assert audit["第二页新增ID数"].sum() == audit["两页重复ID数"].sum() == 1


def test_no_common_link_leaves_bridge_components_unknown():
    a, b = wave("15"), wave("17")
    b["item_id"] = "b" + b.item_id
    result = composition.link_comparison(a, b)
    assert result["共同ID数"] == 0 and result["总中位差"] == 0
    for key in ["共同ID逐项差中位", "全前到共同前", "共同前到共同后", "共同后到全后"]:
        assert np.isnan(result[key])


def test_ad_standardization_requires_target_support_and_identical_tie_rule():
    mixed = pd.DataFrame({"price": [2, 4, 10, 8], "is_ad": [0, 1, 0, 1]})
    single = mixed.assign(is_ad=1)
    assert np.isnan(composition.reweight_ads(mixed, single))
    assert composition.reweight_ads(mixed, mixed) == composition.reweight_ads(single, single) == 4
    assert composition.reweight_ads(single, mixed) == 4


def test_all_pairs_and_scopes_and_case_reconcile():
    tables = ROOT / "output/tables"
    linked = pd.read_csv(tables / "mc_multiday_composition.csv")
    diag = pd.read_csv(tables / "mc_multiday_sensitivity.csv").set_index("对照号")
    assert linked.groupby("对照号")["范围"].nunique().eq(2).all()
    assert linked["对照号"].nunique() == len(diag) == 36
    assert np.allclose(linked[["全前到共同前", "共同前到共同后", "共同后到全后"]].sum(axis=1),
                       linked["总中位差"])
    case = linked[linked["对照号"].eq("TB-08")].set_index("范围")
    full, scoped = case.loc["完整结果页"], case.loc["标题含咖啡液"]
    assert (full["共同ID数"], full["展示价变动ID数"], full["共同ID逐项差中位"]) == (103, 30, 0)
    assert (scoped["共同ID数"], scoped["展示价变动ID数"]) == (65, 17)
    assert full["共同前到共同后"] == -1.59 and full["总中位差"] == 3.1
    assert diag.loc["TB-08", "标称规格一致ID数"] == 28
    assert diag.loc["TB-08", "其中件数明确ID数"] == 7
    assert (diag["标称规格一致ID数"] >= diag["其中件数明确ID数"]).all()
    assert (diag.loc[diag["平台"].eq("京东"), "逐词绝对漂移中位%"] -
            diag.loc[diag["平台"].eq("京东"), "仅第一页绝对漂移中位%"]).abs().max() == pytest.approx(4.39)
