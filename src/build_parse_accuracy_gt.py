# -*- coding: utf-8 -*-
"""生成人工标注真值 data/manual/parse_accuracy_gt.csv。

真值从哪来
----------
1) data/processed/parse_accuracy_labels.csv 是人工核对那一轮留下的标注快照：
   每条含标题、店铺、当时的解析结果，以及人工判定的 brand_ok / spec_ok / count_ok。
   快照里的解析结果就是"人工确认正确"的值，所以 ok=True 的行直接沿用这些值作为真值。
2) 人工判定为错误的行（15 行），真值在这里逐条写死——写的是人工重新判断的正确值，
   不是解析器的当前输出。
3) 抽样扩容后新增的 15 条，在这里逐条人工标注。

为什么这样拼
------------
真值必须来自人工判断，不能来自当前解析规则：否则规则一改，准确率会跟着自动变好，
分不清是"规则变好了"还是"真值被改软了"。
所以 ok=True 的行沿用标注快照，ok=False 的行在这里写死，两类都不依赖当前规则。

输出：data/manual/parse_accuracy_gt.csv
"""
import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

# 人工复核后的人工真值：只覆盖与解析器不一致的字段，其余沿用标注快照。
MANUAL = {
    # --- 人工判定为解析错误的行 ---
    "taobao_945788992024": dict(spec_value=None, spec_unit=None, count=None, count_known=None,
                                note="125g 是椰浆重量不是咖啡规格；3杯是饮用杯数不是包装件数"),
    "taobao_1072883766275": dict(spec_value=None, spec_unit=None, count=None, count_known=None,
                                note="3片 是规格形态不是件数"),
    "taobao_834938556813": dict(count=72, count_known=1, count_unit="枚",
                                note="24枚*3袋 双层包装，整体72枚"),
    "taobao_1082352956273": dict(spec_value=215.0, spec_unit="ml", count=None, count_known=None,
                                note="复核：215ml 是单瓶容量，标注为正确；错的是件数（12瓶与24瓶混写）"),
    "taobao_846556037931": dict(spec_value=18.0, spec_unit="ml", count=30, count_known=1,
                                count_unit="颗",
                                note="复核修订：标题写 540ml(18ml X 30颗)，单件规格 18ml、件数 30、整件量 540ml；"
                                     "旧规则不识别大写 X，把 540ml 当成单件规格会推出 16200ml 的失真整件量"),
    # --- 词典补充前的品牌漏识别 ---
    "taobao_1096558539576": dict(brand="拉瓦萨", note="词典缺词"),
    "taobao_697383502821": dict(brand="TRABLIT", note="词典缺词"),
    "taobao_938227247304": dict(brand="貂鼠", note="词典缺词"),
    "taobao_633900241735": dict(brand="DGF", note="词典缺词"),
    "taobao_1100378832158": dict(brand="权焠帮", note="词典缺词"),
    "taobao_1098715621786": dict(brand="礼想纪", note="词典缺词"),
    "taobao_593314529300": dict(brand="DGF", note="词典缺词"),
    "taobao_685268182750": dict(brand="CONF", note="词典缺词"),
    "taobao_670576991681": dict(brand="貂鼠", note="词典缺词"),
    "taobao_857862689824": dict(brand="奥乐齐", note="词典缺词"),
    "taobao_942430246433": dict(brand="炭仌", note="词典缺词"),
    "taobao_1053424830348": dict(brand="拉瓦萨", note="词典缺词"),
    # --- 扩容后新增的 15 条，人工逐条标注 ---
    "taobao_1098757883137": dict(brand="永璞", spec_value=18.0, spec_unit="g", count=50, count_known=1,
                                count_unit="杯", note="18g*【50杯】：单件18g共50杯"),
    "taobao_1093457576847": dict(brand="瑞幸", spec_value=15.0, spec_unit="ml", count=1, count_known=0,
                                count_unit=None, note="15ml 单条，无件数"),
    "taobao_1062978702396": dict(brand="半觅", spec_value=None, spec_unit=None, count=None,
                                count_known=None, count_unit=None, note="无规格无件数"),
    "taobao_948898069446": dict(brand="知乎知物", spec_value=None, spec_unit=None, count=None,
                                count_known=None, count_unit=None, note="10倍是浓缩倍数，不是规格"),
    "taobao_1093953534292": dict(brand="瑞幸", spec_value=15.0, spec_unit="ml", count=1, count_known=0,
                                count_unit=None, note="15ml 单条"),
    "taobao_1056428655726": dict(brand="未识别", spec_value=None, spec_unit=None, count=None,
                                count_known=None, count_unit=None, note="标题无品牌；店铺名华众堂无法确认是品牌"),
    "taobao_940554562656": dict(brand="未识别", spec_value=1.0, spec_unit="L", count=1, count_known=0,
                                count_unit=None, note="1L 整瓶；店铺名麦颗森无法确认是品牌"),
    "taobao_1095642341772": dict(brand="未识别", spec_value=None, spec_unit=None, count=None,
                                count_known=None, count_unit=None, note="猫超臻选为平台自有品牌，标题未标品牌"),
    "taobao_725619003535": dict(brand="未识别", spec_value=None, spec_unit=None, count=None,
                                count_known=None, count_unit=None, note="香精类商品，标题无品牌"),
    "taobao_1010551215886": dict(brand="未识别", spec_value=None, spec_unit=None, count=None,
                                count_known=None, count_unit=None, note="标题无品牌"),
    "taobao_1073901645166": dict(brand="京东京造", spec_value=18.0, spec_unit="ml", count=30, count_known=1,
                                count_unit="颗", note="单颗18ml共30颗；整箱2盒，标价对应540ml还是1080ml不确定"),
    "taobao_977761099280": dict(brand="瑞幸", spec_value=None, spec_unit=None, count=None,
                                count_known=None, count_unit=None, note="32粒装/2粒装两个规格混写，规格与件数均不可判定"),
    "taobao_1092777213774": dict(brand="金猫", spec_value=25.0, spec_unit="g", count=25, count_known=1,
                                count_unit=None, note="25gx25，单件25g共25份"),
    "taobao_1073035833158": dict(brand="知乎知物", spec_value=15.0, spec_unit="g", count=15, count_known=1,
                                count_unit="颗", note="15g*15颗"),
    "taobao_945702881834": dict(brand="星巴克", spec_value=25.0, spec_unit="ml", count=20, count_known=1,
                                count_unit=None, note="25mL*20，件数单位未写明"),
}


