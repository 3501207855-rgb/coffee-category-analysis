"""阶段二质量与统计增强：样本质量分层、敏感性对比、bootstrap 区间、公平效应对比。

输出（全部写入 output/tables/）：
  mc_sensitivity.csv          剔除可疑样本前后的关键指标对比
  mc_suspicious_samples.csv   可疑样本清单（每条含命中信号）
  mc_expiry_promo.csv         临期/清仓与促销分层
  mc_official_dealer.csv      官方店与经销商分层
  mc_bootstrap_ci.csv         关键中位数的 bootstrap 置信区间
  mc_effect_fair.csv          同口径的关键词效应 vs 采样时间效应
  mc_quality_summary.csv      各标记的命中规模汇总

口径纪律：
  * bootstrap 在商品层（platform+item_id）重采样，不在观测层，
    因为同一商品被重复观测会导致有效样本量被高估。
  * 随机种子固定，任何人重跑得到相同区间。
  * 京东样本量小，所有京东指标只作线索，不下结论。
"""

import os
import sys

import numpy as np
import pandas as pd

import build_multichannel as bm
import audit_scope_boundary  # noqa: E402  品类边界候选规则与审计口径共用
import quality  # noqa: E402  商品形态判定

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SRC_DIR)
ROOT = os.path.dirname(SRC_DIR)
OUT = os.path.join(ROOT, "data", "processed")
TAB = os.path.join(ROOT, "output", "tables")

BOOT_N = 2000
BOOT_SEED = 20261214

# 跨平台比值里，京东样本量低于此值一律只作线索
JD_CLUE_MIN = 50


def bootstrap_median_ci(values, n_boot=BOOT_N, seed=BOOT_SEED, alpha=0.05):
    """对中位数做 bootstrap 置信区间。返回 (中位数, 下界, 上界, 有效样本量)。

    在商品层重采样：调用方需先按商品去重。
    """
    v = np.asarray([x for x in values if x == x and x is not None], dtype=float)
    # 先排序再重采样：区间只取决于数值集合，与数据行序无关，
    # 否则同一批数据换个行序就会得到不一样的区间，削弱可复现性。
    v = np.sort(v)
    if len(v) < 5:
        # 返回 4 元组，与调用方的解包保持一致
        med = float(np.median(v)) if len(v) else float("nan")
        return med, float("nan"), float("nan"), len(v)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(v), size=(n_boot, len(v)))
    meds = np.median(v[idx], axis=1)
    lo = float(np.quantile(meds, alpha / 2))
    hi = float(np.quantile(meds, 1 - alpha / 2))
    return (float(np.median(v)), lo, hi, len(v))


def load():
    obs = pd.read_csv(os.path.join(OUT, "mc_obs.csv"), encoding="utf-8-sig")
    sku = pd.read_csv(os.path.join(OUT, "mc_sku.csv"), encoding="utf-8-sig")
    scope = pd.read_csv(os.path.join(OUT, "mc_inscope.csv"), encoding="utf-8-sig")
    return obs, sku, scope


def sku_level(df):
    """与主表和留一法共用唯一的链接聚合规则。"""
    return bm.build_sku_scope(df)[0]


def pct_bootstrap(values, n_boot=BOOT_N, seed=BOOT_SEED):
    """占比的 bootstrap 区间。"""
    v = np.asarray([1 if x else 0 for x in values], dtype=float)
    if len(v) < 5:
        med = float(np.median(v)) if len(v) else float("nan")
        return med, float("nan"), float("nan"), len(v)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(v), size=(n_boot, len(v)))
    means = v[idx].mean(axis=1)
    return (float(v.mean()), float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975)), len(v))


