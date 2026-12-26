"""发布链的负例：标签失配、限定语失踪、误改输入、漏运行和口径交叉核对。"""
from pathlib import Path
import sys

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
import build_readme
import run_pipeline as pipeline
import verify_evidence


def test_stale_auto_block_is_replaced_idempotently():
    old = (ROOT / "README.md").read_text("utf-8")
    changed = old.replace("448 / 893", "443 / 893")
    assert old != changed
    assert build_readme.render(changed) == build_readme.render(old) == old


@pytest.mark.parametrize("wrong", [
    "",
    "<!-- END AUTO:case -->",
    "<!-- AUTO:case -->",
    "<!-- AUTO:unknown -->\n<!-- END AUTO:unknown -->",
    "<!-- AUTO:case -->\n<!-- END AUTO:bridge -->",
    "<!-- AUTO:case -->\n<!-- AUTO:case -->\n<!-- END AUTO:case -->\n<!-- END AUTO:case -->",
    "<!-- AUTO:case -->\n<!-- END AUTO:case -->\n" * 2,
    "<!--AUTO:case-->\n<!-- END AUTO:case -->",
])
def test_auto_does_not_silently_keep_bad_markers(wrong, monkeypatch):
    monkeypatch.setitem(build_readme.BLOCKS, "case", lambda: "原始数据")
    with pytest.raises(ValueError, match="AUTO"):
        build_readme.render(wrong, ["case"])


def test_claim_cannot_borrow_a_caveat_from_another_section():
    good = (ROOT / "README.md").read_text("utf-8")
    assert not verify_evidence.text_errors("README.md", good)
    wrong = good.replace("统计周期未知", "") + "\n## 附录\n统计周期未知\n"
    assert any("缺少 统计周期未知" in s for s in verify_evidence.text_errors("README.md", wrong))
    wrong = (ROOT / "SUMMARY.md").read_text("utf-8") + "\nH7 可用作活动价格依据\n"
    assert any("H7" in s for s in verify_evidence.text_errors("SUMMARY.md", wrong))


def test_check_copies_no_old_outputs_or_credentials(tmp_path):
    pipeline.copy_inputs(ROOT, tmp_path)
    assert not pipeline.csv_outputs(tmp_path)
    assert not (tmp_path / pipeline.ARCHIVE).exists()
    assert not (tmp_path / "docs/visual_report.html").exists()
    assert not (tmp_path / "docs/price-check.svg").exists()
    assert not (tmp_path / ".auth").exists()
    for path in ["src/report.css", "src/report.js", "data/raw_mc/_batches.csv", "src/report.html"]:
        assert (tmp_path / path).read_bytes() == (ROOT / path).read_bytes()


def test_step_missing_before_any_execution(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "STEPS", ["first.py", "missing.py"])
    (tmp_path / "src").mkdir()
    (tmp_path / "src/first.py").touch()
    monkeypatch.setattr(pipeline, "command", lambda *args: pytest.fail("依赖检查完成前不执行"))
    with pytest.raises(FileNotFoundError, match="missing.py"):
        pipeline.run(tmp_path)


def test_unknown_switch_does_not_fall_back_to_a_write(monkeypatch):
    monkeypatch.setattr(pipeline, "run", lambda *args: pytest.fail("未知选项不能执行写入"))
    with pytest.raises(SystemExit) as exc:
        pipeline.main(["--checks"])
    assert exc.value.code == 2


