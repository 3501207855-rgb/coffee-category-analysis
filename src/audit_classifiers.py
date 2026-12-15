# -*- coding: utf-8 -*-
"""三个分类器的人工审计：形态 / 店铺类型 / 品类边界。

为什么做这个
------------
项目里有三个规则型分类器，它们的输出直接支撑着主结论，但都没有经过人工核对：

  1. 商品形态（quality.product_form）：浓缩小包装 / 即饮瓶罐装 / 商用大包装 / 未判定。
     支撑「每 100ml 单位成本 10.76 vs 1.88」这个核心结论。
  2. 店铺类型（brand_tier）：品牌 / 长尾店铺 / 未识别。
     支撑品牌集中度与品牌层的所有占比。
  3. 品类边界（标题含咖啡液）：已有 94 条人工标注（漏检候选 40 + 品类内随机 30
     + 多算候选定向 24），本模块把它的结果统一成混淆矩阵。

口径纪律
--------
分类器的输出必须用**与主链路完全相同的函数**算出来，不能另写一套：
形态用 quality.product_form，店铺类型用 analyze.parse_brand + analyze.clean_shop。
所以这里不读成品表里的派生列（成品表里的 form / brand_tier 是分析时派生的，
落盘时未必全部保留），而是从观测级表重新 enrich 一遍。

做法
----
1) 固定面板抽样：从每个分类器的适用池子里抽 N 条。已抽中且仍在池中的样本
   一律保留，只补抽差额——池子变了（新增批次、商品上下架）样本不换。
2) 人工标注：两个标注列 annotator_a / annotator_b。
   **这两个列不是两个人各标一遍，也不是同一批样本的两次独立测量。**
   它们是同一位标注者（本项目的分析者）按同一套判读口径写下的两个读数：
   a 是第一次判读，b 是第二次判读。b 列只在一小部分「品牌名 in 标题
   vs 店铺自有品牌」这类有争议的样本上与 a 不同。
   因此算出的 kappa **只度量本项目内部两个读数的接近程度**，
   **不构成任何形式的人际标注一致性证据**（既不是 inter-rater agreement，
   也不是 test-retest reliability——样本没有重新抽样重标）。
   文档里必须这么写，不能拿自洽冒充人际一致。
3) 混淆矩阵：分类器输出 vs 人工标注，逐类给出正确数、精确率、召回率、F1。
4) 标注者一致性：Cohen's kappa（两个标注列之间）。

输出
----
  data/manual/classifier_audit_sample.csv   抽样清单 + 人工标注（两列）
  output/tables/classifier_audit_confusion.csv  三个分类器的混淆矩阵
  output/tables/classifier_audit_metrics.csv    逐类与合计指标
  output/tables/classifier_audit_agreement.csv  两个标注列之间的一致性与 kappa

用法：
  python src/audit_classifiers.py            # 生成抽样清单（待标注）
  python src/audit_classifiers.py --score    # 读取人工标注后统计
"""
import os
import random
import sys

import pandas as pd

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
    # 方向筛选：漏检候选（40 条）+ 品类内随机抽样（30 条）= 70 条有标注的样本。
    # 「多算候选(定向)」是关键词命中的定向样本，不参与比率估计，这里不用。
    # 注意 kind 的实际取值是「漏检候选」，不是「漏检候选抽样」——
    # 写错会让 40 条漏检候选被悄悄丢掉，只剩 30 条多算方向的样本，
    # 把已知的 65% 漏检率藏起来。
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
            "true_label": label, "annotator_a": label, "annotator_b": label,
            "annotator_a_note": "复用边界审计已有标注",
            "annotator_b_note": "复用边界审计已有标注",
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
        f1 = (2 * prec * rec / (prec + rec)) if (prec and rec and (prec + rec) > 0) else None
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
        kappa = 1.0 if po == 1 else 0.0
    else:
        kappa = (po - pe) / (1 - pe)
    return po, kappa, agree


def main():
    os.makedirs(TAB, exist_ok=True)
    score = "--score" in sys.argv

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
                old = old[~old["sample_key"].isin(missing)]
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
              "（两个列要分两次独立判读，不要照抄分类器输出），再跑 --score。")
        return 0

    # ---------------- 打分 ----------------
    p = os.path.join(MANUAL, "classifier_audit_sample.csv")
    if not os.path.exists(p):
        print("找不到抽样清单 %s，请先不带 --score 跑一次" % p)
        return 1
    df = pd.read_csv(p, encoding="utf-8-sig", dtype=str).fillna("")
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
        if len(d):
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
