"""用构造反例检验价格、分母、标注和统计口径。"""
from pathlib import Path
import sys

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import analyze_crossday as cross
import analyze_demand as weights
import analyze_h7_robustness as h7
import analyze_pricing as pricing
import analyze_quality as aq
import analyze_segments as segments
import audit_classifiers as audit
import audit_inputs
import build_multichannel as bm
import config
import quality


def table(name):
    return pd.read_csv(ROOT / "output/tables" / (name + ".csv"), dtype={"item_id": str})


def observation(**updates):
    row = dict(platform="taobao", item_id="001", title="咖啡液 25ml*4", price=19.0,
               in_scope=1, collected_at="2026-12-14 16:31:00", keyword="咖啡液", source_file="a.csv",
               total_ml=100, unit_ml=25, total_g=200, price_band="10-20元", suspect_price=False,
               suspect_any=False, sales=np.nan, is_expiry=False)
    return dict(row, **updates)


def test_link_price_and_all_derived_columns_follow_median():
    rows = pd.DataFrame([observation(), observation(price=21.0, collected_at="2026-12-14 16:32:00",
                                                   keyword="浓缩", suspect_price=True, suspect_any=True,
                                                   sales="20人付款")])
    sku, inside = bm.build_sku_scope(rows.iloc[::-1])
    same = aq.sku_level(rows)
    pd.testing.assert_frame_equal(same, sku)
    r = inside.iloc[0]
    assert r.item_id == "001" and r.first_price == 19 and r.price == 20 and r.price_band == "20-30元"
    assert (r.price_per_100ml, r.price_per_100ml_unit, r.price_per_100g, r.price_per_kg) == (20, 80, 10, 100)
    assert pd.isna(r.sales) and r.keyword == "咖啡液"
    assert r.suspect_price and r.suspect_any and r.keyword_hits == r.observations == 2
    assert not any(c.endswith(("_x", "_y")) for c in sku)


def test_conflicting_spec_or_title_does_not_create_synthetic_record():
    rows = pd.DataFrame([observation(in_scope=0, title="咖啡粉", total_ml=None),
                         observation(collected_at="2026-12-14 16:33:00")])
    sku, inside = bm.build_sku_scope(rows)
    r = sku.iloc[0]
    assert inside.empty and r.spec_conflict and r.scope_conflict
    assert pd.isna(r.price_per_100ml) and pd.isna(r.total_ml)


def test_platform_part_of_key_and_ties_are_deterministic():
    frame = pd.DataFrame([observation(keyword="乙", source_file="b.csv"),
                          observation(keyword="甲"), observation(platform="jd", price=55)])
    sku, _ = bm.build_sku_scope(frame)
    assert len(sku) == 2
    assert sku.set_index("platform").loc["taobao", "keyword"] == "甲"
    assert sku.set_index("platform").loc["jd", "price_band"] == "50-100元"


def test_cutoff_is_inclusive_and_rejects_bad_stamps():
    times = [config.DATA_CUTOFF, "2026-12-14 16:35:15"]
    cut = config.slice_by_cutoff(pd.DataFrame({"collected_at": times}))
    assert cut.collected_at.tolist() == times[:1]
    for bad in ["", None, "2026-12-14", "2026-2-14 16:35:14", "2026-13-35 16:35:14"]:
        with pytest.raises(ValueError):
            config.slice_by_cutoff(pd.DataFrame({"collected_at": [bad]}))


@pytest.mark.parametrize("manifest", ["a.csv,2", "a.csv,1\na.csv,0", "missing.csv,1", ",1"])
def test_manifest_rejects_conflicts_and_missing_files(monkeypatch, tmp_path, manifest):
    monkeypatch.setattr(bm, "RAW_MC", str(tmp_path))
    (tmp_path / "_batches.csv").write_text("file,include\n" + manifest, encoding="utf-8")
    with pytest.raises(ValueError):
        bm.load_mc_raw()


@pytest.mark.parametrize(("field", "bad"), [("item_id", ""), ("price", "-1"), ("price", "inf"),
                                             ("price", "NaN"), ("is_ad", "?"), ("page", "p1")])
def test_raw_validation(field, bad):
    row = observation(page="1", is_ad="0", shop="测试")
    row.update({field: bad})
    with pytest.raises(ValueError):
        bm.validate_raw(pd.DataFrame([row]), "invalid.csv")


def test_reconciliation_proof_from_raw_observations():
    source = pd.read_csv(ROOT / "data/processed/mc_obs.csv", dtype={"item_id": str})
    changes = table("mc_priceband_reconciliation").set_index("item_id")
    row = changes.loc["1105128888853"]
    shown = source.loc[source.item_id.eq(row.name)].sort_values("collected_at")
    assert shown.price.tolist() == [13.65, 4.53, 4.53, 4.53]
    assert (row.first_price, row.price, row.first_band, row.price_band) == (13.65, 4.53, "10-20元", "0-10元")
    assert changes.observations.sum() == 211


