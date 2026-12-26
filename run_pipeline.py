"""从仓库内原始 CSV 和冻结的人工标注重建。--check 在空目录中比对发布版本。"""
import argparse
import csv
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent
STEPS = [
    "analyze.py", "analyze_text.py", "build_multichannel.py", "audit_inputs.py",
    "analyze_multichannel.py", "analyze_quality.py", "analyze_demand.py",
    "analyze_pricing.py", "review_history.py", "analyze_segments.py", "analyze_crossday.py",
    "analyze_effect_separation.py", "analyze_multiday.py", "analyze_h7_robustness.py",
    "analyze_drift_caliber.py", "sample_parse_accuracy.py", "parse_accuracy_report.py",
    "audit_scope_boundary.py --score", "audit_classifiers.py --score",
    "build_readme.py", "build_report.py", "verify_readme.py",
    "build_readme.py --check", "build_report.py --check",
]
DOCS = ["README.md", "SUMMARY.md", "docs/INTERVIEW_QA.md", "docs/RESUME_BULLETS.md",
        "docs/METHODS.md", "docs/visual_report.html", "docs/price-check.svg", "docs/portfolio.html"]
INPUT_DIRS = ("data/raw", "data/raw_mc", "data/manual")
# 这是早期标注的来源快照，保留在历史路径，不属于流水线输出。
ARCHIVE = "data/processed/parse_accuracy_labels.csv"


def command(args, root):
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8",
               MPLBACKEND="Agg", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
               MKL_NUM_THREADS="1", PYTHONDONTWRITEBYTECODE="1")
    result = subprocess.run([sys.executable, *args], cwd=root, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    if result.returncode:
        print("\n".join(result.stdout.splitlines()[-50:]))
        raise RuntimeError(f"步骤失败 {' '.join(args)}")
    return result.stdout


def run(root, tests=True):
    for spec in STEPS:
        path = root / "src" / spec.split()[0]
        if not path.is_file():
            raise FileNotFoundError(f"缺少必需脚本 {path}")
    for i, spec in enumerate(STEPS, 1):
        name, *args = spec.split()
        print(f"[{i:02}/{len(STEPS)}] {spec}", flush=True)
        output = command([str(Path("src") / name), *args], root)
        if name == "verify_readme.py":
            print(output.strip())
    if tests:
        print(command(["-m", "pytest", "tests", "-q", "--tb=short"], root).strip())


def copy_inputs(source, dest):
    """不复制任何已有派生表、图、缓存、凭据或历史标注快照。"""
    for directory, pattern in [*((d, "*.csv") for d in INPUT_DIRS), ("src", "*.py"), ("src", "*.js"),
                               ("src", "*.html"), ("src", "*.css"), ("tests", "*.py"),
                               ("docs", "*.md")]:
        (dest / directory).mkdir(parents=True, exist_ok=True)
        for file in (source / directory).glob(pattern):
            shutil.copyfile(file, dest / directory / file.name)
    for name in ["README.md", "SUMMARY.md", "run_pipeline.py", "requirements.txt"]:
        shutil.copyfile(source / name, dest / name)
    (dest / "data/processed").mkdir(exist_ok=True)
    (dest / "output/tables").mkdir(parents=True, exist_ok=True)


def csv_outputs(root):
    files = {p.relative_to(root).as_posix() for folder in ["data/processed", "output/tables"]
             for p in (root / folder).glob("*.csv")}
    return files - {ARCHIVE}


def same_field(a, b):
    """仅容忍跨系统浮点尾差。ID、整数计数、缺失与极小 p 值保持可区分。"""
    if a == b:
        return True
    if not any(c in a + b for c in ".eE"):
        return False
    try:
        x, y = float(a), float(b)
    except ValueError:
        return False
    return math.isfinite(x) and math.isfinite(y) and math.isclose(x, y, rel_tol=1e-12, abs_tol=0)


def diff_csv(left, right):
    with left.open(encoding="utf-8-sig", newline="") as lf, right.open(encoding="utf-8-sig", newline="") as rf:
        from itertools import zip_longest
        for n, (old, new) in enumerate(zip_longest(csv.reader(lf), csv.reader(rf)), 1):
            if old is None or new is None or len(old) != len(new):
                return f"第 {n} 行或字段数不符"
            if old != new:
                for col, (a, b) in enumerate(zip(old, new), 1):
                    if n == 1 and a != b or not same_field(a, b):
                        return f"第 {n} 行第 {col} 列 {a[:70]!r} → {b[:70]!r}"
    return ""


def compare(expected, rebuilt):
    original, current = csv_outputs(expected), csv_outputs(rebuilt)
    errors = [f"产物清单不符 {f}" for f in sorted(original ^ current)]
    for path in sorted(original & current):
        diff = diff_csv(expected / path, rebuilt / path)
        if diff:
            errors.append(f"{path} {diff}")
    for path in DOCS:
        old, new = expected / path, rebuilt / path
        if not old.is_file() or not new.is_file() or old.read_text("utf-8") != new.read_text("utf-8"):
            errors.append(f"文档未同步 {path}")
    for folder in INPUT_DIRS:
        original = {p.name for p in (expected / folder).glob("*.csv")}
        scratch = {p.name for p in (rebuilt / folder).glob("*.csv")}
        for name in sorted(original | scratch):
            if (name not in original or name not in scratch or
                    (expected / folder / name).read_bytes() != (rebuilt / folder / name).read_bytes()):
                errors.append(f"运行改写了输入 {folder}/{name}")
    if errors:
        raise RuntimeError("\n".join(errors))
    print(f"空目录复现通过，核对 {len(current)} 份 CSV、{len(DOCS)} 份文档、原始 CSV 及冻结标注。")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="只读检查已发布产物")
    parser.add_argument("--skip-tests", action="store_true", help="仅限调试，跳过 pytest")
    options = parser.parse_args(argv)
    started = time.monotonic()
    try:
        if options.check:
            with tempfile.TemporaryDirectory(prefix="coffee-check-") as name:
                temp = Path(name)
                copy_inputs(ROOT, temp)
                run(temp, tests=not options.skip_tests)
                compare(ROOT, temp)
            # 附件只与已复现的数据交叉核对，从不作为上游输入。
            print(command(['src/verify_release.py'], ROOT).strip())
        else:
            run(ROOT, tests=not options.skip_tests)
    except (OSError, RuntimeError) as exc:
        print(f"复现失败\n{exc}", file=sys.stderr)
        return 1
    print(f"用时 {time.monotonic() - started:.1f} 秒")
    return 0


if __name__ == "__main__":
    sys.exit(main())
