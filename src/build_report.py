"""从发布表生成不依赖网络的交互报告和 GitHub 可直接显示的主图。"""
import argparse
import csv
from html import escape
import json
from pathlib import Path
import sys

SRC = Path(__file__).resolve().parent
ROOT = SRC.parent
OUT = ROOT / "docs"
TABLES = ROOT / "output" / "tables"


def read(table, cols=None):
    with (TABLES / f"{table}.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError(f"没有数据 {table}")
    if cols:
        return [{k: r[k] for k in cols} for r in rows]
    return rows


def payload():
    shortlist = read("mc_price_review")
    case = [r for r in shortlist if r["brand"] == "瑞幸" and float(r["spec_value"]) == 18
            and r["spec_unit"] == "ml" and float(r["unit_count"]) == 32]
    if not case:
        raise ValueError("18 ml × 32 案例已不在核价清单，请重新选择案例")
    pairs = read("mc_multiday_pairs", ["对照号", "前侧", "后侧", "平台", "同天", "词数",
                                      "复现率（前侧为基数）", "复现率（后侧为基数）"])
    audit = [r for r in read("classifier_audit_metrics") if r["类别"] == "【合计】"]
    h7 = read("mc_h7_leave_one_batch_out", ["折类型", "是否有效折", "H7_判定", "H7_FDR_q值",
                                                 "H7_效应量r_CI95下", "H7_效应量r_CI95上"])
    # 推断保持表内完整精度。报告仅展示四位小数，预防跨平台尾差生成伪变更。
    for row in h7:
        if row["H7_FDR_q值"]:
            row["H7_FDR_q值"] = f'{float(row["H7_FDR_q值"]):.4f}'
    page = [r for r in read("mc_page_overlap") if "_cron" in r["批次文件"]]
    return {
        "caseIds": [r["item_id"] for r in case], "items": shortlist,
        "threshold": read("mc_price_threshold"), "forms": read("mc_form_sensitivity"),
        "weights": read("mc_demand_weighted"), "bands": read("mc_priceband_supply_vs_demand"),
        "waves": read("mc_multiday_waves"), "pairs": pairs,
        "comparisons": read("mc_multiday_composition"), "diagnostics": read("mc_multiday_sensitivity"),
        "audit": audit, "h7": h7,
        "page": {"repeat": sum(int(r["两页重复ID数"]) for r in page),
                 "total": sum(int(r["第二页ID数"]) for r in page)},
    }


def inline_json(data):
    """脚本内 JSON 不能让商品标题提前结束 script 标签。"""
    encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return encoded.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def cover(data):
    """点位按价格线性排列。标记与文字均为 SVG 原生元素，保留可访问说明。"""
    rows = [r for r in data["items"] if r["item_id"] in data["caseIds"]]
    rows.sort(key=lambda r: (float(r["price"]), r["item_id"]))
    parts = ['''<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="400" viewBox="0 0 1080 400" role="img" aria-labelledby="title desc">
<title id="title">瑞幸 18 ml × 32 标称规格的淘宝链接</title>
<desc id="desc">横条长度代表每个商品 ID 的展示价中位数。需要确认默认规格、优惠与实际到手价。</desc>
<rect width="1080" height="400" rx="16" fill="#f5f3ec"/>
<rect x="0" y="0" width="1080" height="80" rx="16" fill="#123f36"/>
<rect y="54" width="1080" height="26" fill="#123f36"/>
<g font-family="Microsoft YaHei, PingFang SC, Noto Sans CJK SC, sans-serif" fill="#193c33">
<text x="36" y="50" font-weight="bold" font-size="27" fill="#ffffff">瑞幸咖啡液  /  18 ml × 32</text>
<text x="1040" y="49" font-size="18" text-anchor="end" fill="#e1ecdf">淘宝   ·   同标称规格   ·   结算价待核</text>
<g font-size="16" fill="#526b61"><text x="36" y="115">店名线索</text>
<text x="211" y="115">ID 尾号</text><text x="344" y="115">链接展示价中位（元）</text>
<text x="1038" y="115" text-anchor="end">观察次数</text></g>''']
    maximum = max(float(r["price"]) for r in rows)
    for i, r in enumerate(rows):
        price = float(r["price"])
        width = price / maximum * 485
        color = "#a84924" if price == float(rows[0]["price"]) else "#206758"
        y = 151 + i * 42
        shop = escape(r["shop_clean"] or "未识别")
        parts += [
            f'<text x="36" y="{y + 6}" font-size="19">{shop}</text>',
            f'<text x="211" y="{y + 6}" font-family="monospace" font-size="19">{escape(r["item_id"][-6:])}</text>',
            f'<rect x="344" y="{y - 8}" width="485" height="16" rx="3" fill="#e4e7de"/>',
            f'<rect x="344" y="{y - 8}" width="{width:.3f}" height="16" rx="3" fill="{color}"/>',
            f'<text x="920" y="{y + 7}" fill="{color}" font-size="21" font-weight="bold" text-anchor="end">{price:.2f}</text>',
            f'<text x="1018" y="{y + 6}" font-size="19" text-anchor="end">{int(r["observations"])}</text>',
        ]
    parts.append('''<path d="M36 349H1040" stroke="#c4cfc6"/>
<text x="36" y="380" fill="#87401e" font-weight="bold" font-size="17">先核实两条同店同标题的低价链接</text>
<text x="1040" y="380" fill="#526b61" font-size="16" text-anchor="end">列表页记录  /  2026.12.14</text></g></svg>''')
    return "\n".join(parts) + "\n"


def rendered():
    data = payload()
    text = (SRC / "report.html").read_text(encoding="utf-8")
    for token, content in [
        ("@@CSS@@", (SRC / "report.css").read_text(encoding="utf-8")),
        ("@@JS@@", (SRC / "report.js").read_text(encoding="utf-8")),
        ("@@DATA@@", inline_json(data)),
    ]:
        if text.count(token) != 1:
            raise ValueError(f"模板占位符缺失或重复 {token}")
        text = text.replace(token, content)
    return {"visual_report.html": text, "price-check.svg": cover(data)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for name, text in rendered().items():
        target = OUT / name
        if args.check:
            if not target.exists() or target.read_text(encoding="utf-8") != text:
                raise SystemExit(f"未同步 {name}，请运行 python src/build_report.py")
        else:
            target.write_text(text, encoding="utf-8", newline="\n")
        print(name, "已核对" if args.check else "已生成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
