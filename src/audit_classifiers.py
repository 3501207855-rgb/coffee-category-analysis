# -*- coding: utf-8 -*-
"""用冻结的标注和当前规则输出生成混淆矩阵。

商品形态和品牌分层分别在分层抽取的 50 个链接上比较。
品类边界来自两个抽样框，仅有一个标注列，禁止复制后计算一致性。
列名“店铺类型”沿用历史标注，其实比较的是 brand_tier，并非店铺授权。
"""
import os
import random
import sys

import pandas as pd
from audit_inputs import align

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANUAL = os.path.join(ROOT, "data", "manual")
TAB = os.path.join(ROOT, "output", "tables")
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)

import analyze  # noqa: E402
import build_multichannel as bm  # noqa: E402
import config  # noqa: E402
import quality  # noqa: E402

SEED = 20261215
N_PER_CLASSIFIER = 50

FORM_CLASSES = ["浓缩小包装", "即饮瓶罐装", "商用大包装", "未判定"]
SHOP_CLASSES = ["品牌", "长尾店铺", "未识别"]
SCOPE_CLASSES = ["属品类", "非品类", "边界模糊"]


def _norm_item_id(v):
    s = str(v).strip()
    if s.endswith(".0"):
        s = s[:-2]
    return s


def make_key(prefix, platform, item_id):
    """样本键 = 分类器前缀 + 平台 + 商品ID（与边界审计同一套规则）。"""
    return "%s_%s_%s" % (prefix, platform, _norm_item_id(item_id))


def classifier_frame():
    """按主链路口径重算三个分类器的输出（观测 -> 商品层 -> 分类器）。"""
    obs = bm.enrich(bm.load_mc_raw())
    obs = config.slice_by_cutoff(obs)
    obs = quality.flag_quality(obs)
    sku, scope = bm.build_sku_scope(obs)

    # 商品形态：与 analyze_demand.enrich_scope 完全相同的调用方式
    def _form(row):
        return quality.product_form(row["title"], row.get("unit_name"),
                                    row.get("spec_value"), row.get("spec_unit"))

    scope = scope.copy()
    scope["form"] = [_form(r) for _, r in scope.iterrows()]

    # 店铺类型：品牌解析 + 店铺清洗，与 analyze_multichannel 同源
    sku = sku.copy()
    parsed = [analyze.parse_brand(t, s) for t, s in zip(sku["title"], sku["shop"])]
    sku["brand"] = [p[0] for p in parsed]
    sku["shop_brand"] = [p[2] if p[2] else "" for p in parsed]
    tier = ["未识别"] * len(sku)
    for i, (b, sb) in enumerate(zip(sku["brand"], sku["shop_brand"])):
        if b != "未识别":
            tier[i] = "品牌"
        elif sb != "":
            tier[i] = "长尾店铺"
    sku["brand_tier"] = tier
    return scope, sku


def _fixed_panel(pool, prefix, n, rng):
    """固定面板抽样：已抽中且仍在池中的保留，只补抽差额。"""
    pool = pool.copy()
    pool["_key"] = [make_key(prefix, r["platform"], r["item_id"]) for _, r in pool.iterrows()]
    return pool


def _stratified_take(pool, n, rng):
    """按 stratum 列轮转抽样，保证每个类别都被抽到，而不是被大类吃掉。"""
    if "stratum" not in pool.columns:
        return pool.sample(n=min(n, len(pool)), random_state=rng.randrange(1 << 30))
    groups = [(k, list(g.index)) for k, g in pool.groupby("stratum")]
    picked = []
    idx = 0
    while len(picked) < n and any(len(g[1]) > 0 for g in groups):
        k, idxs = groups[idx % len(groups)]
        if idxs:
            j = rng.randrange(len(idxs))
            picked.append(idxs.pop(j))
            groups[idx % len(groups)] = (k, idxs)
        idx += 1
        if idx > 100000:
            break
    return pool.loc[picked]


