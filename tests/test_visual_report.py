"""核价页的公开数据、离线行为、图例和重建一致性。"""
import csv
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import build_report as report

HTML = ROOT / "docs/visual_report.html"


def _data():
    line = re.search(r"^const DATA = (.*);$", HTML.read_text("utf-8"), re.MULTILINE)
    assert line is not None
    return json.loads(line[1])


def test_page_and_github_cover_rebuilt_from_inputs():
    for filename, content in report.rendered().items():
        assert (ROOT / "docs" / filename).read_text("utf-8") == content
        assert not re.search(r"@@(DATA|CSS|JS)@@", content)


def test_visual_report_exists_and_is_self_contained():
    html = HTML.read_text("utf-8")
    assert html.count("<script>") == html.count("</script>") == 1
    assert not re.search(r"<(?:link|script|img|iframe)\b[^>]+(?:src|href)=", html)
    assert not re.search(r"@import|fetch\(|XMLHttpRequest|localStorage|fonts\.googleapis", html)
    assert "connect-src 'none'" in html and "form-action 'none'" in html
    ids = re.findall(r'\bid="([^"]+)"', html)
    assert len(ids) == len(set(ids))
    for anchor in ["structure", "form", "time", "audit", "reproduce", "bars", "waveLabels",
                   "group", "download", "paid", "count", "memo", "state", "platform", "pair", "scope"]:
        assert anchor in ids
    assert set(re.findall(r'href="#([^"]+)"', html)) <= set(ids)
    assert set(re.findall(r'\$\("([^"]+)"\)', html)) <= set(ids)


def test_visual_report_links_and_prices_exactly_match_published_csv():
    data = _data()
    with (ROOT / "output/tables/mc_price_review.csv").open(encoding="utf-8-sig", newline="") as f:
        source = list(csv.DictReader(f))
    assert source == data["items"]
    assert len({r["item_id"] for r in source}) == len(source) == 56
    assert all(r["item_id"].isdigit() and "paid" not in r for r in source)
    case = [r for r in source if r["item_id"] in data["caseIds"]]
    assert [float(r["price"]) for r in case] == [7.48, 7.48, 8.5, 52.8, 54.22]
    assert all(r["brand"] == "瑞幸" and float(r["unit_count"]) == 32 and
               float(r["spec_value"]) == 18 and r["spec_unit"] == "ml" for r in case)
    cover = ET.parse(ROOT / "docs/price-check.svg")
    labels = [x.text for x in cover.iter("{http://www.w3.org/2000/svg}text")]
    assert all(r["item_id"][-6:] in labels for r in case)
    assert labels.count("7.48") == 2


def test_visual_report_denominators_cover_every_switch():
    data = _data()
    ids = {r["对照号"] for r in data["pairs"]}
    assert len(ids) == 36 and "TB-08" in ids
    assert {r["对照号"] for r in data["diagnostics"]} == ids
    assert len(data["comparisons"]) == 2 * len(ids)
    assert {(r["对照号"], r["范围"]) for r in data["comparisons"]} == {
        (i, s) for i in ids for s in ["完整结果页", "标题含咖啡液"]}
    assert len({r["采样日"] for r in data["waves"]}) == 7
    assert data["page"] == {"repeat": 1046, "total": 1080}
    assert len(data["threshold"]) == 5
    for row in data["threshold"]:
        assert sum(int(row[b["价格带"]]) for b in data["bands"]) == int(row["链接数"])
        assert int(row["0-10元"]) + int(row["10-20元"]) == int(row["低于20元"])
    assert len({(r["淘宝形态"], r["情景"]) for r in data["forms"]}) == 16


def test_title_cannot_close_script_or_inject_svg():
    title = '</script><script>alert("x")</script>&<image onload="abc"/>'
    encoded = report.inline_json({"title": title})
    assert "<" not in encoded and "&" not in encoded and json.loads(encoded)["title"] == title
    data = report.payload()
    next(r for r in data["items"] if r["item_id"] == data["caseIds"][0])["shop_clean"] = title
    svg = ET.fromstring(report.cover(data))
    assert title in [e.text for e in svg.iter()]
    assert not list(svg.iter("{http://www.w3.org/2000/svg}script"))


def test_visual_report_3d_scene_keeps_preserve_3d_chain():
    html = HTML.read_text("utf-8")
    assert "#bars{transform-style:preserve-3d}" in html
    assert ".scene{position:absolute" in html and "transform-style:preserve-3d" in html
    assert "function fitScene()" in html and "ArrowRight" in html
    assert "scale3d(var(--sc,1),var(--sc,1),var(--sc,1))" in html


def test_visual_report_extended_window_matches_readme():
    html = HTML.read_text("utf-8")
    readme = (ROOT / "README.md").read_text("utf-8")
    assert "12-19 → 01-08" in html and "每天 15:00" in html and "21 个自然日" in html
    assert "2026-12-19 至 2027-01-08" in readme
    assert "每天 15:00 一个时点" in readme
    assert "单时点无法区分日期与时刻" in html


def test_replay_switches_and_source_records_match_the_rebuilt_tables():
    data = _data()
    with (ROOT / "output/tables/mc_review_trace.csv").open(encoding="utf-8-sig", newline="") as f:
        assert data["records"] == list(csv.DictReader(f))
    assert len(data["replay"]) == 66
    assert sum(pair["top"] for pair in data["replay"]) == 2
    with (ROOT / "output/tables/mc_review_replay.csv").open(encoding="utf-8-sig", newline="") as f:
        expected = {(r["搜索词甲"]+" ＋ "+r["搜索词乙"], r["波次开始"][5:16]): r for r in csv.DictReader(f)}
    for pair in data["replay"]:
        assert len(pair["waves"]) == 7
        for wave in pair["waves"]:
            row = expected.pop((pair["name"], wave["date"]))
            assert pair["top"] == (row["基线并列最优"] == "是")
            assert wave["all"] == int(row["全部词命中"])
            assert wave["hits"] == int(row["两词命中"])
            assert wave["repeat"] == int(row["其中基线两词也命中"])
            assert wave["limit"] == int(row["当次两词上限"])
    assert not expected
