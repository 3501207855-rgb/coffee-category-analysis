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
    """评审发现 2.7 结尾写 20.61 / 4.39，与表里的 20.10 / 4.34 矛盾。"""
    readme = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()
    assert "价格中枢从 19.98 变到 20.10，每 100ml 中位从 4.50 变到 4.34" in readme
    for bad in ["20.61", "4.39"]:
        assert bad not in readme