def build_sample():
    """生成抽样清单（不含人工标注）。"""
    os.makedirs(MANUAL, exist_ok=True)
    rng = random.Random(SEED)
    scope, sku = classifier_frame()
    rows = []

    tb = scope[(scope["platform"] == "taobao") & (scope["in_scope"] == 1)].copy()
    tb["form"] = tb["form"].fillna("未判定")
    tb["stratum"] = tb["form"]
    pool = tb[["platform", "item_id", "title", "shop", "form", "stratum"]].copy()
    got = _stratified_take(pool, N_PER_CLASSIFIER, rng)
    for _, r in got.iterrows():
        rows.append({
            "sample_key": make_key("form", r["platform"], r["item_id"]),
            "classifier": "商品形态", "platform": r["platform"],
            "item_id": _norm_item_id(r["item_id"]),
            "title": r["title"], "shop": r["shop"],
            "classifier_output": r["form"],
            "true_label": "", "annotator_a": "", "annotator_b": "",
            "annotator_a_note": "", "annotator_b_note": "",
        })

    sk = scope[(scope["platform"] == "taobao") & (scope["in_scope"] == 1)].copy()
    # 店铺类型直接在 scope 上按 analyze_multichannel 的同一套规则重算，
    # 不从 sku merge：merge 会在两边都有 brand 列时产生 _x/_y 后缀，
    # 反而把口径搞乱。parse_brand(title, shop) 与主链路逐字一致。
    _parsed = [analyze.parse_brand(t, s)
               for t, s in zip(sk["title"], sk["shop"])]
    _brand = [p[0] for p in _parsed]
    _shop_brand = [p[2] if p[2] else "" for p in _parsed]
    sk["brand"] = _brand
    sk["shop_brand"] = _shop_brand
    sk["brand_tier"] = ["品牌" if b != "未识别" else ("长尾店铺" if sb else "未识别")
                        for b, sb in zip(_brand, _shop_brand)]
    sk["brand_tier"] = sk["brand_tier"].fillna("未识别")
    sk["stratum"] = sk["brand_tier"]
    pool2 = sk[["platform", "item_id", "title", "shop", "brand_tier", "stratum"]].copy()
    got2 = _stratified_take(pool2, N_PER_CLASSIFIER, rng)
    for _, r in got2.iterrows():
        rows.append({
            "sample_key": make_key("shop", r["platform"], r["item_id"]),
            "classifier": "店铺类型", "platform": r["platform"],
            "item_id": _norm_item_id(r["item_id"]),
            "title": r["title"], "shop": r["shop"],
            "classifier_output": r["brand_tier"],
            "true_label": "", "annotator_a": "", "annotator_b": "",
            "annotator_a_note": "", "annotator_b_note": "",
        })

    out = pd.DataFrame(rows)
    if len(out):
        out = out.drop_duplicates(subset=["sample_key"]).reset_index(drop=True)
    return out


def load_boundary_labels():
    """品类边界：复用已有的 94 条人工标注。"""
    p = os.path.join(MANUAL, "scope_boundary_sample.csv")
    if not os.path.exists(p):
        return None
    d = pd.read_csv(p, encoding="utf-8-sig", dtype=str).fillna("")
    # 两个抽样框合并仅作诊断，不外推总体准确率。
    keep = d[d["kind"].isin(["漏检候选", "品类内随机抽样"])]
    rows = []
    for _, r in keep.iterrows():
        gt = r.get("gt_in_scope", "").strip()
        if gt == "1":
            label = "属品类"
        elif gt == "0":
            label = "非品类"
        elif gt == "-1":
            label = "边界模糊"
        else:
            continue
        # 分类器输出 = 「标题含咖啡液」这条子串规则的实际判定：
        # 漏检候选是标题不含「咖啡液」的（所以判为非品类），
        # 品类内随机抽样的标题含「咖啡液」（所以判为属品类）。
        # 这不是「把已知答案写进答案栏」——它是规则在这批样本上的机械输出。
        in_scope = "咖啡液" in str(r["title"])
        rows.append({
            "sample_key": r["sample_key"], "classifier": "品类边界",
            "platform": r["platform"], "item_id": _norm_item_id(r["item_id"]),
            "title": r["title"], "shop": r["shop"],
            "classifier_output": "属品类" if in_scope else "非品类",
            "true_label": label, "annotator_a": "", "annotator_b": "",
            "annotator_a_note": "", "annotator_b_note": "",
        })
    return pd.DataFrame(rows) if rows else None


