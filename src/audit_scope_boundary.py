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
2) 抽样（固定面板）
   漏检侧从漏检候选里抽 N1 条；多算侧从品类内商品里**随机**抽 N2 条
   —— 随机抽样才能估计多算率，关键词命中的那批只作定向线索，不混进比率。
   抽样是**固定面板**：已抽中且仍在池中的样本一律保留，只补抽差额。
   池子一变（新增批次、商品上下架、口径调整）不会换样本。
3) 人工标注
   写人工标注文件 data/manual/scope_boundary_sample.csv 的 gt_in_scope 列：
     1  = 是咖啡液品类的商品（售卖主体是咖啡浓缩液/咖啡液本身）
     0  = 不是（容器、器具、其他品类浓缩液等）
    -1  = 边界模糊（例如烘焙用咖啡香精类，标题确实写"咖啡液"）
4) 统计
   多算率与漏检率都给出区间：宽松（只算明确判 0）与严格（把 -1 也算作误差）两种口径。

样本键为什么必须由商品决定（评审揪出的真实缺陷）
------------------------------------------------
最早的写法用 "missed_%d" / "in_%d" / "flag_%d"，下标是**池内下标**。
池子一变（新增采集批次、品类口径调整、商品上下架），同一个下标就指向了另一个商品
—— 实测 56 个同名键里 56 个对应的商品都变了。
而人工标注是按 sample_key 关联的，键错位 = 标注被贴到错的商品上，
比率估计直接失真，而且不会报错，只会安静地给出错误的数字。

现在键 = 方向前缀 + 平台 + 商品ID（如 missed_taobao_1069430154437）：
商品不变则键不变，池子怎么变都不会错位。

输出：
  data/manual/scope_boundary_sample.csv   待标注 / 已标注的抽样清单
  output/tables/scope_boundary_audit.csv   漏检率、多算率与区间
  output/tables/scope_boundary_candidates.csv 漏检候选清单（供扩展口径敏感性用）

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

# 抽样方向 -> 键前缀
PREFIX_OF = {"漏检候选": "missed", "品类内随机抽样": "in", "多算候选(定向)": "flag"}


def norm_item_id(v):
    """商品ID 归一化成字符串。

    mc_sku.csv 的 item_id 会被 pandas 读成 float（列里混了空值），
    于是同一个商品的 ID 在不同地方可能是 "123" 也可能是 "123.0"。
    键一旦带上 ".0" 就对不上，标注会静默丢失。
    """
    s = str(v).strip()
    if s.endswith(".0"):
        s = s[:-2]
    return s


def make_key(kind_prefix, platform, item_id):
    """样本键 = 方向前缀 + 平台 + 商品ID。商品不变则键不变。"""
    return "%s_%s_%s" % (kind_prefix, platform, norm_item_id(item_id))


# 形态词：出现这些词说明商品是"液体形态的咖啡"，但未必含"咖啡液"子串
FORM_WORDS = ["浓缩液", "原液", "提取液", "咖啡精", "咖啡浓缩", "冷萃液",
              "浓缩咖啡", "咖啡原液", "咖啡浓缩液"]
# 非商品语境词：标题命中这些词时，"咖啡液"可能指配件、器具或别的品类
NON_PRODUCT_WORDS = ["分装瓶", "密封罐", "接液杯", "分装杯", "器具", "设备",
                     "机器", "分装袋", "空瓶", "瓶身", "样品瓶", "咖啡粉",
                     "液体香精", "咖啡精", "勺", "滤杯", "压粉器"]


def load():
    sku = pd.read_csv(os.path.join(PROC, "mc_sku.csv"), encoding="utf-8-sig")
    sku["item_id"] = sku["item_id"].map(norm_item_id)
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


def read_manual(path):
    """读已有人工标注，并按新键规则重算键。

    重算是必须的：早期版本用的是池内下标形式的键，
    不重算就与新抽样对不上，标注会被当成"新样本"而丢弃。
    """
    if not os.path.exists(path):
        return None
    old = pd.read_csv(path, encoding="utf-8-sig", dtype=str).fillna("")
    if "kind" not in old.columns or "item_id" not in old.columns:
        return None
    old["item_id"] = old["item_id"].map(norm_item_id)
    old["sample_key"] = [
        make_key(PREFIX_OF.get(k, "x"), p, i)
        for k, p, i in zip(old["kind"], old["platform"], old["item_id"])
    ]
    return old


