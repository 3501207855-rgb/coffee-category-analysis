"""检查独立发布的 PDF 与 Excel。只读原文件，不在空目录重算时引入二进制产物。"""
import argparse
import csv
from datetime import datetime
from hashlib import sha256
from html import unescape
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parents[1]
PDF = "output/pdf/coffee-brief.pdf"
PRINT = "docs/portfolio.html"
BOOK = "outputs/coffee-20261226/coffee-review.xlsx"
TABLES = ["mc_price_review", "mc_review_followup", "mc_review_trace", "mc_review_query_plan"]
MANIFEST = "docs/release.json"
URL = "https://github.com/3501207855-rgb/coffee-category-analysis"


def require(test, message):
    if not test:
        raise ValueError(message)


def fingerprints(root):
    result = {}
    for name in [PDF, BOOK, PRINT, *(f"output/tables/{name}.csv" for name in TABLES)]:
        path = root / name
        content = path.read_text("utf-8").encode("utf-8") if path.suffix in (".html", ".csv") else path.read_bytes()
        result[name] = sha256(content).hexdigest()
    return result


def check_fingerprints(actual, signed_off):
    changed = sorted(k for k in set(actual) | set(signed_off) if actual.get(k) != signed_off.get(k))
    require(not changed, "发布文件或输入与已复核版本不符，请复核 PDF 与 Excel 后再更新指纹 " + ", ".join(changed))


def check_pdf(root):
    # 仅对应 print_portfolio.cjs 输出的 Chromium PDF，无意解析任意压缩对象流。
    doc = (root / PDF).read_bytes()
    require(doc.startswith(b"%PDF-") and doc.rstrip().endswith(b"%%EOF"), "简报文件不完整")
    require(len(re.findall(rb"/Type\s*/Page\b", doc)) == 2, "简报页数应为 2")
    links = [v.decode("ascii") for v in re.findall(rb"/URI\s*\((.*?)\)", doc)]
    expected = re.findall(r'href="([^"]+)"', (root / PRINT).read_text("utf-8"))
    require(len(links) == 9 and sorted(links) == sorted(map(unescape, expected)), "PDF 链接与打印源不符")
    return links


def cells(sheet, strings):
    values, formula = {}, {}
    for elem in sheet.iterfind(".//{*}c"):
        address, kind = elem.get("r"), elem.get("t")
        require(kind != "e", f"工作簿含错误单元格 {address}")
        value = elem.findtext("{*}v", "")
        if kind == "s":
            value = strings[int(value)]
        elif kind == "n" and value:
            value = float(value)
        if elem.find("{*}f") is not None:
            formula[address] = elem.findtext("{*}f")
        values[address] = value
    return values, formula


