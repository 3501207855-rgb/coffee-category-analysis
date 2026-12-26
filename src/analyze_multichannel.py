# -*- coding: utf-8 -*-
"""阶段二分析：跨平台对比 + 多时段稳定性 + 单位成本加厚。

输入：data/processed/mc_inscope.csv（商品级，品类内）
      data/processed/mc_obs.csv（观测级，含采样批次 wave 与时段 slot_id）
输出：output/tables/mc_*.csv
      output/figures/05_platform_price_compare.png
      output/figures/06_slot_stability.png
      output/figures/07_platform_brand_spec.png

方法要点
- 跨平台比较一律用"同关键词"配对（matched keyword）：
  先算每个 (平台, 关键词) 的价格中位数，再取两平台同一关键词的中位数之比，
  最后对两平台都有的关键词取中位数。这样比较的是同一条搜索词下的供给，
  避免两平台关键词结构不同造成的伪差异。
- 时段稳定性用"同一关键词在不同采样批次的重复观测"：
  比较该关键词在各批次的价格中位数漂移；跨批次比较一律限定在同一平台内。
  漂移必须在批次粒度上算：若先把多个批次聚成一个时段再比中位数，
  一高一低会互相抵消，把真实波动抹平（实测同一关键词 13 分钟内中位数差 23%，
  聚成时段后差 0%）。
- 另外量化"关键词选择效应"与"采样时间效应"的量级对比：
  前者是同一批次内不同搜索词之间的价格离散度，后者是同一搜索词跨批次的价格漂移。
  这决定了做品类分析时哪个选择更影响结论。
- 所有比例型结论都标注为"该关键词下的供给结构"，不是市场份额。

本模块的计算函数同时被 src/verify_readme.py 复用：
README 里写的每个第二阶段数字，都用同一份代码重算，避免"文档与代码两套口径"。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import analyze  # noqa: E402  复用阶段一解析口径与字体回退
import pandas as pd
import build_multichannel as bm
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

analyze.setup_font()

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKU_CSV = os.path.join(ROOT, "data", "processed", "mc_inscope.csv")
OBS_CSV = os.path.join(ROOT, "data", "processed", "mc_obs.csv")
TAB_DIR = os.path.join(ROOT, "output", "tables")
FIG_DIR = os.path.join(ROOT, "output", "figures")

PRICE_BANDS = ["0-10元", "10-20元", "20-30元", "30-50元", "50-100元", "100元以上"]
PLAT_LABEL = {"taobao": "淘宝", "jd": "京东"}
MIN_N = 5
MIN_N_PREMIUM = 8

CLAIMS = {
    "健康属性": ["0糖0脂", "0蔗糖", "无糖", "零糖", "低糖", "低脂", "0脂", "0卡", "无添加",
                "低乳糖", "乳糖不耐受", "高蛋白", "无咖啡因"],
    "风味工艺": ["鲜萃", "冷萃", "冰滴", "日晒", "水洗", "深烘", "浅烘", "拼配", "单一产地",
                "精品", "锁鲜", "阿拉比卡", "进口", "高倍浓缩", "20倍", "浓缩工艺"],
    "使用场景": ["便携", "随身", "商用", "奶茶店", "咖啡店", "办公", "学生", "健身",
                "旅行", "户外", "提神", "独立包装", "家庭装", "礼盒"],
    "口味偏好": ["生椰", "摩卡", "榛果", "巧克力", "焦糖", "香草", "柑橘", "蓝莓", "玫瑰",
                "柠檬", "红糖", "太妃", "椰乳", "厚乳"],
}


def label(p):
    return PLAT_LABEL.get(p, p)


def save_csv(df, name):
    df.to_csv(os.path.join(TAB_DIR, name), index=False, encoding="utf-8-sig", lineterminator="\n")


def rel_disp(series):
    """相对离散度：(max-min)/median"""
    v = pd.to_numeric(series, errors="coerce").dropna()
    if len(v) == 0 or v.median() == 0:
        return None
    return round((v.max() - v.min()) / v.median(), 4)


def load_processed():
    sku = pd.read_csv(SKU_CSV, dtype=str, encoding="utf-8-sig")
    obs = pd.read_csv(OBS_CSV, dtype=str, encoding="utf-8-sig")
    for d in (sku, obs):
        for c in ["price", "sales_min", "price_per_100ml", "price_per_100g",
                  "price_per_kg", "unit_ml", "unit_count", "unit_g", "total_ml", "total_g", "is_promo", "is_ad",
                  "is_b2b", "in_scope", "keyword_hits", "slot_id", "hour"]:
            if c in d.columns:
                d[c] = pd.to_numeric(d[c], errors="coerce")
        d["title"] = d["title"].fillna("")
    obs["ts"] = pd.to_datetime(obs["ts"], errors="coerce")
    return sku, obs


def compute_wave_info(obs):
    """每个采样批次的起止时间与关键词数（一个文件 = 一个采样批次）"""
    w = (obs.groupby("wave")
         .agg(slot_name=("slot_name", "first"), slot_span=("slot_span", "first"),
              platform=("platform", "first"), start=("ts", "min"), end=("ts", "max"),
              obs=("price", "size"), kws=("keyword", "nunique"))
         .reset_index().sort_values("start"))
    w["gap_min"] = (w["start"].diff().dt.total_seconds() / 60).round(1)
    w["in_scope_obs"] = w["wave"].map(
        lambda x: int(((obs["wave"] == x) & (obs["in_scope"] == 1)).sum()))
    return w


def compute_slot_stability(obs):
    """逐平台、逐词合并时段内的展示行。时段极差和单批极差分别发布。"""
    cols = ["平台", "关键词", "时段数", "价格中位最低", "价格中位最高", "相对漂移",
            "各时段中位及展示行数"]
    per = (obs.loc[obs["in_scope"].eq(1) & obs["price"].notna()]
           .groupby(["platform", "keyword", "slot_id"])["price"]
           .agg(["median", "size"]).reset_index())
    rows = []
    for (plat, kw), g in per.groupby(["platform", "keyword"]):
        if len(g) < 2:
            continue
        lo, hi = g["median"].min(), g["median"].max()
        desc = " | ".join(f"S{r.slot_id} {r.median:.3f} 元 n={r.size}" for r in g.itertuples())
        rows.append([label(plat), kw, len(g), round(lo, 3), round(hi, 3),
                     round((hi - lo) / lo, 4) if lo > 0 else None, desc])
    return pd.DataFrame(rows, columns=cols).sort_values(
        ["相对漂移", "平台", "关键词"], ascending=[False, True, True])


def compute_slot_metrics(obs):
    """可比口径仅含每个时段均有标题命中记录的同平台同词组合。"""
    s = (obs.groupby("slot_id")
         .agg(slot_name=("slot_name", "first"), slot_span=("slot_span", "first"),
              start=("ts", "min"), end=("ts", "max"), obs=("price", "size"),
              kws=("keyword", "nunique"), plats=("platform", "nunique"))
         .reset_index().sort_values("slot_id"))
    common = None
    for sid, sub in obs.groupby("slot_id"):
        valid = sub[sub["in_scope"].eq(1) & sub["price"].notna()]
        kws = set(zip(valid["platform"], valid["keyword"]))
        common = kws if common is None else (common & kws)
    common = sorted(common) if common else []
    rows = []
    for _, r in s.iterrows():
        sub = obs[obs["slot_id"] == r["slot_id"]]
        scope = sub[sub["in_scope"] == 1]
        cm = scope[pd.MultiIndex.from_frame(scope[["platform", "keyword"]]).isin(common)]
        rows.append({
            "时段ID": int(r["slot_id"]), "时段": r["slot_name"], "区间": r["slot_span"],
            "开始": r["start"].strftime("%Y-%m-%d %H:%M"),
            "结束": r["end"].strftime("%Y-%m-%d %H:%M"),
            "时长分钟": round((r["end"] - r["start"]).total_seconds() / 60, 0),
            "观测数": len(sub), "品类内观测数": len(scope),
            "关键词数": int(r["kws"]), "平台数": int(r["plats"]),
            "价格中位_全量": round(scope["price"].median(), 2) if scope["price"].notna().any() else None,
            "可比关键词数": int(cm["keyword"].nunique()),
            "价格中位_可比口径": round(cm["price"].median(), 2) if cm["price"].notna().any() else None,
        })
    return pd.DataFrame(rows), common


def order_by_time(index, wstart):
    """按采样批次开始时间给索引排序（批次文件名是字母序，时间不一定是字母序）"""
    return pd.Series(index.map(lambda w: wstart[w]), index=index).sort_values().index


def compute_drift(obs, wave_info):
    """同一关键词跨采样批次的价格漂移（同平台内）"""
    scope_obs = obs[obs["in_scope"] == 1]
    wmap = wave_info.set_index("wave")
    rows = []
    for (plat, kw), sub in scope_obs.groupby(["platform", "keyword"]):
        per = sub.groupby("wave")["price"].median().dropna()
        per = per.loc[order_by_time(per.index, wmap["start"])]
        if len(per) >= 2:
            rows.append({
                "平台": label(plat), "关键词": kw, "观测批次数": int(len(per)),
                "价格中位最低": round(per.min(), 2), "价格中位最高": round(per.max(), 2),
                "相对漂移": round((per.max() - per.min()) / per.min(), 4) if per.min() else None,
                "首批与末批间隔分钟": round(
                    (wmap.loc[per.index[-1], "start"] - wmap.loc[per.index[0], "start"]).total_seconds() / 60, 1),
                "各批次中位": " | ".join(
                    "%s:%.2f" % (wmap.loc[w, "start"].strftime("%H:%M"), v) for w, v in per.items()),
            })
    df = pd.DataFrame(rows)
    if len(df):
        df = df.sort_values("相对漂移", ascending=False)
    return df


def compute_selection_effect(obs, wave_info):
    """关键词选择效应：同一批次内不同搜索词之间的价格离散度"""
    scope_obs = obs[obs["in_scope"] == 1]
    wmap = wave_info.set_index("wave")
    rows = []
    for w, sub in scope_obs.groupby("wave"):
        kwmed = sub.groupby("keyword")["price"].median()
        if len(kwmed) < 5:
            continue
        rows.append({
            "采样批次": w,
            "开始": wmap.loc[w, "start"].strftime("%Y-%m-%d %H:%M:%S"),
            "关键词数": len(kwmed),
            "关键词价格中位中位": round(kwmed.median(), 2),
            "关键词价格中位极差": round(kwmed.max() - kwmed.min(), 2),
            "关键词选择效应": rel_disp(kwmed),
        })
    return pd.DataFrame(rows)


def compute_result_overlap(obs, wave_info):
    """同一关键词、相邻两次快照之间的商品集合重合度（Jaccard）。

    区分两件完全不同的事：
      - 结果集在换（广告位轮换 / 排序个性化）-> 重合度低
      - 商品在变价 -> 由 compute_price_stability 衡量
    """
    scope_obs = obs[obs["in_scope"] == 1]
    wstart = wave_info.set_index("wave")["start"]
    rows = []
    for (plat, kw), sub in scope_obs.groupby(["platform", "keyword"]):
        sets = sub.groupby("wave")["item_id"].apply(lambda s: set(s.dropna()))
        sets = sets.loc[order_by_time(sets.index, wstart)]
        if len(sets) < 2:
            continue
        js = []
        items = list(sets.index)
        for i in range(len(items) - 1):
            a, b = sets[items[i]], sets[items[i + 1]]
            if not a or not b:
                continue
            js.append(len(a & b) / len(a | b))
        if js:
            rows.append({
                "平台": label(plat), "关键词": kw, "相邻快照对数": len(js),
                "重合度中位": round(float(pd.Series(js).median()), 4),
                "重合度最低": round(min(js), 4), "重合度最高": round(max(js), 4),
                "各批次商品数": " | ".join(str(len(sets[w])) for w in items),
            })
    df = pd.DataFrame(rows)
    if len(df):
        df = df.sort_values("重合度中位")
    return df


def compute_price_stability(obs):
    """同一商品被多次观测时，价格是否变化。

    这是对"漂移"的另一种解释路径：如果重复观测到的同一商品价格几乎不变，
    那么单次快照的不稳定来自结果集构成在变，而不是商品在变价。
    """
    scope_obs = obs[obs["in_scope"] == 1]
    rows = []
    for (plat, item), sub in scope_obs.groupby(["platform", "item_id"]):
        if sub["wave"].nunique() < 2:
            continue
        v = sub["price"].dropna()
        if len(v) < 2:
            continue
        rows.append({
            "平台": label(plat),
            "观测次数": int(len(v)),
            "价格最低": float(v.min()), "价格最高": float(v.max()),
            "相对变动": float((v.max() - v.min()) / v.min()) if v.min() else None,
            "是否变价": 1 if (v.max() != v.min()) else 0,
        })
    df = pd.DataFrame(rows)
    if not len(df):
        return df, None
    summary = {
        "重复观测商品数": len(df),
        "价格未变商品数": int((df["是否变价"] == 0).sum()),
        "价格未变占比": round(float((df["是否变价"] == 0).mean()), 4),
        "相对变动中位": round(float(df["相对变动"].median()), 6),
        "相对变动最大": round(float(df["相对变动"].max()), 4),
    }
    return df, summary


def compute_effect_comparison(drift, sel):
    """关键词选择效应 vs 采样时间效应的量级对比。

    表里必须自带「不可解释」说明（评审 M4/P1）：
    这张表是读者最可能先打开的一张，倍数行如果是裸露的数字，
    很容易被读成「选词比选时重要」。所以说明写进表本身，
    而不是只写在 README 或另一张表里。
    """
    rows = []
    sel_med = round(sel["关键词选择效应"].median(), 4) if len(sel) else None
    drift_med = round(drift["相对漂移"].median(), 4) if len(drift) else None
    if sel_med is not None:
        rows.append({"效应": "关键词选择", "度量": "同批次内各搜索词价格中位的 (max-min)/median",
                     "值": sel_med,
                     "可比性说明": "同一批次内不同搜索词之间的价格离散度；描述词与词之间的差异有多大"})
    if drift_med is not None:
        rows.append({"效应": "采样时间", "度量": "同搜索词跨批次价格中位漂移 (max-min)/min 的中位数",
                     "值": drift_med,
                     "可比性说明": "同一搜索词在不同采样批次之间的价格中位漂移；描述分钟级波动"})
    if sel_med is not None and drift_med:
        rows.append({"效应": "倍数（关键词选择 / 采样时间）", "度量": "前者 / 后者",
                     "值": round(sel_med / drift_med, 2),
                     "可比性说明": "【该倍数不可解释为「选词比选时重要」】两个效应的样本单位不同"
                                   "（词 vs 批次），比的是中位数之比而非同一实验设计下的处理效应；"
                                   "且「采样时间」因子的取值范围仅 64 分钟，衡量的是分钟级波动而非时点选择。"
                                   "本行只作定性参考，不作量化结论"})
        rows.append({"效应": "不可解释的原因", "度量": "为什么这个倍数不能当结论用",
                     "值": None,
                     "可比性说明": "① 样本单位不同（词 vs 批次）；② 采样时间因子的取值范围被压缩到 64 分钟，"
                                   "测不到跨天差异；③ 咖啡液一词在这 64 分钟内的批次中位范围为 11.36 至 15.06"
                                   "（漂移 0.3048），与「时间效应很小」自相矛盾；"
                                   "④ 因此本项目不下「选词比选时重要」的结论，"
                                   "跨天数据积累到多天多时点后重算再定"})
    return pd.DataFrame(rows)


def keyword_items(obs):
    """每个词内独立按链接取中位价。同一链接可以出现在多个词下。"""
    keys = ["platform", "keyword", "item_id"]
    frame = obs.sort_values(["collected_at", "source_file", *keys])
    first = frame.drop_duplicates(keys).set_index(keys)
    first["price"] = frame.groupby(keys)["price"].median()
    return first[first.in_scope.eq(1)].reset_index()


def compute_matched_keyword_price(sku):
    """入参为 keyword_items 生成的词内链接表。"""
    kw_med = (sku[sku["price"].notna()]
              .groupby(["platform", "keyword"])
              .agg(sku=("price", "size"), 价格中位=("price", "median"))
              .reset_index())
    piv = kw_med.pivot(index="keyword", columns="platform", values="价格中位")
    cnt = kw_med.pivot(index="keyword", columns="platform", values="sku")
    if not {"taobao", "jd"} <= set(piv.columns):
        return pd.DataFrame()
    common = piv.dropna()
    if set(["taobao", "jd"]).issubset(piv.columns):
        common = common[(cnt.loc[common.index, "taobao"] >= 3) & (cnt.loc[common.index, "jd"] >= 3)]
    rows = []
    for kw, row in common.iterrows():
        rows.append({
            "关键词": kw,
            "淘宝价格中位": row["taobao"],
            "京东价格中位": row["jd"],
            "京东/淘宝": round(row["jd"] / row["taobao"], 3),
            "淘宝SKU": int(cnt.loc[kw, "taobao"]),
            "京东SKU": int(cnt.loc[kw, "jd"]),
        })
    df = pd.DataFrame(rows)
    if len(df):
        df = df.sort_values("京东/淘宝", ascending=False)
    return df


P1_INSCOPE = os.path.join(ROOT, "data", "processed", "coffee_inscope.csv")

# 第一阶段用过的 12 个搜索词。第二阶段用 48 个词扩样，
# 因此"阶段二 vs 阶段一"的指标变化里混着两股力：
#   采样框变化（换搜索词） + 批次变化（同一批词反复采、结果集轮换）。
# 复检表把两股力拆开：中间一列用"阶段二里同样这 12 个词"的样本，
# 两段差值依赖观察顺序，同一链接可能跨词重复。不可解释为纯批次效应。
P1_KEYWORDS = ["咖啡液", "咖啡液 1kg", "冷萃咖啡液", "咖啡液胶囊", "咖啡液商用", "意式咖啡液",
               "咖啡液 家用", "咖啡液 瓶装", "浓缩咖啡液", "加浓美式", "速溶咖啡液", "浓缩液"]


def _rel_change(v1, v2):
    """相对变化幅度；无法比较时返回 None"""
    try:
        a, b = float(v1), float(v2)
    except (TypeError, ValueError):
        return None
    if pd.isna(a) or pd.isna(b):
        return None
    if a == b:
        return 0.0
    base = max(abs(a), abs(b))
    return abs(a - b) / base if base else None


def _grade(rel):
    if pd.isna(rel):
        return "不可比"
    if rel <= 0.05:
        return "基本一致"
    if rel <= 0.15:
        return "小幅变化"
    if rel <= 0.30:
        return "中等变化"
    return "明显变化"


def compute_phase1_recheck(mc_sku, mc_obs, p1_path=None):
    """第一阶段结论在第二阶段样本上的逐条复检（含两股力的拆分）。

    第一阶段：淘宝单平台 229 个品类内 SKU（data/processed/coffee_inscope.csv）
    第二阶段：淘宝单平台 N 个品类内 SKU（同一套解析口径，数据/processed/mc_inscope.csv）
    两个文件由同一份解析函数生成，因此可以直接逐指标对照。
    """
    p1 = pd.read_csv(p1_path or P1_INSCOPE, dtype=str, encoding="utf-8-sig").fillna("")
    for c in ["price", "price_per_100ml", "price_per_100g", "sales_min"]:
        p1[c] = pd.to_numeric(p1[c], errors="coerce")
    p2_all = mc_sku[mc_sku["platform"] == "taobao"].copy()
    # 同框样本必须从"观测级"取：商品级表的 keyword 是首次命中的搜索词，
    # 直接用 keyword 列过滤会漏掉那些先被别的词命中、后被这 12 个词命中的商品。
    same_obs = mc_obs[(mc_obs["platform"] == "taobao") & mc_obs.keyword.isin(P1_KEYWORDS)]
    _, p2_same = bm.build_sku_scope(same_obs)

    rows = []

    def add(name, v1, v2_same, v2_all, note):
        rows.append({"指标": name, "单位": note,
                     "阶段一_12词1批": v1,
                     "阶段二_同12词多批": v2_same,
                     "阶段二_48词全框": v2_all})

    def band_share(df, band):
        vc = df["price_band"].value_counts()
        return round(float(vc.get(band, 0)) / len(df) * 100, 1)

    def claim_mult(df, word):
        sub = df[df["title"].str.contains(word, regex=False, na=False)]
        if len(sub) < 8 or df["price"].median() == 0:
            return None
        return round(float(sub["price"].median()) / float(df["price"].median()), 2)

    def brand_share(df, brand):
        brands = df[df["brand_tier"] == "品牌"]
        if not len(brands):
            return None
        return round(float((brands["brand"] == brand).sum()) / len(brands) * 100, 1)

    def med(df, col):
        return round(float(df[col].median()), 2)

    add("品类内 SKU 数", len(p1), len(p2_same), len(p2_all), "个")
    add("价格中位数", med(p1, "price"), med(p2_same, "price"), med(p2_all, "price"), "元")
    add("价格下界", p1["price"].min(), p2_same["price"].min(), p2_all["price"].min(), "元")
    add("价格上界", p1["price"].max(), p2_same["price"].max(), p2_all["price"].max(), "元")
    for b in PRICE_BANDS:
        add("价格带[%s]占比" % b, band_share(p1, b), band_share(p2_same, b),
            band_share(p2_all, b), "%")
    add("100元以上 SKU 数", int((p1["price_band"] == "100元以上").sum()),
        int((p2_same["price_band"] == "100元以上").sum()),
        int((p2_all["price_band"] == "100元以上").sum()), "个")
    add("品牌层 SKU 数", int((p1["brand_tier"] == "品牌").sum()),
        int((p2_same["brand_tier"] == "品牌").sum()),
        int((p2_all["brand_tier"] == "品牌").sum()), "个")
    add("长尾店铺 SKU 数", int((p1["brand_tier"] == "长尾店铺").sum()),
        int((p2_same["brand_tier"] == "长尾店铺").sum()),
        int((p2_all["brand_tier"] == "长尾店铺").sum()), "个")
    add("瑞幸占品牌层比例", brand_share(p1, "瑞幸"), brand_share(p2_same, "瑞幸"),
        brand_share(p2_all, "瑞幸"), "%")
    add("每100ml 可算样本", int(p1["price_per_100ml"].notna().sum()),
        int(p2_same["price_per_100ml"].notna().sum()),
        int(p2_all["price_per_100ml"].notna().sum()), "个")
    add("每100ml 中位数", med(p1, "price_per_100ml"), med(p2_same, "price_per_100ml"),
        med(p2_all, "price_per_100ml"), "元")
    add("每100g 可算样本", int(p1["price_per_100g"].notna().sum()),
        int(p2_same["price_per_100g"].notna().sum()),
        int(p2_all["price_per_100g"].notna().sum()), "个")
    add("每100g 中位数", med(p1, "price_per_100g"), med(p2_same, "price_per_100g"),
        med(p2_all, "price_per_100g"), "元")

    def small_pack(df):
        return int(df["unit_name"].isin(["杯", "条", "颗"]).sum())

    add("独立小包装 SKU 数", small_pack(p1), small_pack(p2_same), small_pack(p2_all), "杯+条+颗")
    for w in ["阿拉比卡", "鲜萃", "冷萃", "0糖0脂", "进口", "榛果"]:
        add("标题词价差[%s]" % w, claim_mult(p1, w), claim_mult(p2_same, w),
            claim_mult(p2_all, w), "价差倍数")

    df = pd.DataFrame(rows)
    # 规模类指标（样本量、SKU 计数）本来就会随采样量变化，不算"结论变了"，
    # 结论是否站得住要看比例类/中位类指标。
    scale_metrics = {"品类内 SKU 数", "品牌层 SKU 数", "长尾店铺 SKU 数", "每100ml 可算样本",
                     "每100g 可算样本", "100元以上 SKU 数", "独立小包装 SKU 数"}
    df["指标类型"] = df["指标"].map(lambda x: "规模类" if x in scale_metrics else "结论类")
    df["总变化幅度"] = df.apply(lambda r: _rel_change(r["阶段一_12词1批"], r["阶段二_48词全框"]), axis=1)
    df["同词多批相对差"] = df.apply(lambda r: _rel_change(r["阶段一_12词1批"], r["阶段二_同12词多批"]), axis=1)
    df["扩词相对差"] = df.apply(lambda r: _rel_change(r["阶段二_同12词多批"], r["阶段二_48词全框"]), axis=1)
    df["总变化评级"] = df["总变化幅度"].map(_grade)
    return df


def compute_matched_slot_price(obs, wave_info):
    """同关键词配对的"同时段"口径。

    商品级去重口径（compute_matched_keyword_price）把不同批次的商品混在一个样本里，
    比值会依赖"哪一次快照的商品先进了去重表"。这里再给一个同时段口径：
    在同一个采集时段内，两个平台同一个搜索词的价格中位数之比。
    """
    scope = obs[obs["in_scope"] == 1]
    rows = []
    for sid, sub in scope.groupby("slot_id"):
        med = sub.groupby(["platform", "keyword"])["price"].median().reset_index()
        piv = med.pivot(index="keyword", columns="platform", values="price")
        if not set(["taobao", "jd"]).issubset(piv.columns):
            continue
        for kw, row in piv.dropna().iterrows():
            rows.append({
                "时段": sub["slot_name"].iloc[0], "关键词": kw,
                "淘宝价格中位": round(float(row["taobao"]), 2),
                "京东价格中位": round(float(row["jd"]), 2),
                "京东/淘宝": round(float(row["jd"]) / float(row["taobao"]), 3),
            })
    return pd.DataFrame(rows)


import config  # noqa: E402  数据截止时间切片


def main():
    os.makedirs(TAB_DIR, exist_ok=True)
    os.makedirs(FIG_DIR, exist_ok=True)

    sku, obs = load_processed()
    # 按数据截止时间切片：跨天采集仍在进行，新数据不进本轮分析表
    obs = config.slice_by_cutoff(obs)
    sku = config.slice_by_cutoff(sku)
    platforms = [p for p in ["taobao", "jd"] if p in set(sku["platform"])]

    print("=" * 74)
    print("阶段二 · 跨平台与多时段分析")
    print("=" * 74)
    print(f"品类内商品级样本 {len(sku)}（{', '.join(label(p) for p in platforms)}）；"
          f"观测级样本 {len(obs)}；采样批次 {obs['wave'].nunique()}；时段 {obs['slot_id'].nunique()}")

    per_keyword = keyword_items(obs)
    # ---------------- 1. 平台画像 ----------------
    rows = []
    for p in platforms:
        sub = sku[sku["platform"] == p]
        brands = sub[sub["brand_tier"] == "品牌"]
        ml = sub[sub["price_per_100ml"].notna()]
        gk = sub[sub["price_per_100g"].notna()]
        share = brands["brand"].value_counts() / len(brands) if len(brands) else pd.Series(dtype=float)
        rows.append({
            "平台": label(p),
            "品类内SKU": len(sub),
            "覆盖关键词数": per_keyword.loc[per_keyword.platform.eq(p), "keyword"].nunique(),
            "价格中位": round(sub["price"].median(), 2) if sub["price"].notna().any() else None,
            "价格均值": round(sub["price"].mean(), 2) if sub["price"].notna().any() else None,
            "价格下界": sub["price"].min(),
            "价格上界": sub["price"].max(),
            "付款文案数值中位": sub["sales_min"].median(),
            "首次为广告位占比": round((sub["is_ad"] == 1).mean(), 3),
            "品牌层SKU": len(brands),
            "长尾店铺SKU": int((sub["brand_tier"] == "长尾店铺").sum()),
            "未识别SKU": int((sub["brand_tier"] == "未识别").sum()),
            "品牌CR3": round(share.head(3).sum(), 3) if len(share) else None,
            "品牌HHI": int((share ** 2).sum() * 10000) if len(share) else None,
            "每100ml可算数": len(ml),
            "每100ml中位": round(ml["price_per_100ml"].median(), 2) if len(ml) else None,
            "每100g可算数": len(gk),
            "每100g中位": round(gk["price_per_100g"].median(), 2) if len(gk) else None,
            "平均命中关键词数": round(sub["keyword_hits"].mean(), 2) if len(sub) else None,
        })
    summary = pd.DataFrame(rows)
    save_csv(summary, "mc_platform_summary.csv")
    print()
    print("— 平台画像 —")
    print(summary.to_string(index=False))

    # ---------------- 2. 同关键词配对的价格对比 ----------------
    matched = compute_matched_keyword_price(per_keyword)
    if len(matched):
        save_csv(matched, "mc_matched_keyword_price.csv")
        print()
        print(f"— 同关键词配对可比的价格差（两平台都出现的 {len(matched)} 个关键词，每边 SKU>=3）—")
        print(matched.to_string(index=False))
        print(f"   京东/淘宝 价格中位比的中位数 = {matched['京东/淘宝'].median()}")
    else:
        print()
        print("— 同关键词配对：两平台暂未出现足够的共同关键词，暂不可比 —")

    matched_slot = compute_matched_slot_price(obs, compute_wave_info(obs))
    if len(matched_slot):
        save_csv(matched_slot, "mc_matched_keyword_price_by_slot.csv")
        print()
        print("— 同关键词配对·同时段口径（同一采集时段内两平台同一搜索词）—")
        print(matched_slot.to_string(index=False))

    # ---------------- 3. 价格带 / 规格 / 单位成本 ----------------
    pb_rows = []
    for p in platforms:
        sub = sku[sku["platform"] == p]
        vc = sub["price_band"].value_counts().reindex(PRICE_BANDS).fillna(0).astype(int)
        for b, c in vc.items():
            pb_rows.append({"平台": label(p), "价格带": b, "SKU数": int(c),
                            "占比": round(c / len(sub), 3) if len(sub) else 0})
    pb = pd.DataFrame(pb_rows)
    save_csv(pb, "mc_platform_priceband.csv")

    sp_rows = []
    for p in platforms:
        sub = sku[sku["platform"] == p]
        for u, c in sub["unit_name"].value_counts().items():
            sp_rows.append({"平台": label(p), "规格形态": u, "SKU数": int(c),
                            "占比": round(c / len(sub), 3) if len(sub) else 0})
    save_csv(pd.DataFrame(sp_rows), "mc_platform_spec.csv")

    uc_rows = []
    for p in platforms:
        sub = sku[sku["platform"] == p]
        for name_, col, unit in (("每100ml", "price_per_100ml", "元/100ml"),
                                 ("每100g", "price_per_100g", "元/100g")):
            v = sub[sub[col].notna()][col]
            uc_rows.append({
                "平台": label(p), "口径": name_, "可算样本": len(v),
                "中位": round(v.median(), 2) if len(v) else None,
                "下界": v.min() if len(v) else None,
                "上界": v.max() if len(v) else None,
                "单位": unit,
            })
    uc = pd.DataFrame(uc_rows)
    save_csv(uc, "mc_platform_unit_cost.csv")
    print()
    print("— 单位成本（整件口径，与阶段一同口径）—")
    print(uc.to_string(index=False))

    # ---------------- 4. 品牌结构与集中度 ----------------
    br_rows = []
    for p in platforms:
        sub = sku[(sku["platform"] == p) & (sku["brand_tier"] == "品牌")]
        if not len(sub):
            continue
        bc = sub["brand"].value_counts()
        share = bc / len(sub)
        br_rows.append({
            "平台": label(p), "品牌层SKU": len(sub),
            "CR1": round(share.iloc[0], 3), "CR3": round(share.head(3).sum(), 3),
            "CR5": round(share.head(5).sum(), 3),
            "HHI": int((share ** 2).sum() * 10000),
            "第一品牌": bc.index[0], "第一品牌SKU": int(bc.iloc[0]),
        })
        save_csv(pd.DataFrame([{"平台": label(p), "品牌": b, "SKU数": int(c),
                                "占比": round(c / len(sub), 3)} for b, c in bc.head(12).items()]),
                 f"mc_brand_top_{p}.csv")
    conc = pd.DataFrame(br_rows)
    save_csv(conc, "mc_platform_concentration.csv")
    print()
    print("— 品牌层集中度（搜索结果暴露的 SKU 集中度，不是市场份额）—")
    print(conc.to_string(index=False) if len(conc) else "   样本不足")

    # ---------------- 5. 关键词覆盖 ----------------
    kc = (per_keyword.groupby(["platform", "keyword"])
          .agg(SKU数=("price", "size"), 价格中位=("price", "median"),
               付款文案数值中位=("sales_min", "median")).round(2).reset_index())
    kc["平台"] = kc["platform"].map(label)
    kc = kc[["平台", "platform", "keyword", "SKU数", "价格中位", "付款文案数值中位"]]
    save_csv(kc, "mc_keyword_coverage.csv")

    # ---------------- 6. 多时段稳定性 ----------------
    wave_info = compute_wave_info(obs)
    wave_out = wave_info.copy()
    wave_out["start_s"] = wave_out["start"].dt.strftime("%Y-%m-%d %H:%M:%S")
    wave_out["end_s"] = wave_out["end"].dt.strftime("%Y-%m-%d %H:%M:%S")
    wave_out = wave_out[["wave", "slot_name", "slot_span", "platform", "start_s", "end_s",
                         "gap_min", "obs", "in_scope_obs", "kws"]]
    wave_out.columns = ["采样批次", "时段", "时段区间", "平台", "开始", "结束",
                        "距上一批次分钟", "观测数", "品类内观测数", "关键词数"]
    save_csv(wave_out, "mc_wave_metrics.csv")
    print()
    print("— 采样批次（一个文件 = 一次观测）—")
    print(wave_out.to_string(index=False))

    slot_df, common_kw = compute_slot_metrics(obs)
    save_csv(slot_df, "mc_slot_metrics.csv")
    save_csv(compute_slot_stability(obs), "mc_slot_stability.csv")
    print()
    print(f"— 采集时段（可比口径 = 所有时段都出现过的 {len(common_kw)} 个同平台同词组合）—")
    print(slot_df.to_string(index=False))

    drift = compute_drift(obs, wave_info)
    save_csv(drift, "mc_slot_repeat_keywords.csv")
    print()
    print("— 同一关键词跨采样批次的价格漂移（同平台内）—")
    print(drift.to_string(index=False) if len(drift) else "   暂无可跨批次比较的重复观测")
    if len(drift):
        print(f"   关键词数 {len(drift)}｜中位漂移 {drift['相对漂移'].median() * 100:.1f}%｜"
              f"最大漂移 {drift['相对漂移'].max() * 100:.1f}%｜"
              f"漂移<=5% 的关键词占比 {(drift['相对漂移'] <= 0.05).mean():.0%}")

    sel = compute_selection_effect(obs, wave_info)
    save_csv(sel, "mc_keyword_selection_effect.csv")
    print()
    print("— 关键词选择效应（同一批次内，不同搜索词之间的价格离散度）—")
    print(sel.to_string(index=False) if len(sel) else "   样本不足")

    overlap = compute_result_overlap(obs, wave_info)
    save_csv(overlap, "mc_result_set_overlap.csv")
    print()
    print("— 结果集重合度（同一关键词相邻两次快照的商品集合 Jaccard）—")
    print(overlap.to_string(index=False) if len(overlap) else "   样本不足")

    item_price, price_stability = compute_price_stability(obs)
    save_csv(item_price, "mc_item_price_stability.csv")
    if price_stability:
        save_csv(pd.DataFrame([{"指标": k, "值": v} for k, v in price_stability.items()]),
                 "mc_price_stability_summary.csv")
    print()
    print("— 同一商品被重复观测时的价格稳定性 —")
    print(price_stability if price_stability else "   样本不足")

    effect = compute_effect_comparison(drift, sel)
    save_csv(effect, "mc_effect_comparison.csv")
    print()
    print("— 关键词选择效应 vs 采样时间效应 —")
    print(effect.to_string(index=False))

    # ---------------- 6.4 第一阶段结论复检 ----------------
    recheck = compute_phase1_recheck(sku, obs)
    save_csv(recheck, "mc_phase1_recheck.csv")
    print()
    print("— 第一阶段结论在第二阶段样本（淘宝）上的复检 —")
    print(recheck.to_string(index=False))
    print()
    print("— 复检评级分布（只看结论类指标）—")
    concl = recheck[recheck["指标类型"] == "结论类"]
    print(concl["总变化评级"].value_counts().to_string())
    print(f"   结论类指标共 {len(concl)} 项；规模类指标 {len(recheck) - len(concl)} 项不计入评级")

    # ---------------- 7. 主张词复检（两平台分别） ----------------
    claim_rows = []
    for p in platforms:
        sub = sku[sku["platform"] == p]
        base = sub["price"].median()
        for group, words in CLAIMS.items():
            for w in words:
                hit = sub[sub["title"].str.contains(w, regex=False, na=False)]
                if not len(hit):
                    continue
                row = {"平台": label(p), "主张组": group, "主张词": w,
                       "商品数": len(hit), "覆盖率": round(len(hit) / len(sub), 3),
                       "全体价格中位": round(base, 2)}
                if len(hit) >= MIN_N_PREMIUM:
                    row["价格中位"] = round(hit["price"].median(), 2)
                    row["价差倍数"] = round(hit["price"].median() / base, 2)
                claim_rows.append(row)
    save_csv(pd.DataFrame(claim_rows), "mc_claim_by_platform.csv")

    # ---------------- 8. 图 ----------------
    colors = {"taobao": "#c96f3f", "jd": "#2f6f6b", "淘宝": "#c96f3f", "京东": "#2f6f6b"}
    if platforms:
        fig, axes = plt.subplots(2, 2, figsize=(15, 10))
        for p in platforms:
            sub = sku[(sku["platform"] == p) & sku["price"].notna()]
            axes[0][0].hist(sub["price"], bins=25, alpha=0.55, label=label(p), color=colors.get(p))
        axes[0][0].set_title("价格分布（元，品类内）")
        axes[0][0].set_xlabel("展示价")
        axes[0][0].legend()

        if len(pb):
            pivpb = pb.pivot(index="价格带", columns="平台", values="占比").reindex(PRICE_BANDS)
            pivpb.plot(kind="bar", ax=axes[0][1], color=[colors[p] for p in pivpb.columns])
            axes[0][1].set_title("平台内价格带占比（分母分别计算）")
            axes[0][1].set_xlabel("")
            axes[0][1].tick_params(axis="x", rotation=25)
            axes[0][1].legend(title="平台", fontsize=8)

        boxdata, boxlabels = [], []
        for p in platforms:
            v = sku[(sku["platform"] == p) & sku["price_per_100ml"].notna()]["price_per_100ml"]
            if len(v):
                boxdata.append(v)
                boxlabels.append(f"{label(p)} n={len(v)}")
        if boxdata:
            axes[1][0].boxplot(boxdata, tick_labels=boxlabels, showfliers=False)
            axes[1][0].set_title("每 100ml 价格（整件口径）")
            axes[1][0].set_ylabel("元 / 100ml")

        for p in platforms:
            sub = sku[sku["platform"] == p]
            vc = sub["unit_name"].value_counts().head(6)
            axes[1][1].bar([f"{label(p)}-{u}" for u in vc.index], vc.values,
                            color=colors.get(p), alpha=0.85, label=label(p))
        axes[1][1].set_title("规格形态 TOP（标题可解析）")
        axes[1][1].tick_params(axis="x", rotation=30)
        plt.tight_layout()
        plt.savefig(os.path.join(FIG_DIR, "05_platform_price_compare.png"), dpi=140)
        plt.close()

    if len(slot_df) >= 2:
        fig, axes = plt.subplots(1, 3, figsize=(20, 5.5))
        comp = slot_df[slot_df["价格中位_可比口径"].notna()]
        axes[0].plot(comp["时段"], comp["价格中位_可比口径"], marker="o", color="#2f6f6b",
                     label="同平台同词的展示行中位价")
        axes[0].plot(slot_df["时段"], slot_df["价格中位_全量"], marker="s", color="#b9b9b9",
                     ls="--", label="价格中位（全量口径）")
        axes[0].set_ylabel("元")
        axes[0].legend(fontsize=8)
        axes[0].set_title("各采集时段的价格中位")
        if len(drift):
            d = drift.sort_values("相对漂移")
            axes[1].barh(d["关键词"], d["相对漂移"] * 100,
                         color=["#c96f3f" if v > 0.05 else "#2f6f6b" for v in d["相对漂移"]])
            axes[1].axvline(5, color="black", ls=":", lw=1)
            axes[1].set_xlabel("跨批次价格中位漂移 %")
            axes[1].set_title("同一关键词跨采样批次漂移（>5% 标红）")
        if len(overlap):
            o = overlap.sort_values("重合度中位")
            axes[2].barh(o["关键词"], o["重合度中位"] * 100, color="#4a7ba7")
            axes[2].set_xlabel("相邻快照商品集合重合度 %")
            axes[2].set_title("结果集在换（不是商品在变价）")
            axes[2].tick_params(axis="y", labelsize=8)
        for ax in axes:
            ax.tick_params(axis="x", rotation=25)
        plt.tight_layout()
        plt.savefig(os.path.join(FIG_DIR, "06_slot_stability.png"), dpi=140)
        plt.close()

    if platforms:
        fig, axes = plt.subplots(1, 2, figsize=(15, 5.5))
        for p in platforms:
            sub = sku[(sku["platform"] == p) & (sku["brand_tier"] == "品牌")]
            if not len(sub):
                continue
            bc = sub["brand"].value_counts().head(10)
            axes[0].barh([f"{label(p)}-{b}" for b in bc.index][::-1], bc.values[::-1],
                         color=colors.get(p), alpha=0.85)
        axes[0].set_title("各平台品牌层 TOP10（SKU 数）")
        axes[0].set_xlabel("SKU 数")
        if len(conc):
            x = range(len(conc))
            axes[1].bar([a - 0.2 for a in x], conc["CR3"], width=0.4,
                        color=[colors.get(q, "#999") for q in conc["平台"]], label="CR3")
            axes[1].bar([a + 0.2 for a in x], conc["CR5"], width=0.4,
                        color=[colors.get(q, "#999") for q in conc["平台"]], alpha=0.55, label="CR5")
            axes[1].set_xticks(list(x))
            axes[1].set_xticklabels(conc["平台"])
            axes[1].set_ylabel("占比")
            axes[1].set_title("品牌层集中度（SKU 口径，非市场份额）")
            axes[1].legend()
        plt.tight_layout()
        plt.savefig(os.path.join(FIG_DIR, "07_platform_brand_spec.png"), dpi=140)
        plt.close()

    print()
    print("图已保存:")
    for f in ["05_platform_price_compare.png", "06_slot_stability.png", "07_platform_brand_spec.png"]:
        print("  ", os.path.join("output", "figures", f))


if __name__ == "__main__":
    main()
