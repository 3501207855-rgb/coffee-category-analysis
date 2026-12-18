# -*- coding: utf-8 -*-
"""一条命令跑完整条链路：建库 -> 指标 -> 表格 -> 校验 -> 测试。

为什么需要这个脚本
------------------
此前复现要手动按顺序跑十来个脚本。顺序错了结果就错：比如先跑
verify_readme.py 再跑 build_readme.py，或者在分析脚本之前忘了重建
mc_obs.csv，校验会以退出码 1 失败，但失败原因与真正的问题无关。
「跑不起来」和「结论错了」被混成了一件事。

所以这里把顺序固化成一条链：
  1) 先建库（data/raw_mc -> data/processed），产出被所有下游脚本依赖的表；
  2) 再算指标（分析脚本），产出 output/tables/*.csv；
  3) 再生成 README 的自动表格（build_readme.py）；
  4) 最后校验（verify_readme.py）与自动表格一致性（build_readme.py --check）；
  5) 再跑单元测试。
任何一步失败就立刻停下并打印失败的那一步，不继续往下跑——
避免用半成品数据生成出「看起来正常」的 README。

用法：
    python run_pipeline.py            # 完整跑一遍
    python run_pipeline.py --skip-tests   # 跑数据与校验，跳过 pytest
退出码 0 表示全链路通过。
"""
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "src")

# (阶段, 脚本, 说明)
# 顺序是硬约束：建库 -> 指标 -> 表格 -> 校验 -> 测试
STEPS = [
    ("建库", "build_multichannel.py", "data/raw_mc -> data/processed（被所有下游依赖）"),
    ("指标", "analyze_multichannel.py", "跨平台、多批次漂移、效应对比、复检、图"),
    ("指标", "analyze_quality.py", "质量标记、敏感性、临期促销、单位成本"),
    ("指标", "analyze_demand.py", "需求侧三口径、覆盖率、头部集中度"),
    ("指标", "analyze_segments.py", "子市场分段、关键词分层、假设族 + BH-FDR"),
    ("跨天", "analyze_crossday.py", "跨天复检（独立模块，不受 DATA_CUTOFF 约束）"),
    ("跨天", "analyze_effect_separation.py", "天效应 / 时刻效应四组分离对照"),
    ("跨天", "analyze_multiday.py", "三天固定 12 词面板两两对照（12-14/12-15/12-17）"),
    ("跨天", "analyze_h7_robustness.py", "H7 留一法稳健性（逐折重建整条口径）"),
    ("跨天", "analyze_drift_caliber.py", "同日与跨天的同口径漂移对照"),
    ("准确率", "sample_parse_accuracy.py", "解析准确率抽样（固定面板）"),
    ("准确率", "build_parse_accuracy_gt.py", "人工真值表"),
    ("准确率", "parse_accuracy_report.py", "准确率报告"),
    ("边界", "audit_scope_boundary.py", "品类边界抽样清单"),
    ("边界", "audit_scope_boundary.py --score", "品类边界打分"),
    ("审计", "audit_classifiers.py --score", "三个分类器的人工审计打分"),
    ("表格", "build_readme.py", "生成 README 的自动表格"),
    ("校验", "verify_readme.py", "校验 README / SUMMARY 的关键数字"),
    ("校验", "build_readme.py --check", "校验 README 自动表格是最新的"),
]


def run(script_args):
    """跑一个脚本，返回 (是否成功, 输出)。"""
    cmd = [sys.executable] + script_args
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return p.returncode == 0, (p.stdout or "") + (p.stderr or "")


def main():
    skip_tests = "--skip-tests" in sys.argv
    t0 = time.time()
    print("=" * 72)
    print("咖啡液品类分析 · 全链路运行")
    print("=" * 72)

    for i, (stage, script, desc) in enumerate(STEPS, 1):
        parts = script.split()
        path = os.path.join(SRC, parts[0])
        if not os.path.exists(path):
            print("[%2d/%d] %-6s %-40s 跳过（脚本不存在）" % (i, len(STEPS), stage, script))
            continue
        args = [path] + parts[1:]
        print("[%2d/%d] %-6s %-40s %s" % (i, len(STEPS), stage, script, desc), flush=True)
        ok, out = run(args)
        if not ok:
            print()
            print("=" * 72)
            print("链路在第 %d 步失败：%s" % (i, script))
            print("=" * 72)
            tail = out.strip().splitlines()[-40:]
            print("\n".join(tail))
            print()
            print("后面的步骤没有运行——README 与结果表可能仍是上一轮的旧产物，"
                  "不要拿它们当本轮结论。")
            return 1
        print("      ✓ 通过")

    if not skip_tests:
        print("[%2d/%d] %-6s %-40s %s"
              % (len(STEPS) + 1, len(STEPS) + 1, "测试", "pytest tests/ -q",
                 "单元测试"), flush=True)
        ok, out = run(["-m", "pytest", os.path.join("tests"), "-q"])
        print(out.strip()[-1200:])
        if not ok:
            print()
            print("链路在单元测试这一步失败。")
            return 1
        print("      ✓ 通过")

    print()
    print("=" * 72)
    print("全链路通过，用时 %.1f 秒" % (time.time() - t0))
    print("=" * 72)
    print("下一步：python src/verify_readme.py 的输出即为「文档数字 vs 数据」的最终核对。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