def build_sensitivity(obs, sku):
    """剔除可疑样本前后的关键指标对比。

    三档口径：
      全量        全部品类内商品
      剔除可疑    剔除任一信号命中的商品
      保守口径    剔除可疑 + 剔除临期 + 仅非广告位
    """
    ins = sku[sku["in_scope"] == 1].copy()
    masks = {
        "全量": pd.Series(True, index=ins.index),
        "剔除可疑": ~ins["suspect_any"],
        "保守口径": (~ins["suspect_any"]) & (~ins["is_expiry"]) & (ins["is_ad"].astype(str) != "1"),
    }
    rows = []
    for label, mask in masks.items():
        sub = ins[mask]
        for plat in ["taobao", "jd"]:
            s = sub[sub["platform"] == plat]
            if len(s) == 0:
                continue
            uc = s["price_per_100ml"].dropna()
            ug = s["price_per_100g"].dropna()
            med, lo, hi, n = bootstrap_median_ci(uc)
            gmed, glo, ghi, gn = bootstrap_median_ci(ug)
            rows.append({
                "口径": label,
                "平台": plat,
                "品类内商品数": len(s),
                "价格中位": round(float(s["price"].median()), 2) if s["price"].notna().any() else None,
                "每100ml可算样本": n,
                "每100ml中位": round(med, 2) if n else None,
                "每100ml_CI95下": round(lo, 2) if n else None,
                "每100ml_CI95上": round(hi, 2) if n else None,
                "每100g可算样本": gn,
                "每100g中位": round(gmed, 2) if gn else None,
                "每100g_CI95下": round(glo, 2) if gn else None,
                "每100g_CI95上": round(ghi, 2) if gn else None,
                "样本提示": "淘宝 n≥30" if (plat == "taobao" and n >= 30) else "小样本",
            })
    return pd.DataFrame(rows)


def build_suspicious_list(obs):
    """可疑样本清单：每条观测 + 它命中的信号。"""
    cols = ["platform", "keyword", "collected_at", "title", "price", "shop", "item_id",
            "is_ad", "price_var_rel", "suspect_price", "suspect_unit_cost",
            "suspect_ad_low", "suspect_any"]
    s = obs[obs["suspect_any"] == True].copy()  # noqa: E712
    s["命中信号"] = s.apply(lambda r: "|".join([
        x for x, f in [("S1价格不稳定", r["suspect_price"]),
                       ("S2单位成本离群", r["suspect_unit_cost"]),
                       ("S3广告位极低价", r["suspect_ad_low"])] if f]), axis=1)
    return s[[c for c in cols if c in s.columns] + ["命中信号"]]


def build_expiry_promo(sku):
    """临期/清仓与促销分层。"""
    ins = sku[sku["in_scope"] == 1].copy()
    rows = []
    groups = {
        "全部": pd.Series(True, index=ins.index),
        "非临期": ~ins["is_expiry"],
        "临期或清仓": ins["is_expiry"],
    }
    for gname, gmask in groups.items():
        for pstate in ["是", "否", "未判定"]:
            sub = ins[gmask & (ins["promo_state"].astype(str) == pstate)]
            if len(sub) == 0:
                continue
            uc = sub["price_per_100ml"].dropna()
            med, lo, hi, n = bootstrap_median_ci(uc)
            rows.append({
                "分组": gname,
                "促销状态": pstate,
                "品类内商品数": len(sub),
                "价格中位": round(float(sub["price"].median()), 2),
                "每100ml可算样本": n,
                "每100ml中位": round(med, 2) if n else None,
                "每100ml_CI95下": round(lo, 2) if n else None,
                "每100ml_CI95上": round(hi, 2) if n else None,
                "样本提示": "n≥30" if n >= 30 else "小样本",
            })
    return pd.DataFrame(rows)


def build_official_dealer(sku):
    """官方店与经销商分层。"""
    ins = sku[sku["in_scope"] == 1].copy()
    rows = []
    for plat in ["taobao", "jd"]:
        for stype in ["店名命中品牌及官方类标识", "其他已识别品牌链接", "未判定"]:
            sub = ins[(ins["platform"] == plat) & (ins["shop_type"] == stype)]
            if len(sub) == 0:
                continue
            uc = sub["price_per_100ml"].dropna()
            med, lo, hi, n = bootstrap_median_ci(uc)
            rows.append({
                "平台": plat,
                "店铺类型": stype,
                "品类内商品数": len(sub),
                "价格中位": round(float(sub["price"].median()), 2),
                "每100ml可算样本": n,
                "每100ml中位": round(med, 2) if n else None,
                "每100ml_CI95下": round(lo, 2) if n else None,
                "每100ml_CI95上": round(hi, 2) if n else None,
                "样本提示": "淘宝 n≥30" if (plat == "taobao" and n >= 30) else "小样本",
            })
    return pd.DataFrame(rows)


