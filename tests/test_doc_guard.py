# -*- coding: utf-8 -*-
"""文档一致性防回归：数量词标题与清单条数、2.7 扩展口径结论句。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import verify_readme as vr  # noqa: E402


def test_count_list_mismatch_detects_declared_three_with_four_items():
    lines = ["三个最可靠的发现：", "", "1. a", "2. b", "3. c", "4. d", "", "尾巴"]
    bad = vr.count_list_mismatches(lines)
    assert len(bad) == 1
    assert bad[0][1] == 3 and bad[0][2] == 4


def test_count_list_mismatch_handles_blockquote_and_bullet_children():
    quote = ["> 四个必须先说清楚的边界：", ">", "> 1. a", "> 2. b", "> 3. c", "> 4. d"]
    assert vr.count_list_mismatches(quote) == []
    bullet = ["- 三个口径要主动说清：", "  - a", "  - b", "  - c", "- 下一条"]
    assert vr.count_list_mismatches(bullet) == []


def test_repo_docs_have_no_count_list_mismatch():
    for rel in ["README.md", "SUMMARY.md", os.path.join("docs", "INTERVIEW_QA.md"),
                os.path.join("docs", "RESUME_BULLETS.md")]:
        p = os.path.join(ROOT, rel)
        lines = open(p, encoding="utf-8").read().splitlines()
        assert vr.count_list_mismatches(lines) == [], rel


def test_readme_2_7_scope_sentence_matches_table():
    """只检查品类边界段落，其他章节可以合法出现相同数值。"""
    import csv
    path = os.path.join(ROOT, "output", "tables", "mc_scope_boundary_sensitivity.csv")
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = {r["口径"]: r for r in csv.DictReader(f)}
    base, expanded = rows["主口径：标题含咖啡液"], rows["并入全部漏检候选"]
    assert (float(base["每100ml中位"]), float(expanded["每100ml中位"])) == (4.5, 4.37)
    readme = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()
    sentence = readme.split("<!-- AUTO:scope_sentence -->")[1].split("<!-- END AUTO:scope_sentence -->")[0]
    assert "价格中枢从 19.98 变到 20.10，每 100ml 中位从 4.50 变到 4.37" in sentence