def test_title_scope_and_explicit_pack_coverage():
    d = table("mc_form_sensitivity").set_index(["淘宝形态", "情景"])
    for form, all_n, explicit in [("浓缩小包装", 98, 98), ("即饮瓶罐装", 57, 11),
                                  ("商用大包装", 40, 5), ("未判定", 13, 0)]:
        assert d.loc[(form, "整件量可算"), "有效链接数"] == all_n
        assert d.loc[(form, "仅件数明确"), "有效链接数"] == explicit
        assert d.loc[(form, "仅推定单件"), "有效链接数"] == all_n - explicit


def test_case_contains_distinct_links_but_duplicate_shop_and_title():
    queue = pricing.review_queue(weights.load_scope())
    case = queue[queue.brand.eq("瑞幸") & queue.spec_value.eq(18) & queue.unit_count.eq(32)]
    assert case.item_id.nunique() == 5 and case.total_ml.eq(576).all()
    assert case.price.tolist() == [7.48, 7.48, 8.5, 52.8, 54.22]
    assert case.iloc[:2].shop_clean.nunique() == case.iloc[:2].title.nunique() == 1


def test_small_samples_keep_point_but_no_interval():
    for func in [weights.boot_median, aq.bootstrap_median_ci]:
        point, lo, hi, n = func([1, 2, 3, np.nan])
        assert (point, n) == (2, 3) and np.isnan(lo) and np.isnan(hi)
    point, _, _, n = weights.boot_median([1, 2, 3], weights=[0, 2, np.nan])
    assert point == 2 and n == 1
    assert np.isnan(weights.boot_median([1] * 5, groups=["one"] * 5)[1])


def test_bh_uses_unrounded_values_and_keeps_missing_comparisons():
    decision = segments.adjust_family([{"p值": 0.049999} for _ in range(7)])
    assert decision["判定"].eq("通过FDR").all()
    partial = segments.adjust_family([{"p值": 0.01}] + [{"p值": np.nan}] * 6)
    assert partial.loc[0, "FDR_q值"] == pytest.approx(0.07)
    assert partial.loc[1:, "判定"].eq("不可计算").all()
    assert partial.loc[1:, "FDR_q值"].isna().all()


def test_unavailable_groups_do_not_drop_hypotheses():
    frame = weights.load_scope().head(3)
    _, kw, *_ = segments.build_keyword_tiers(frame)
    results = segments.build_tests(frame, kw)
    assert len(results) == 7 and results["判定"].eq("不可计算").all()


def test_same_n_and_value_can_still_change_fold_membership():
    assert h7.changed_items({"1": ("低", 5)}, {"2": ("低", 5)}) == 2
    assert h7.changed_items({"1": ("低", 5)}, {"1": ("高", 5)}) == 1
    assert h7.changed_items({"1": ("低", 5)}, {"1": ("低", 5)}) == 0
    assert h7.boot_r_ci([1] * 6, [2] * 6, ["one"] * 6, ["one"] * 6) == (None, None)


def test_unknown_spec_is_never_encoded_as_nan_or_as_a_real_match():
    rows = pd.DataFrame([dict(item_id="1", platform="taobao", total_ml=np.nan, unit_name=np.nan,
                              unit_count=1, count_known=0),
                         dict(item_id="1", platform="taobao", total_ml=1000, unit_name=np.nan,
                              unit_count=1, count_known=0)])
    codes = cross.spec_signature(rows)
    assert codes.iloc[0] == "" and "nan" not in codes.iloc[1] and codes.iloc[1]
    assert cross.spec_signature(rows, explicit=True).eq("").all()
    assert cross.stable_signature(rows).iloc[0] == ""


def test_audit_recomputes_prediction_and_rejects_changed_identity():
    labels = audit_inputs.load_labels("classifier_audit_sample.csv").head(1).copy()
    labels["classifier_output"] = "故意过期"
    sku = pd.read_csv(ROOT / "data/processed/mc_inscope.csv", dtype={"item_id": str})
    sku["form"] = "未判定"
    assert audit.refresh_predictions(labels, sku).classifier_output.iloc[0] == "未判定"
    with pytest.raises(ValueError):
        audit_inputs.align(pd.concat([labels, labels]), sku)
    with pytest.raises(ValueError):
        audit_inputs.align(labels.assign(title="错位标题"), sku)


def test_single_annotation_does_not_create_agreement():
    boundary = audit.load_boundary_labels()
    assert boundary.annotator_a.eq("").all() and boundary.annotator_b.eq("").all()
    assert "品类边界" not in set(table("classifier_audit_agreement")["分类器"])
    assert audit.cohens_kappa(["a"], ["a"], ["a", "b"])[1] is None
    _, metrics = audit.confusion_block("品类边界", boundary, audit.SCOPE_CLASSES)
    assert next(x for x in metrics if x["类别"] == "边界模糊")["F1"] == 0