def build_bootstrap_ci(sku):
    """关键中位数的 bootstrap 置信区间（商品层重采样）。"""
    ins = sku[sku["in_scope"] == 1].copy()
    rows = []
    # 平台取值必须与 ins["platform"] 里的原始值一致（英文），
    # 否则筛选恒为空，bootstrap 会静默输出全 0。
    targets = [
        ("taobao", "价格中位", lambda s: s["price"]),
        ("taobao", "每100ml中位", lambda s: s["price_per_100ml"]),
        ("taobao", "每100g中位", lambda s: s["price_per_100g"]),
        ("jd", "价格中位", lambda s: s["price"]),
        ("jd", "每100ml中位", lambda s: s["price_per_100ml"]),
    ]
    for plat, metric, fn in targets:
        s = ins[ins["platform"] == plat]
        med, lo, hi, n = bootstrap_median_ci(fn(s).dropna())
        rows.append({
            "平台": plat,
            "指标": metric,
            "样本量n": n,
            "中位数": round(med, 2) if n else None,
            "CI95下界": round(lo, 2) if n else None,
            "CI95上界": round(hi, 2) if n else None,
            "区间宽度": round(hi - lo, 2) if n else None,
            "重采样次数": BOOT_N,
            "随机种子": BOOT_SEED,
            "样本提示": "淘宝 n≥30" if (plat == "taobao" and n >= 30) else "小样本",
        })
    return pd.DataFrame(rows)