def _norm(v):
    if v is None:
        return None
    try:
        if pd.isna(v):
            return None
    except Exception:
        pass
    return v


def main():
    if "--rebuild-labels" not in sys.argv:
        raise SystemExit("冻结标注不由常规复现重写。单独重建须指定 --rebuild-labels")
    proc = os.path.join(ROOT, "data", "processed")
    labels = pd.read_csv(os.path.join(proc, "parse_accuracy_labels.csv"), encoding="utf-8-sig")
    sample = pd.read_csv(os.path.join(proc, "parse_accuracy_sample.csv"), encoding="utf-8-sig")
    sku = pd.read_csv(os.path.join(proc, "mc_sku.csv"), encoding="utf-8-sig")
    known = sku.set_index(["platform", "item_id"])["count_known"].to_dict()

    rows = []
    for _, r in sample.iterrows():
        key = r["sample_key"]
        lrow = labels[labels["sample_key"] == key]
        m = MANUAL.get(key, {})
        if len(lrow):
            lrow = lrow.iloc[0]
            brand = _norm(lrow["parsed_brand"]) if lrow["brand_ok"] else None
            spec_v = _norm(lrow["parsed_spec_value"]) if lrow["spec_ok"] else None
            spec_u = _norm(lrow["parsed_spec_unit"]) if lrow["spec_ok"] else None
            count = _norm(lrow["parsed_unit_count"]) if lrow["count_ok"] else None
            ck = known.get((r["platform"], r["item_id"]), 0)
            note = str(lrow["reviewer_note"])
        else:
            brand = spec_v = spec_u = count = None
            ck = known.get((r["platform"], r["item_id"]), 0)
            note = ""
        brand = m.get("brand", brand)
        spec_v = m.get("spec_value", spec_v)
        spec_u = m.get("spec_unit", spec_u)
        count = m.get("count", count)
        ck = m.get("count_known", ck)
        count_unit = m.get("count_unit")
        note = m.get("note", note)
        rows.append({
            "sample_key": key, "layer": r["_layer"], "platform": r["platform"],
            "item_id": r["item_id"], "title": r["title"], "shop": r["shop"],
            "gt_brand": brand if brand is not None else "",
            "gt_spec_value": "" if spec_v is None else spec_v,
            "gt_spec_unit": spec_u if spec_u is not None else "",
            "gt_count": "" if count is None else count,
            "gt_count_known": "" if ck is None else ck,
            "gt_count_unit": count_unit if count_unit is not None else "",
            "gt_note": note,
        })

    gt = pd.DataFrame(rows)
    out = os.path.join(ROOT, "data", "manual", "parse_accuracy_gt.csv")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    gt.to_csv(out, index=False, encoding="utf-8-sig", lineterminator="\n")
    print("真值行数: %d（人工订正 %d 行）" % (len(gt), len(MANUAL)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
