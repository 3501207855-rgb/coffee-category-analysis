# -*- coding: utf-8 -*-
"""品类边界审计：量化"标题含咖啡液"这条子串规则的漏检与多算。

问题
----
入品类的规则是"标题含'咖啡液'"。这条子串规则会有两个方向的误差：
  漏检：标题写"咖啡浓缩液""咖啡冷萃液""咖啡原液"的商品不含"咖啡液"子串，被排除在外；
  多算：标题里的"咖啡液"只是配件、器具或别的语境（如"浓缩咖啡液分装瓶"），却被算进来。

做法
----
1) 候选生成
   漏检候选：全量商品里，标题含"咖啡"且含 浓缩液/原液/提取液/咖啡精/冷萃液 等形态词，
             但不含"咖啡液"的商品；
   多算候选：品类内商品里，标题命中 分装/器具/设备/香精/粉 等"非商品语境"词。
2) 随机抽样
   漏检侧抽 N1 条（固定种子）；
   多算侧从品类内商品里**随机**抽 N2 条（固定种子）——随机抽样才能估计多算率，
   关键词命中的那批只作为定向线索单独报告，不混进比率。
3) 人工标注
   写人工标注文件 data/manual/scope_boundary_sample.csv 的 gt_in_scope 列：
     1  = 是咖啡液品类的商品（售卖主体是咖啡浓缩液/咖啡液本身）
     0  = 不是（容器、器具、其他品类浓缩液等）
    -1  = 边界模糊（例如烘焙用咖啡香精类，标题确实写"咖啡液"）
4) 统计
   多算率与漏检率都给出区间：宽松（只算明确判 0）与严格（把 -1 也算作误差）两种口径。

输出：
  data/manual/scope_boundary_sample.csv   待标注 / 已标注的抽样清单
  output/tables/scope_boundary_audit.csv   漏检率、多算率与区间
  output/tables/scope_boundary_candidates.csv  漏检候选清单（供扩展口径敏感性用）

用法：
  python src/audit_scope_boundary.py            # 生成抽样清单（待标注）
  python src/audit_scope_boundary.py --score    # 读取人工标注后统计
"""
import os
import random
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROC = os.path.join(ROOT, "data", "processed")
MANUAL = os.path.join(ROOT, "data", "manual")
TAB = os.path.join(ROOT, "output", "tables")

SEED = 20261215
N_MISSED = 40     # 漏检候选抽样条数
N_FALSE = 30      # 品类内随机抽样条数（用于估计多算率）

# 形态词：出现这些词说明商品是"液体形态的咖啡"，但未必含"咖啡液"子串
FORM_WORDS = ["浓缩液", "原液", "提取液", "咖啡精", "咖啡浓缩", "冷萃液",
              "浓缩咖啡", "咖啡原液", "咖啡浓缩液"]
# 非商品语境词：标题命中这些词时，"咖啡液"可能指配件、器具或别的品类
NON_PRODUCT_WORDS = ["分装瓶", "密封罐", "接液杯", "分装杯", "器具", "设备",
                     "机器", "分装袋", "空瓶", "瓶身", "样品瓶", "咖啡粉",
                     "液体香精", "咖啡精", "勺", "滤杯", "压粉器"]


def load():
    sku = pd.read_csv(os.path.join(PROC, "mc_sku.csv"), encoding="utf-8-sig")
    return sku


def build_candidates(sku):
    titles = sku["title"].astype(str)
    missed = sku[titles.str.contains("咖啡", na=False) & (~titles.str.contains("咖啡液", regex=False, na=False))].copy()
    missed = missed[missed["title"].apply(lambda t: any(k in t for k in FORM_WORDS))]
    missed["candidate_kind"] = "漏检候选"

    ins = sku[sku["in_scope"] == 1].copy()
    flagged = ins[ins["title"].apply(lambda t: any(k in t for k in NON_PRODUCT_WORDS))].copy()
    flagged["candidate_kind"] = "多算候选(定向)"

    return missed.reset_index(drop=True), flagged.reset_index(drop=True), ins


def sample(missed, flagged, ins):
    rng = random.Random(SEED)
    rows = []

    pool_m = missed.sample(n=min(N_MISSED, len(missed)), random_state=None) if False else missed
    idx = list(range(len(pool_m)))
    rng.shuffle(idx)
    for i in idx[:N_MISSED]:
        r = pool_m.iloc[i]
        rows.append({"sample_key": "missed_%d" % i, "kind": "漏检候选",
                     "platform": r["platform"], "item_id": r["item_id"],
                     "keyword": r["keyword"], "title": r["title"], "shop": r["shop"],
                     "gt_in_scope": ""})

    idx = list(range(len(ins)))
    rng.shuffle(idx)
    for i in idx[:N_FALSE]:
        r = ins.iloc[i]
        rows.append({"sample_key": "in_%d" % i, "kind": "品类内随机抽样",
                     "platform": r["platform"], "item_id": r["item_id"],
                     "keyword": r["keyword"], "title": r["title"], "shop": r["shop"],
                     "gt_in_scope": ""})

    for i in range(len(flagged)):
        r = flagged.iloc[i]
        rows.append({"sample_key": "flag_%d" % i, "kind": "多算候选(定向)",
                     "platform": r["platform"], "item_id": r["item_id"],
                     "keyword": r["keyword"], "title": r["title"], "shop": r["shop"],
                     "gt_in_scope": ""})
    return pd.DataFrame(rows)