def build_fair_effects(obs):
    """同口径的"关键词选择效应" vs "采样时间效应"。

    为什么要重做：原来的 7.76 倍，两个效应用的分母不同（一个除以中位数、一个除以最小值），
    样本的搜索词集合也不一致，因此倍数不具可比性。

    更关键的约束（由采样设计决定，不是可以事后挑选的）：
      本项目的 48 个搜索词分为两类 ——
        * 36 个词只在 1 个批次被采过一次，是一次性全景扫描，
          它们能回答"这个品类长什么样"，但不能回答"结论稳不稳"；
        * 12 个词被重复采样 3-4 次，是唯一能做稳定性检验的词。
      没有任何一个批次覆盖全部 12 个词，词与批次之间不是网格而是稀疏交叠，
      所以"同一批关键词跨全部批次"这个理想设计在现有数据上无法实现。

    因此这里的公平比较严格限定在可比的子集上：
      * 时间效应：对每个多批次词，算它在各批次之间的离散度，取中位数；
      * 选词效应：对每个批次，算该批次内各词价格中位之间的离散度，取中位数；
      * 两者用同一个离散度定义 (max-min)/median，量纲一致；
      * 两个效应的样本单位不同（词 vs 批次），这一点在表里写明，
        所以结论只做定性表述，不报"倍数"作为量化结论。
    """
    REPEAT_MIN_BATCHES = 2

    tb = obs[obs["platform"] == "taobao"].copy()
    if tb.empty:
        return pd.DataFrame()

    # 只用被重复采样过的词（唯一能参与稳定性检验的词）
    word_batches = tb.groupby("keyword")["wave"].nunique()
    repeat_words = word_batches[word_batches >= REPEAT_MIN_BATCHES].index.tolist()
    rep = tb[tb["keyword"].isin(repeat_words)]

    # 时间效应：每个词跨批次的离散度
    time_disp, detail_time = [], []
    for kw, grp in rep.groupby("keyword"):
        per_wave = grp.groupby("wave")["price"].median().dropna()
        if len(per_wave) < REPEAT_MIN_BATCHES:
            continue
        med = float(per_wave.median())
        if med <= 0:
            continue
        disp = (float(per_wave.max()) - float(per_wave.min())) / med
        time_disp.append(disp)
        detail_time.append({
            "搜索词": kw, "批次数": len(per_wave),
            "最低批次中位": round(float(per_wave.min()), 2),
            "最高批次中位": round(float(per_wave.max()), 2),
            "跨批次离散度": round(disp, 4),
        })

    # 选词效应：每个批次内词间离散度（只用含 >=2 个重复词的批次）
    word_disp, detail_word = [], []
    for wave, grp in rep.groupby("wave"):
        per_kw = grp.groupby("keyword")["price"].median().dropna()
        if len(per_kw) < 2:
            continue
        med = float(per_kw.median())
        if med <= 0:
            continue
        disp = (float(per_kw.max()) - float(per_kw.min())) / med
        word_disp.append(disp)
        detail_word.append({
            "批次": wave, "重复词数": len(per_kw),
            "最低词中位": round(float(per_kw.min()), 2),
            "最高词中位": round(float(per_kw.max()), 2),
            "词间离散度": round(disp, 4),
        })

    if not time_disp or not word_disp:
        return pd.DataFrame()

    t_med, w_med = float(np.median(time_disp)), float(np.median(word_disp))
    rows = [
        {"效应": "采样时间效应",
         "定义": "同一搜索词跨批次价格中位的 (max-min)/median",
         "样本单位": "搜索词", "样本量n": len(time_disp),
         "离散度中位": round(t_med, 4),
         "离散度均值": round(float(np.mean(time_disp)), 4),
         "离散度最小": round(float(np.min(time_disp)), 4),
         "离散度最大": round(float(np.max(time_disp)), 4),
         "可比性说明": f"{len(time_disp)} 个重复词，每词 {min(r['批次数'] for r in detail_time)}–{max(r['批次数'] for r in detail_time)} 个批次"},
        {"效应": "关键词选择效应",
         "定义": "同一批次内各搜索词价格中位的 (max-min)/median",
         "样本单位": "采样批次", "样本量n": len(word_disp),
         "离散度中位": round(w_med, 4),
         "离散度均值": round(float(np.mean(word_disp)), 4),
         "离散度最小": round(float(np.min(word_disp)), 4),
         "离散度最大": round(float(np.max(word_disp)), 4),
         "可比性说明": "同一批内含 >=2 个重复词的批次"},
        {"效应": "两者之比（选词/选时）",
         "定义": "同一离散度定义下的中位数之比",
         "样本单位": "-", "样本量n": "-",
         "离散度中位": round(w_med / t_med, 2) if t_med > 0 else None,
         "离散度均值": None, "离散度最小": None, "离散度最大": None,
         "可比性说明": "【该倍数不可解释为「选词比选时重要」】样本单位不同（词 vs 批次），且采样时间因子的取值范围仅 64 分钟，测不到跨天差异；本行只作定性参考，不作量化结论"},
        {"效应": "不可解释的原因",
         "定义": "为什么这个倍数不能当结论用",
         "样本单位": "-", "样本量n": "-",
         "离散度中位": None, "离散度均值": None,
         "离散度最小": None, "离散度最大": None,
         "可比性说明": "① 两个效应的样本单位不同（词 vs 批次），比的是中位数之比而非同一实验设计下的处理效应；② 「采样时间」因子的取值范围被压缩到 64 分钟，衡量的是分钟级波动而非时点选择；③ 咖啡液一词在这 64 分钟内的批次中位范围为 11.36 至 15.06（漂移 0.3048），与「时间效应很小」自相矛盾；④ 因此本项目不下「选词比选时重要」的结论，跨天数据积累到多天多时点后重算再定"},
    ]
    df = pd.DataFrame(rows)
    df.attrs["detail_time"] = pd.DataFrame(detail_time)
    df.attrs["detail_word"] = pd.DataFrame(detail_word)
    return df