def test_comparison_keeps_missing_counts_ids_and_scientific_numbers_distinct(tmp_path):
    assert pipeline.same_field("3.1", "3.1000000000000005")
    for a, b in [("0", "1.3e-21"), ("1e-20", "2e-20"), ("", "0"), ("001", "1"),
                 ("9007199254740992", "9007199254740993"), ("NaN", "nan")]:
        assert not pipeline.same_field(a, b)
    a, b = tmp_path / "published.csv", tmp_path / "rebuilt.csv"
    a.write_text('ID,备注,价格\n0123,"A,B",19.99\n', encoding="utf-8-sig")
    b.write_text('ID,备注,价格\n0123,"A,B",19.990000000000002\n', encoding="utf-8")
    assert not pipeline.diff_csv(a, b)
    b.write_text('ID,备注,价格\n123,"A,B",19.99\n', encoding="utf-8")
    assert "第 2 行第 1 列" in pipeline.diff_csv(a, b)
    b.write_text("ID,备注,价格\n", encoding="utf-8")
    assert "第 2 行" in pipeline.diff_csv(a, b)


def test_modified_source_files_and_extra_outputs_are_not_silent(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "DOCS", [])
    a, b = tmp_path / "published", tmp_path / "rebuilt"
    for root in (a, b):
        for folder in pipeline.INPUT_DIRS:
            dest = root / folder
            dest.mkdir(parents=True)
            (dest / "source.csv").write_bytes(b"sample")
    pipeline.compare(a, b)
    (b / "data/manual/source.csv").write_bytes(b"new")
    (b / "data/raw_mc/source.csv").unlink()
    (b / "output/tables").mkdir(parents=True)
    (b / "output/tables/extra.csv").touch()
    with pytest.raises(RuntimeError) as exc:
        pipeline.compare(a, b)
    for name in ("data/manual/source.csv", "data/raw_mc/source.csv", "output/tables/extra.csv"):
        assert name in str(exc.value)


def test_shift_support_unique_denominators_are_links_not_observations():
    tables = ROOT / "output/tables"
    s = pd.read_csv(tables / "mc_multiday_shift_support.csv")
    pairs = pd.read_csv(tables / "mc_multiday_pairs.csv").set_index("对照号")
    samples = s[s["指标"].str.endswith("广告位唯一商品占比")]
    assert len(samples) == 5
    for row in samples.to_dict("records"):
        num, denom = map(int, row["口径"].split()[0].split("/"))
        assert pairs.loc[row["对照号"], "后侧唯一商品数"] == denom
        assert round(100 * num / denom, 1) == row["数值"]


def test_unit_medians_agree_across_three_products():
    tables = ROOT / "output/tables"
    segment = pd.read_csv(tables / "mc_segment_form.csv").set_index("商品形态")
    costs = pd.read_csv(tables / "mc_unit_cost_by_form.csv")
    costs = costs[costs["平台"] == "淘宝"].set_index("商品形态")
    sensitivity = pd.read_csv(tables / "mc_form_sensitivity.csv")
    base = sensitivity[sensitivity["情景"] == "整件量可算"].set_index("淘宝形态")
    for name in base.index:
        assert (costs.loc[name, "每100ml中位"] == segment.loc[name, "每100ml中位"]
                == base.loc[name, "每100ml中位"])
    assert build_readme.unit_price_text(3.295) == "3.295"
    assert build_readme.unit_price_text(1.8) == "1.80"


def test_slot_comparisons_use_the_same_platform_and_scope():
    import analyze_multichannel as mc
    rows = pd.DataFrame([
        ("taobao", "咖啡液", 1, 1, 10), ("jd", "咖啡液", 1, 1, 200),
        ("taobao", "咖啡液", 2, 1, 14), ("taobao", "咖啡液", 2, 1, 10),
        ("taobao", "别的词", 1, 1, 50), ("taobao", "别的词", 2, 0, 999),
    ], columns=["platform", "keyword", "slot_id", "in_scope", "price"])
    rows["ts"] = pd.Timestamp("2026-12-14")
    rows["slot_span"] = rows["slot_name"] = rows["slot_id"].astype(str)
    slots, common = mc.compute_slot_metrics(rows)
    assert common == [("taobao", "咖啡液")]
    assert slots["价格中位_可比口径"].tolist() == [10, 12]
    drift = mc.compute_slot_stability(rows)
    assert drift["相对漂移"].tolist() == [0.2]
    assert "n=2" in drift["各时段中位及展示行数"].iloc[0]


