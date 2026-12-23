# -*- coding: utf-8 -*-
"""可视化报告 docs/visual_report.html 的守卫测试。

页面数字与 README / output/tables 同源；这里锁住三件事：
1. 文件存在、自包含（只有字体外链，没有外部脚本/图片）；
2. 核心数字与延长窗口口径没有漂移；
3. 3D 柱阵的 preserve-3d 上下文还在（曾因 #bars 缺少它而退化成平面）。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HTML_PATH = os.path.join(ROOT, "docs", "visual_report.html")
README_PATH = os.path.join(ROOT, "README.md")


def _html():
    with open(HTML_PATH, encoding="utf-8") as fh:
        return fh.read()


def test_visual_report_exists_and_is_self_contained():
    html = _html()
    assert os.path.getsize(HTML_PATH) > 30000
    # 只有一段内联脚本，无外部脚本 / 外部图片；外链只允许字体
    assert not re.search(r"<script[^>]+src=", html)
    assert not re.search(r"<img[^>]+src=['\"]https?://", html)
    assert html.count("<script>") == 1
    # preconnect + stylesheet 两处字体外链
    assert html.count("fonts.googleapis.com") == 2
    for anchor in ['id="structure"', 'id="form"', 'id="time"',
                   'id="audit"', 'id="reproduce"', 'id="bars"', 'id="waveLabels"']:
        assert anchor in html, anchor


def test_visual_report_core_numbers_present():
    html = _html()
    # 三重心 / 形态单位成本 / 复现率衰减 / 换血构成 / H7 / 分类器审计
    for needle in ["19.98", "16.80", "37.38", "10.76", "1.88", "3.29",
                   "91.4", "57.4", "29.7", "28.6", "47.3", "66.9",
                   "12.80", "25.90", "18.90", "20.80", "15.80",
                   "0.0132", "0.1459", "51.4", "74.0", "54.0",
                   "68.2", "65.5", "\u221226.74", "12-18", "12-19", "12-22",
                   "12-23", "5.47", "68.5", "17.98",
                   "7 \u4e2a\u91c7\u6837\u65e5"]:
        assert needle in html, needle


def test_visual_report_3d_scene_keeps_preserve_3d_chain():
    """回归：.scene / .bar 都有 preserve-3d，但中间的 #bars 没有时柱体会被压平。"""
    html = _html()
    assert "#bars{transform-style:preserve-3d}" in html
    assert ".scene{position:absolute" in html and "transform-style:preserve-3d" in html
    assert "function fitScene()" in html
    assert "scale3d(var(--sc,1),var(--sc,1),var(--sc,1))" in html


def test_visual_report_extended_window_matches_readme():
    html = _html()
    readme = open(README_PATH, encoding="utf-8").read()
    # 页面写明延长窗口：2026-12-19 至 2027-01-08，每天 15:00，共 21 个自然日
    assert "12-19 → 01-08" in html
    assert "每天 15:00" in html
    assert "21 个自然日" in html
    assert "2026-12-19 至 2027-01-08" in readme
    assert "每天 15:00 一个时点" in readme
    # 单时点不能宣称能补齐「选词 vs 选时」
    assert "目标是补齐「选词 vs 选时」" not in html