def _unit_cost_by_form(sku, platform):
    """单位成本按商品形态分层。

    即饮瓶罐装与浓缩小包装的每 100ml 成本不在一个量级，混算的中位数没有业务含义，
    所以这里分开报；每层样本量不足 30 的只作线索。
    """
    ins = sku[sku["in_scope"] == 1].copy()
    forms = ins.apply(lambda r: quality.product_form(
        r["title"], r.get("unit_name"), r.get("spec_value"), r.get("spec_unit")), axis=1)
    ins["product_form"] = forms
    rows = []
    for form in ["浓缩小包装", "即饮瓶罐装", "商用大包装", "未判定"]:
        s = ins[ins["product_form"] == form]
        if len(s) == 0:
            continue
        uc = s["price_per_100ml"].dropna()
        ug = s["price_per_100g"].dropna()
        med, lo, hi, n = bootstrap_median_ci(uc)
        gmed, glo, ghi, gn = bootstrap_median_ci(ug)
        rows.append({
            "平台": platform, "商品形态": form, "品类内商品数": len(s),
            "价格中位": round(float(s["price"].median()), 2) if s["price"].notna().any() else None,
            "每100ml可算样本": n,
            "每100ml中位": round(med, 3) if n else None,
            "每100ml_CI95下": round(lo, 2) if n else None,
            "每100ml_CI95上": round(hi, 2) if n else None,
            "每100g可算样本": gn,
            "每100g中位": round(gmed, 3) if gn else None,
            "每100g_CI95下": round(glo, 2) if gn else None,
            "每100g_CI95上": round(ghi, 2) if gn else None,
            "每100ml覆盖率%": round(n / len(s) * 100, 1),
        })
    return pd.DataFrame(rows)


def build_unit_cost_by_form(sku):
    """淘宝、京东和两平台合并逐一标明分母，禁止拿混合样本代替淘宝。"""
    return pd.concat([
        _unit_cost_by_form(sku[sku.platform == "taobao"], "淘宝"),
        _unit_cost_by_form(sku[sku.platform == "jd"], "京东"),
        _unit_cost_by_form(sku, "两平台合并"),
    ], ignore_index=True)


def build_scope_sensitivity(sku):
    """对两种扩展情景重算中位数。两者均不保证是总体上限或下限。"""
    ins = sku[sku["in_scope"] == 1].copy()
    tb = ins[ins["platform"] == "taobao"]
    missed, _flagged, _ins = audit_scope_boundary.build_candidates(sku)
    missed_tb = missed[missed["platform"] == "taobao"]
    labels_path = os.path.join(ROOT, "data", "manual", "scope_boundary_sample.csv")
    confirmed_keys = set()
    if os.path.exists(labels_path):
        lab = pd.read_csv(labels_path, encoding="utf-8-sig", dtype=str).fillna("")
        lab = lab[lab["kind"] == "漏检候选"]
        for _, r in lab.iterrows():
            if str(r["gt_in_scope"]).strip() == "1":
                confirmed_keys.add((str(r["platform"]), str(r["item_id"])))
    confirmed = missed_tb[[(str(a), str(b)) in confirmed_keys
                          for a, b in zip(missed_tb["platform"], missed_tb["item_id"])]]
    rows = []
    for label, extra in [("主口径：标题含咖啡液", tb),
                          ("并入全部漏检候选", pd.concat([tb, missed_tb], ignore_index=True)),
                          ("仅并入已标为属品类的漏检候选", pd.concat([tb, confirmed], ignore_index=True))]:
        uc = extra["price_per_100ml"].dropna()
        ug = extra["price_per_100g"].dropna()
        med, lo, hi, n = bootstrap_median_ci(uc)
        gmed, glo, ghi, gn = bootstrap_median_ci(ug)
        rows.append({
            "口径": label, "淘宝品类内商品数": len(extra),
            "价格中位": round(float(extra["price"].median()), 2),
            "每100ml可算样本": n, "每100ml中位": round(med, 2) if n else None,
            "每100ml_CI95下": round(lo, 2) if n else None,
            "每100ml_CI95上": round(hi, 2) if n else None,
            "每100g可算样本": gn, "每100g中位": round(gmed, 2) if gn else None,
            "每100ml覆盖率%": round(n / len(extra) * 100, 1),
        })
    return pd.DataFrame(rows)