def confusion_block(classifier, df, classes):
    """混淆矩阵 + 逐类精确率/召回率/F1。"""
    d = df[df["classifier"] == classifier].copy()
    d = d[d["true_label"].astype(str).str.strip() != ""]
    n = len(d)
    if not n:
        return [], []
    mat_rows = []
    for c in classes:
        for p in classes:
            cnt = int(((d["true_label"] == c) & (d["classifier_output"] == p)).sum())
            mat_rows.append({"分类器": classifier, "真实类别": c,
                             "分类器判为": p, "条数": cnt})
    tp = int((d["true_label"] == d["classifier_output"]).sum())
    per_class = []
    for c in classes:
        n_true = int((d["true_label"] == c).sum())
        n_pred = int((d["classifier_output"] == c).sum())
        tp_c = int(((d["true_label"] == c) & (d["classifier_output"] == c)).sum())
        prec = tp_c / n_pred if n_pred else None
        rec = tp_c / n_true if n_true else None
        f1 = 2 * tp_c / (n_true + n_pred) if n_true + n_pred else None
        per_class.append({
            "分类器": classifier, "类别": c, "样本数": n_true,
            "正确数": tp_c,
            "精确率": None if prec is None else round(prec, 4),
            "召回率": None if rec is None else round(rec, 4),
            "F1": None if f1 is None else round(f1, 4),
        })
    overall = [{
        "分类器": classifier, "类别": "【合计】", "样本数": n, "正确数": tp,
        "精确率": round(tp / n, 4), "召回率": round(tp / n, 4), "F1": round(tp / n, 4),
    }]
    return mat_rows, per_class + overall


def cohens_kappa(a, b, classes):
    """两个标注列之间的 Cohen's kappa。"""
    n = len(a)
    if n == 0:
        return None, None, 0
    agree = sum(1 for x, y in zip(a, b) if x == y)
    po = agree / n
    pe = 0.0
    for c in classes:
        pa = sum(1 for x in a if x == c) / n
        pb = sum(1 for y in b if y == c) / n
        pe += pa * pb
    if abs(1 - pe) < 1e-12:
        kappa = None
    else:
        kappa = (po - pe) / (1 - pe)
    return po, kappa, agree


def refresh_predictions(labels, scope):
    """使用冻结样本的键和人工标签。classifier_output 只是当时的快照。"""
    joined = align(labels, scope)
    specs = {"商品形态": ("form", "form", FORM_CLASSES),
             "店铺类型": ("shop", "brand_tier", SHOP_CLASSES)}
    if not joined.classifier.isin(specs.keys()).all():
        raise ValueError("未知分类器")
    for classifier, (prefix, col, allowed) in specs.items():
        mask = joined.classifier.eq(classifier)
        subset = joined.loc[mask]
        expected = [make_key(prefix, p, i) for p, i in zip(subset.platform, subset.item_id)]
        if expected != subset.sample_key.tolist():
            raise ValueError("分类器标注键错位")
        for field in ["true_label", "annotator_a", "annotator_b", col]:
            if not subset[field].isin(allowed).all():
                raise ValueError(f"{classifier} 的 {field} 含未知类别或空白")
        joined.loc[mask, "classifier_output"] = subset[col]
    return joined[labels.columns]