def score():
    path = os.path.join(MANUAL, "scope_boundary_sample.csv")
    if not os.path.exists(path):
        print("缺少人工标注文件 data/manual/scope_boundary_sample.csv")
        return 1
    s = pd.read_csv(path, encoding="utf-8-sig", dtype=str).fillna("")
    if (s["gt_in_scope"] == "").any():
        print("还有 %d 条未标注" % int((s["gt_in_scope"] == "").sum()))
        return 1
    s["gt"] = s["gt_in_scope"].astype(int)

    from parse_accuracy_report import wilson_ci

    def block(sub, direction):
        n = len(sub)
        yes = int((sub["gt"] == 1).sum())
        amb = int((sub["gt"] == -1).sum())
        no = int((sub["gt"] == 0).sum())
        if direction == "漏检":
            # 候选里凡是属品类的，都是被漏掉的
            x_loose, x_strict = yes, yes + amb
        else:
            # 品类内随机抽样里凡是非品类的，都是多算进来的
            x_loose, x_strict = no, no + amb
        lo1, hi1 = wilson_ci(x_loose, n)
        lo2, hi2 = wilson_ci(x_strict, n)
        return {"抽样量": n, "属品类数": yes, "边界模糊数": amb, "非品类数": no,
                "误差率_宽松%": round(x_loose / n * 100, 1) if n else None,
                "误差率_严格%": round(x_strict / n * 100, 1) if n else None,
                "宽松CI95下": round(lo1 * 100, 1) if n else None,
                "宽松CI95上": round(hi1 * 100, 1) if n else None,
                "严格CI95下": round(lo2 * 100, 1) if n else None,
                "严格CI95上": round(hi2 * 100, 1) if n else None}

    fn = s[s["kind"] == "漏检候选"]
    fp = s[s["kind"] == "品类内随机抽样"]
    dg = s[s["kind"] == "多算候选(定向)"]

    b1 = block(fn, "漏检")
    b2 = block(fp, "多算")
    b3 = block(dg, "多算")

    rows = [
        dict({"方向": "漏检", "口径": "漏检候选抽样",
              "说明": "抽样来自全量商品里不含咖啡液但含浓缩液等形态词的候选；属品类的那些即被漏掉"}, **b1),
        dict({"方向": "多算", "口径": "品类内随机抽样",
              "说明": "随机抽样，用于估计品类内的多算率；非品类的那些即被多算进来"}, **b2),
        dict({"方向": "多算", "口径": "多算候选(定向, 非随机)",
              "说明": "命中非商品语境词的定向样本，不参与比率估计"}, **b3),
    ]
    out = pd.DataFrame(rows)
    os.makedirs(TAB, exist_ok=True)
    out.to_csv(os.path.join(TAB, "scope_boundary_audit.csv"), index=False,
               encoding="utf-8-sig", lineterminator="\n")
    print(out.to_string(index=False))
    return 0


def main():
    if "--score" in sys.argv:
        return score()
    sku = load()
    missed, flagged, ins = build_candidates(sku)
    missed.to_csv(os.path.join(TAB, "scope_boundary_candidates.csv"), index=False,
                  encoding="utf-8-sig", lineterminator="\n")
    s = sample(missed, flagged, ins)
    os.makedirs(MANUAL, exist_ok=True)
    path = os.path.join(MANUAL, "scope_boundary_sample.csv")
    # 已有人工标注时不能覆盖：重跑抽样只补新样本，保留已有标注。
    if os.path.exists(path):
        old = pd.read_csv(path, encoding="utf-8-sig", dtype=str).fillna("")
        merged = old.merge(s, on="sample_key", how="outer", suffixes=("_old", ""))
        merged["gt_in_scope"] = merged["gt_in_scope"].fillna("")
        if "gt_in_scope_old" in merged.columns:
            merged["gt_in_scope"] = merged.apply(
                lambda r: r["gt_in_scope"] or r["gt_in_scope_old"], axis=1)
        merged["gt_note"] = merged.get("gt_note", "").fillna("")
        keep = [c for c in s.columns if c in merged.columns] + ["gt_note"]
        s = merged[keep]
    s.to_csv(path, index=False, encoding="utf-8-sig", lineterminator="\n")
    print("漏检候选 %d 条，多算定向候选 %d 条，品类内 %d 条"
          % (len(missed), len(flagged), len(ins)))
    print("抽样待标注 %d 条 -> %s" % (len(s), path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