def test_exposure_bounds_recover_raw_counts_and_price_extremes():
    from collections import defaultdict
    import csv
    from decimal import Decimal
    from statistics import median

    def read(path):
        with (ROOT / path).open(encoding="utf-8-sig", newline="") as src:
            return list(csv.DictReader(src))

    links = {r["item_id"]: r for r in read("data/processed/mc_inscope.csv") if r["platform"] == "taobao"}
    history = defaultdict(list)
    for row in read("data/processed/mc_obs.csv"):
        if row["platform"] == "taobao" and row["item_id"] in links:
            history[row["item_id"]].append(Decimal(row["price"]))
    assert set(history) == set(links)
    multi = {r["item_id"]: r for r in read("output/tables/mc_price_variation.csv")}
    assert set(multi) == {i for i, values in history.items() if len(set(values)) > 1}
    for i, row in multi.items():
        assert Decimal(row["最低展示价"]) == min(history[i])
        assert Decimal(row["最高展示价"]) == max(history[i])
        assert int(row["中位数曾展示"]) == int(median(history[i]) in history[i])
    summary = read("output/tables/mc_price_bounds.csv")
    assert [int(r["阈值元"]) for r in summary] == [10, 20, 30, 50, 100]
    for row in summary:
        level = int(row["阈值元"])
        low = {i for i, v in history.items() if any(p < level for p in v)}
        high = {i for i, v in history.items() if any(p >= level for p in v)}
        assert int(row["每次均低于"]) == len(low - high)
        assert int(row["至少一次低于"]) == len(low)
        assert int(row["没有低于"]) == len(high - low)
        assert int(row["两侧都出现"]) == len(low & high)
        assert float(row["下限%"]) == round(100*len(low - high)/len(history), 2)
        assert float(row["上限%"]) == round(100*len(low)/len(history), 2)
        assert {i for i in multi if int(multi[i][f"跨{level}元"])} == low & high


def test_exposure_preserves_id_and_exact_threshold_and_fails_on_incomplete_observations():
    import analyze_pricing
    base = pd.DataFrame({"item_id": ["01", "1"], "price": [15, 20], "first_price": [10, 20],
                         "observations": [2, 1], "title": ["茶", "咖啡液"]})
    obs = pd.DataFrame({"item_id": ["01", "01", "1", "01"], "price": [10, 20, 20, 99],
                        "platform": ["taobao", "taobao", "taobao", "jd"]})
    bounds, varying = analyze_pricing.exposure_tables(base, obs)
    assert varying.item_id.tolist() == ["01"]
    assert varying["中位数曾展示"].tolist() == [0]
    row = bounds.set_index("阈值元").loc[20]
    assert [row["每次均低于"], row["两侧都出现"], row["没有低于"]] == [0, 1, 1]
    with pytest.raises(ValueError):
        analyze_pricing.exposure_tables(base, obs.iloc[1:])
    with pytest.raises(ValueError):
        analyze_pricing.exposure_tables(pd.concat([base, base.iloc[:1]]), obs)


def test_release_fingerprint_rejects_swapped_missing_and_extra_artifacts():
    import verify_release as release
    expected = {"a.pdf": "one", "b.csv": "two"}
    release.check_fingerprints(expected, expected)
    for changed in ({"a.pdf": "x", "b.csv": "two"}, {"a.pdf": "one"}, dict(expected, new="three")):
        with pytest.raises(ValueError, match="指纹"):
            release.check_fingerprints(changed, expected)


def test_artifact_checks_never_seed_a_clean_build(tmp_path):
    import verify_release as release
    pipeline.copy_inputs(ROOT, tmp_path)
    for name in [release.PDF, release.BOOK, release.PRINT, release.MANIFEST]:
        assert not (tmp_path / name).exists()