def check_book(root):
    def records(stem):
        with (root / "output/tables" / f"mc_{stem}.csv").open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    queue, traces = records("price_review"), records("review_trace")
    follow = {r["item_id"]: r for r in records("review_followup")}
    with ZipFile(root / BOOK) as z:
        def xml(name):
            return ET.fromstring(z.read(f"xl/{name}.xml"))
        require(z.testzip() is None, "Excel 压缩包损坏")
        tabs = [s.get("name") for s in xml("workbook").iterfind(".//{*}sheet")]
        require(tabs == ["核价进度", "逐条核价", "展示记录", "活动试算"], "工作簿页签不符")
        strings = ["".join(x.itertext()) for x in xml("sharedStrings")]
        sheets = [xml(f"worksheets/sheet{i}") for i in range(1, 5)]
        for i, area in enumerate([f"B8:V{8+len(queue)}", f"B8:N{8+len(traces)}"], 1):
            table = xml(f"tables/table{i}")
            require(table.get("ref") == table.find("{*}autoFilter").get("ref") == area, f"筛选区域不完整 {area}")
            require(sheets[i].find(".//{*}pane").get("state") == "frozen", f"缺少冻结窗格 {tabs[i]}")
        dropdown = sheets[1].find('.//{*}dataValidation[@type="list"]')
        require(dropdown is not None and dropdown.get("sqref") == f"F9:F{8+len(queue)}"
                and "同规格同条件" in dropdown.findtext("{*}formula1"), "核价状态选项不完整")
        books = [cells(sheet, strings) for sheet in sheets]
    (home, hf), (task, tf), (prices, _), (activity, af) = books
    require([home[c+"26"] for c in "CDEFGH"] == [len(queue), len(queue), 0, 0, 0,
            sum(r["复采原词数"] == "0" for r in follow.values())], "进度表起始状态不符")
    require(all(hf[c+"26"].startswith("SUM(") for c in "CDEFGH"), "进度表合计须随复核更新")
    for i, row in enumerate(queue, 9):
        info = follow[row["item_id"]]
        label = f'{row["brand"]}  {float(row["spec_value"]):g} ml × {float(row["unit_count"]):g}'
        require([task[f"{c}{i}"] for c in "BCDEFPQRSTUV"] ==
                [label, row["item_id"], "待核", float(row["price"]), "待核", float(row["unit_count"]),
                 float(row["spec_value"]), row["shop_clean"] or "未显示", row["watch"], info["观察状态"],
                 int(info["再次命中波次"]), row["title"]], f"逐条核价第 {i} 行与候选或复检结果不符")
        require(all(task.get(f"{c}{i}", "") == "" for c in "GHIJKLMNO"), f"第 {i} 行不得预填到手价或核价证据")
        require("人工可比" in tf[f"D{i}"] and f"G{i}/H{i}" in tf[f"O{i}"], f"第 {i} 行缺少核价公式")
    for i, row in enumerate(traces, 9):
        require([prices.get(f"{c}{i}", "") for c in "BCEFGHIJKLMN"] ==
                [row["item_id"], row["阶段"], float(row["price"]), row["keyword"], int(row["page"]),
                 int(row["is_ad"]), row["基线同词"], row["source_file"], int(row["csv_record"]),
                 row["标题同基线"], row["shop"], row["title"]], f"展示记录第 {i} 行与原表不符")
        observed = datetime.fromisoformat(row["collected_at"]) - datetime(1899, 12, 30)
        require(abs(observed.total_seconds() - prices[f"D{i}"] * 86400) < .01, f"第 {i} 行时间不符")
    require("虚构" in activity["C3"], "活动预设须标为虚构")
    require([activity[f"G{i}"] for i in range(7, 15)] ==
            [42, 2.5, 5.4, .4, 49.48, "达到目标", -10, "需补货或限量"], "活动示例数值不符")
    require(all(f"G{i}" in af for i in range(7, 15)), "活动结果须使用公式")
    links = [f.split('"')[1] for _, forms in books for f in forms.values() if f.startswith("HYPERLINK(")]
    require(sorted(links) == sorted(f"{URL}/blob/master/output/tables/{t}.csv" for t in TABLES),
            "工作簿来源链接不符")
    return links


def check(root):
    for target in check_pdf(root) + check_book(root):
        if target != URL:
            prefix = URL + "/blob/master/"
            require(target.startswith(prefix) and (root / target.removeprefix(prefix)).is_file(),
                    f"附件链接无对应文件 {target}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fingerprints", action="store_true", help="检查内容后打印当前指纹，不写入清单")
    options = parser.parse_args()
    try:
        check(ROOT)
        current = fingerprints(ROOT)
        if options.fingerprints:
            print(json.dumps(current, ensure_ascii=False, indent=2))
        else:
            check_fingerprints(current, json.loads((ROOT / MANIFEST).read_text("utf-8")))
            print("附件验证通过，已核对两页简报、核价表、逐条展示记录及对应数据版本。")
    except (OSError, ValueError, BadZipFile, KeyError, AttributeError, ET.ParseError, IndexError) as exc:
        raise SystemExit(f"附件校验失败 {exc}") from exc


if __name__ == "__main__":
    main()