def sample(missed, flagged, ins, prev=None):
    """抽样（固定面板）：已抽中且仍在池中的样本保留，只补抽差额。"""
    rng = random.Random(SEED)
    rows = []
    kept_total = 0

    prev_keys = set()
    if prev is not None:
        prev_keys = set(prev["sample_key"])

    def block(pool, prefix, kind, quota):
        """从 pool 里抽 quota 条：先留已抽中的，再补差额。"""
        nonlocal kept_total
        out = []
        for _, r in pool.iterrows():
            key = make_key(prefix, r["platform"], r["item_id"])
            if key in prev_keys:
                out.append((key, r))
        kept = len(out)
        kept_total += kept
        rest = [(make_key(prefix, r["platform"], r["item_id"]), r)
                for _, r in pool.iterrows()
                if make_key(prefix, r["platform"], r["item_id"]) not in prev_keys]
        rng.shuffle(rest)
        out.extend(rest[:max(0, quota - kept)])
        for key, r in out:
            rows.append({"sample_key": key, "kind": kind,
                         "platform": r["platform"], "item_id": norm_item_id(r["item_id"]),
                         "keyword": r["keyword"], "title": r["title"], "shop": r["shop"],
                         "gt_in_scope": ""})
        return kept

    # 漏检侧：随机抽 N_MISSED 条
    block(missed, "missed", "漏检候选", N_MISSED)
    # 多算侧：从品类内商品里**随机**抽 N_FALSE 条（定向候选不混进比率）
    block(ins, "in", "品类内随机抽样", N_FALSE)
    # 定向线索：全部列出（不参与比率估计）
    for _, r in flagged.iterrows():
        rows.append({"sample_key": make_key("flag", r["platform"], r["item_id"]),
                     "kind": "多算候选(定向)",
                     "platform": r["platform"], "item_id": norm_item_id(r["item_id"]),
                     "keyword": r["keyword"], "title": r["title"], "shop": r["shop"],
                     "gt_in_scope": ""})

    print("面板保持：原样本仍在池中的条数 = %d / %d" % (kept_total, len(prev_keys)))
    return pd.DataFrame(rows)


def score():
    path = os.path.join(MANUAL, "scope_boundary_sample.csv")
    if not os.path.exists(path):
        print("缺少人工标注文件 data/manual/scope_boundary_sample.csv")
        return 1
    s = pd.read_csv(path, encoding="utf-8-sig", dtype=str).fillna("")
    s["item_id"] = s["item_id"].map(norm_item_id)
    # 键与商品必须一致，否则标注关联已经错位，必须报错而不是给出一个错的比率
    expect = [make_key(PREFIX_OF.get(k, "x"), p, i)
              for k, p, i in zip(s["kind"], s["platform"], s["item_id"])]
    bad = int(sum(1 for a, b in zip(expect, s["sample_key"]) if a != b))
    if bad:
        print("[错误] %d 行的 sample_key 与商品不一致：标注关联已错位，拒绝出比率" % bad)
        return 1
    if (s["gt_in_scope"] == "").any():
        print("还有 %d 条未标注" % int((s["gt_in_scope"] == "").sum()))
        return 1
    if s.sample_key.duplicated().any() or not s.gt_in_scope.isin(["1", "0", "-1"]).all():
        raise ValueError("重复键或非法标注")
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
                "样本内明确错分%": round(x_loose / n * 100, 1) if n else None,
                "样本内含模糊错分%": round(x_strict / n * 100, 1) if n else None,
                "明确错分Wilson95下": round(lo1 * 100, 1) if n else None,
                "明确错分Wilson95上": round(hi1 * 100, 1) if n else None,
                "含模糊Wilson95下": round(lo2 * 100, 1) if n else None,
                "含模糊Wilson95上": round(hi2 * 100, 1) if n else None}

    fn = s[s["kind"] == "漏检候选"]
    fp = s[s["kind"] == "品类内随机抽样"]
    dg = s[s["kind"] == "多算候选(定向)"]

    b1 = block(fn, "漏检")
    b2 = block(fp, "多算")
    b3 = block(dg, "多算")

    rows = [
        dict({"方向": "漏检", "口径": "漏检候选抽样",
              "说明": "定向候选中人工判属品类的比例，分母仅为候选抽样量"}, **b1),
        dict({"方向": "多算", "口径": "品类内随机抽样",
              "说明": "标题命中链接随机样本中，人工判非品类的比例"}, **b2),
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
    sku = load()
    missed, flagged, ins = build_candidates(sku)
    missed.to_csv(os.path.join(TAB, "scope_boundary_candidates.csv"), index=False,
                   encoding="utf-8-sig", lineterminator="\n")
    if "--score" in sys.argv:
        return score()
    if "--refresh-sample" not in sys.argv:
        raise SystemExit("刷新标注样本需要显式指定 --refresh-sample，常规打分请用 --score")
    os.makedirs(MANUAL, exist_ok=True)
    path = os.path.join(MANUAL, "scope_boundary_sample.csv")
    prev = read_manual(path)
    s = sample(missed, flagged, ins, prev)
    # 把旧标注按新键贴回新样本；已离池的旧样本保留在文件里（标注是人工投入，不能丢）
    if prev is not None and len(prev):
        ann = prev[["sample_key", "gt_in_scope", "gt_note"]].copy()
        ann = ann[ann["gt_in_scope"] != ""].drop_duplicates(subset=["sample_key"])
        ann = ann.rename(columns={"gt_in_scope": "_gt", "gt_note": "_note"})
        s = s.merge(ann, on="sample_key", how="outer")
        s["gt_in_scope"] = s["_gt"].fillna("")
        s["gt_note"] = s["_note"].fillna("")
        s = s.drop(columns=["_gt", "_note"])
        s = s.sort_values(["kind", "sample_key"]).reset_index(drop=True)
    cols = ["sample_key", "kind", "platform", "item_id", "keyword", "title", "shop",
            "gt_in_scope", "gt_note"]
    for c in cols:
        if c not in s.columns:
            s[c] = ""
    s = s[cols]
    s.to_csv(path, index=False, encoding="utf-8-sig", lineterminator="\n")
    print("漏检候选 %d 条，多算定向候选 %d 条，品类内 %d 条"
          % (len(missed), len(flagged), len(ins)))
    print("抽样清单 %d 条（已标注 %d 条）-> %s"
          % (len(s), int((s["gt_in_scope"] != "").sum()), path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
