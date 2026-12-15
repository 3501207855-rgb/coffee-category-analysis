"""解析准确率抽样的可复现实现。

按标题本身的解析难度分层抽样，固定随机种子。

关键设计：分层只看标题文本，不看解析结果。
  这样词典或正则改动后，抽样集合保持不变，
  前后两次准确率报告可以横向对比（改动前 vs 改动后）。
  如果分层依赖解析结果，改规则就会换样本，准确率的变化就分不清
  是"规则变好了"还是"样本变简单了"。

分层维度（按难度递增）：
  L1_简单        单一规格 + 单一件数
  L2_促销或临期  标题含促销/临期字样
  L3_无品牌线索  标题里找不到品牌线索（可能无品牌，也可能词典缺）
  L4_复杂标题    多规格 / 多件数 / 多个数字

样本文件带 sample_key（平台_商品ID），标注结果按这个键关联，
避免行序变化导致标注错位。
"""
import os
import random
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import pandas as pd  # noqa: E402

SEED = 20261214
OUT_CSV = os.path.join(ROOT, "data", "processed", "parse_accuracy_sample.csv")

# 分层配额。任务书要求人工核对不少于 120 条，因此按各层池子容量把配额提到 128 条。
# 固定种子 + 固定分层顺序 ⇒ 调大配额只会新增样本，已标注样本的集合不变，
# 前后两次准确率可以横向对比。
QUOTA = {
    "L1_简单": 45,
    "L2_促销或临期": 30,
    "L3_无品牌线索": 30,
    "L4_复杂标题": 35,
}

PROMO_WORDS = ["临期", "清仓", "特价", "大促", "促销", "活动", "补贴", "限时", "秒杀", "秒杀价"]
COUNT_UNITS = "颗|条|袋|杯|包|瓶|盒|罐|桶|支|粒"
SPEC_UNITS = "ml|mL|ML|毫升|L|升|g|G|克|kg|KG|千克|斤"

# 品牌线索词表：仅用于判断"标题里有没有品牌线索"，不参与品牌识别。
BRAND_HINT = [
    "瑞幸", "luckin", "隅田川", "AGF", "挪瓦", "NOWWA", "知乎知物", "三顿半", "永璞",
    "seesaw", "库迪", "COTTI", "Manner", "雀巢", "NESCAF", "nescafe", "星巴克", "STARBUCKS",
    "costa", "COSTA", "贝纳颂", "元气森林", "麦斯威尔", "MAXIM", "菲诺", "illy", "辛鹿",
    "摩可纳", "Moccona", "moccona", "chillglass", "Tims", "花田萃", "谷本", "UCC", "悠诗诗",
    "JOYINBAG", "兜饮", "金猫", "盒马", "魔饮", "轻上", "三得利", "blendy", "泰阁", "唯芙卡",
    "SLAB", "闪现", "华桑", "奈娃", "咖蒙", "COMENG", "ARGITAL", "罗迪", "咕咚咚", "植小露",
    "博多家园", "火山冰川", "晶花", "秋珀", "锐康", "coffeenergy", "连咖啡", "Mr.VASA",
    "半觅", "泓菩", "后谷", "观树", "伊藤园", "tullys", "明谦", "高领域", "京东京造",
    "沃集鲜", "Peets", "皮爷", "VI咖啡", "炭仌", "慕赏", "拉瓦萨", "畔达", "奥乐齐",
    "胖东来", "上岛", "小象", "Nescafe",
]


def assign_layer(title):
    """按标题文本判定解析难度。只看文本，不看解析结果。"""
    t = str(title)
    low = t.lower()
    n_num = len(re.findall(r"[0-9]+", t))
    n_spec = len(re.findall(r"[0-9]+\s*(?:" + SPEC_UNITS + r")", t))
    n_count = len(re.findall(r"[0-9]+\s*(?:" + COUNT_UNITS + r")", t))
    has_promo = any(k in t for k in PROMO_WORDS)
    has_brand = any(b.lower() in low for b in BRAND_HINT)
    if n_spec >= 2 or n_count >= 2 or n_num >= 4:
        return "L4_复杂标题"
    if has_promo:
        return "L2_促销或临期"
    if not has_brand:
        return "L3_无品牌线索"
    return "L1_简单"


def main():
    sku = pd.read_csv(os.path.join(ROOT, "data", "processed", "mc_sku.csv"),
                      encoding="utf-8-sig")
    ins = sku[sku["in_scope"] == 1].copy()
    ins["_layer"] = ins["title"].map(assign_layer)
    # 面板保持：已抽中的样本只要还在池里就保留，只补抽差额。
    # 为什么必须这样做：固定种子只能保证「池子不变时」样本不变；
    # 池子一变（新增批次、品类口径调整、商品上下架）整批就会换样本，
    # 而人工真值是按 sample_key 关联的 —— 换样本会让准确率假性崩掉，
    # 也让「同一批真值上比较新旧规则」这件事失效。
    prev_keys = set()
    if os.path.exists(OUT_CSV):
        prev = pd.read_csv(OUT_CSV, encoding="utf-8-sig")
        if "sample_key" in prev.columns:
            prev_keys = set(prev["sample_key"].astype(str))
    ins["_sample_key"] = ins["platform"].astype(str) + "_" + ins["item_id"].astype(str)
    rng = random.Random(SEED)
    picked = []
    kept_total = 0
    for layer in sorted(QUOTA):
        quota = QUOTA[layer]
        pool = ins[ins["_layer"] == layer]
        if len(pool) == 0:
            continue
        idx = sorted(pool.index)
        rng.shuffle(idx)
        keep = [i for i in idx if pool.loc[i, "_sample_key"] in prev_keys]
        fill = [i for i in idx if pool.loc[i, "_sample_key"] not in prev_keys]
        take = keep + fill[:max(0, quota - len(keep))]
        kept_total += len(keep)
        picked.extend(take)
    print("面板保持：原样本仍在池中的条数 =", kept_total, "/", len(prev_keys))
    out = ins.loc[picked].copy().reset_index(drop=True)
    out["sample_key"] = out["platform"].astype(str) + "_" + out["item_id"].astype(str)
    out.to_csv(OUT_CSV, index=False, encoding="utf-8-sig", lineterminator="\n")
    print("品类内商品:", len(ins))
    print("抽样条数:", len(out))
    print(out["_layer"].value_counts().to_string())


if __name__ == "__main__":
    main()