def main():
    os.makedirs(TAB, exist_ok=True)
    score = "--score" in sys.argv

    if not score and "--refresh-sample" not in sys.argv:
        raise SystemExit("请指定 --score。仅在重新抽样时使用 --refresh-sample")
    if not score:
        out = build_sample()
        if not len(out):
            print("没有可抽样的数据，请先运行 build_multichannel.py")
            return 1
        path = os.path.join(MANUAL, "classifier_audit_sample.csv")
        if os.path.exists(path):
            old = pd.read_csv(path, encoding="utf-8-sig", dtype=str).fillna("")
            keep_keys = set(old["sample_key"]) if "sample_key" in old.columns else set()
            new_keys = set(out["sample_key"])
            missing = keep_keys - new_keys
            if missing:
                print("[保留] 旧清单中 %d 个样本已不在池子里，不计入本次审计" % len(missing))
                raise ValueError("新抽样会移除既有标注，请先在独立副本中核对")
            merged = pd.concat([old, out[~out["sample_key"].isin(keep_keys)]],
                                ignore_index=True)
            out = merged.drop_duplicates(subset=["sample_key"]).reset_index(drop=True)
        out.to_csv(path, index=False, encoding="utf-8-sig", lineterminator="\n")
        print("抽样清单: %s" % path)
        print("总条数 %d" % len(out))
        for c, g in out.groupby("classifier"):
            print("  %s: %d 条" % (c, len(g)))
        print()
        print("请在 annotator_a / annotator_b 两列填入人工判读结果"
              "（请记录两列标注的实际来源），再跑 --score。")
        return 0

    # ---------------- 打分 ----------------
    p = os.path.join(MANUAL, "classifier_audit_sample.csv")
    if not os.path.exists(p):
        print("找不到抽样清单 %s，请先不带 --score 跑一次" % p)
        return 1
    df = pd.read_csv(p, encoding="utf-8-sig", dtype=str).fillna("")
    scope, _ = classifier_frame()
    df = refresh_predictions(df, scope)
    boundary = load_boundary_labels()
    if boundary is not None:
        df = pd.concat([df[~df["sample_key"].isin(boundary["sample_key"])], boundary],
                        ignore_index=True)

    mat_rows, metric_rows = [], []
    class_map = {"商品形态": FORM_CLASSES, "店铺类型": SHOP_CLASSES,
                 "品类边界": SCOPE_CLASSES}
    agree_rows = []
    for classifier, classes in class_map.items():
        m, per = confusion_block(classifier, df, classes)
        mat_rows += m
        metric_rows += per
        d = df[(df["classifier"] == classifier) & (df["annotator_a"].str.strip() != "")]
        if len(d) and d["annotator_b"].str.strip().ne("").all():
            po, kappa, agree = cohens_kappa(d["annotator_a"].tolist(),
                                            d["annotator_b"].tolist(), classes)
            agree_rows.append({
                "分类器": classifier, "参与条数": len(d),
                "两列一致条数": agree, "一致率": round(po, 4),
                "Cohen_kappa": None if kappa is None else round(kappa, 4),
                "说明": "两个标注列是同一位标注者的两个读数，"
                        "**不构成人际标注一致性证据**（也非 test-retest：样本未重新抽样重标）",
            })

    mat = pd.DataFrame(mat_rows)
    metrics = pd.DataFrame(metric_rows)
    agree = pd.DataFrame(agree_rows)
    mat.to_csv(os.path.join(TAB, "classifier_audit_confusion.csv"), index=False,
               encoding="utf-8-sig", lineterminator="\n")
    metrics.to_csv(os.path.join(TAB, "classifier_audit_metrics.csv"), index=False,
                   encoding="utf-8-sig", lineterminator="\n")
    agree.to_csv(os.path.join(TAB, "classifier_audit_agreement.csv"), index=False,
                 encoding="utf-8-sig", lineterminator="\n")

    print("== 分类器审计 · 逐类指标 ==")
    if len(metrics):
        print(metrics.to_string(index=False))
    print()
    print("== 标注者一致性（两个标注列之间）==")
    print(agree.to_string(index=False) if len(agree) else "尚无已标注样本")
    print()
    print("注意：两个标注列是同一位标注者的两个读数，不是两个人各标一遍。"
          "kappa 只度量本项目内部两个读数的接近程度，不构成人际一致性证据。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