def build_quality_summary(obs, sku):
    """各质量标记的命中规模汇总。"""
    rows = []
    for name, df, unit in [("观测级", obs, "条观测"), ("商品级", sku, "个商品")]:
        for flag, desc in [("suspect_price", "S1 跨批次价格变异>30%"),
                           ("suspect_unit_cost", "S2 同搜索词单位成本超P5/P95"),
                           ("suspect_ad_low", "S3 广告位且价格<同词P5"),
                           ("suspect_any", "任一信号命中"),
                           ("is_expiry", "标题含临期/清仓字样")]:
            if flag not in df.columns:
                continue
            n = int(df[flag].sum())
            rows.append({"层级": name, "标记": flag, "含义": desc,
                         "命中数": n, "总数": len(df),
                         "占比%": round(n / len(df) * 100, 2)})
    return pd.DataFrame(rows)


import config  # noqa: E402  数据截止时间切片


def main():
    os.makedirs(TAB, exist_ok=True)
    obs, sku, scope = load()
    # 按数据截止时间切片：跨天采集仍在进行，新数据不进本轮分析表
    obs = config.slice_by_cutoff(obs)
    sku = config.slice_by_cutoff(sku)
    sku_i = sku_level(obs)
    scope_i = sku_i.loc[sku_i["in_scope"].eq(1)].reset_index(drop=True)

    # 1) 敏感性对比
    sens = build_sensitivity(obs, scope_i)
    sens.to_csv(os.path.join(TAB, "mc_sensitivity.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    print("== 敏感性对比（剔除可疑样本前后）==")
    print(sens.to_string(index=False))

    # 2) 可疑样本清单
    susp = build_suspicious_list(obs)
    susp.to_csv(os.path.join(TAB, "mc_suspicious_samples.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    print("\n== 可疑样本：%d 条观测 ==" % len(susp))
    if len(susp):
        print(susp["命中信号"].value_counts().to_string())

    # 3) 质量标记汇总
    qsum = build_quality_summary(obs, sku_i)
    qsum.to_csv(os.path.join(TAB, "mc_quality_summary.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    print("\n== 质量标记汇总 ==")
    print(qsum.to_string(index=False))

    # 4) 临期 / 促销分层
    ep = build_expiry_promo(scope_i)
    ep.to_csv(os.path.join(TAB, "mc_expiry_promo.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    print("\n== 临期与促销分层 ==")
    print(ep.to_string(index=False))

    # 5) 官方 / 经销商分层
    od = build_official_dealer(scope_i)
    od.to_csv(os.path.join(TAB, "mc_official_dealer.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    print("\n== 官方与经销商分层 ==")
    print(od.to_string(index=False))

    # 6) bootstrap 置信区间
    bc = build_bootstrap_ci(scope_i)
    bc.to_csv(os.path.join(TAB, "mc_bootstrap_ci.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    print("\n== bootstrap 置信区间（商品层，%d 次重采样，种子 %d）==" % (BOOT_N, BOOT_SEED))
    print(bc.to_string(index=False))

    # 7) 同口径效应对比
    eff = build_fair_effects(obs)
    eff.to_csv(os.path.join(TAB, "mc_effect_fair.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    print("\n== 同口径效应对比 ==")
    print(eff.to_string(index=False))
    if "detail_time" in eff.attrs:
        eff.attrs["detail_time"].to_csv(os.path.join(TAB, "mc_effect_fair_by_keyword.csv"),
                                         index=False, encoding="utf-8-sig", lineterminator="\n")
        eff.attrs["detail_word"].to_csv(os.path.join(TAB, "mc_effect_fair_by_wave.csv"),
                                        index=False, encoding="utf-8-sig", lineterminator="\n")

    # 7) 单位成本按商品形态分层
    uf = build_unit_cost_by_form(scope_i)
    uf.to_csv(os.path.join(TAB, "mc_unit_cost_by_form.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    print("\n== 单位成本按商品形态分层 ==")
    print(uf.to_string(index=False))

    # 8) 品类边界的扩展口径敏感性
    ss = build_scope_sensitivity(sku)
    ss.to_csv(os.path.join(TAB, "mc_scope_boundary_sensitivity.csv"), index=False,
              encoding="utf-8-sig", lineterminator="\n")
    print("\n== 品类边界扩展口径敏感性（淘宝）==")
    print(ss.to_string(index=False))

    print("\n结果已写入 output/tables/")


if __name__ == "__main__":
    main()