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
  比较该关键词在各时段的价格中位数漂移；跨时段比较一律限定在同一平台内。
- 另外量化"关键词选择效应"与"时间漂移效应"的量级对比：
  前者是同一时段内不同搜索词之间的价格离散度，后者是同一搜索词跨时段的价格漂移。
  这决定了做品类分析时哪个选择更影响结论。
- 所有比例型结论都标注为"该关键词下的供给结构"，不是市场份额。
"""
import os

import pandas as pd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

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


def main():
    os.makedirs(TAB_DIR, exist_ok=True)
    os.makedirs(FIG_DIR, exist_ok=True)

    sku = pd.read_csv(SKU_CSV, dtype=str, encoding="utf-8-sig")
    obs = pd.read_csv(OBS_CSV, dtype=str, encoding="utf-8-sig")
    for d in (sku, obs):
        for c in ["price", "sales_min", "price_per_100ml", "price_per_100g",
                  "price_per_kg", "total_ml", "total_g", "is_promo", "is_ad",
                  "is_b2b", "in_scope", "keyword_hits", "slot_id", "hour"]:
            if c in d.columns:
                d[c] = pd.to_numeric(d[c], errors="coerce")
        d["title"] = d["title"].fillna("")

    platforms = [p for p in ["taobao", "jd"] if p in set(sku["platform"])]

    print("=" * 74)
    print("阶段二 · 跨平台与多时段分析")
    print("=" * 74)
    print(f"品类内商品级样本 {len(sku)}（{', '.join(label(p) for p in platforms)}）；"
          f"观测级样本 {len(obs)}；采样批次 {obs['wave'].nunique()}；时段 {obs['slot_id'].nunique()}")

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
            "覆盖关键词数": sub["keyword"].nunique(),
            "价格中位": round(sub["price"].median(), 2) if sub["price"].notna().any() else None,
            "价格均值": round(sub["price"].mean(), 2) if sub["price"].notna().any() else None,
            "价格下界": sub["price"].min(),
            "价格上界": sub["price"].max(),
            "销量下界中位": sub["sales_min"].median(),
            "推广位占比": round((sub["is_promo"] == 1).mean(), 3),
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
    kw_med = (sku[sku["price"].notna()]
              .groupby(["platform", "keyword"])
              .agg(sku=("price", "size"), 价格中位=("price", "median"))
              .reset_index())
    piv = kw_med.pivot(index="keyword", columns="platform", values="价格中位")
    cnt = kw_med.pivot(index="keyword", columns="platform", values="sku")
    common = piv.dropna()
    if set(["taobao", "jd"]).issubset(piv.columns):
        common = common[(cnt.loc[common.index, "taobao"] >= 3) & (cnt.loc[common.index, "jd"] >= 3)]
    match_rows = []
    for kw, row in common.iterrows():
        match_rows.append({
            "关键词": kw,
            "淘宝价格中位": row["taobao"],
            "京东价格中位": row["jd"],
            "京东/淘宝": round(row["jd"] / row["taobao"], 3),
            "淘宝SKU": int(cnt.loc[kw, "taobao"]),
            "京东SKU": int(cnt.loc[kw, "jd"]),
        })
    matched = pd.DataFrame(match_rows)
    if len(matched):
        matched = matched.sort_values("京东/淘宝", ascending=False)
        save_csv(matched, "mc_matched_keyword_price.csv")
        ratio_med = matched["京东/淘宝"].median()
        print()
        print(f"— 同关键词配对可比的价格差（两平台都出现的 {len(matched)} 个关键词，每边 SKU>=3）—")
        print(matched.to_string(index=False))
        print(f"   京东/淘宝 价格中位比的中位数 = {ratio_med}")
    else:
        ratio_med = None
        print()
        print("— 同关键词配对：两平台暂未出现足够的共同关键词，暂不可比 —")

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
        vc = sub["unit_name"].value_counts()
        for u, c in vc.items():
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
    kc = (sku.groupby(["platform", "keyword"])
          .agg(SKU数=("price", "size"), 价格中位=("price", "median"),
               销量下界中位=("sales_min", "median")).round(2).reset_index())
    kc["平台"] = kc["platform"].map(label)
    kc = kc[["平台", "platform", "keyword", "SKU数", "价格中位", "销量下界中位"]]
    save_csv(kc, "mc_keyword_coverage.csv")

    # ---------------- 6. 多时段稳定性 ----------------
    # 关键口径：漂移必须在"采样批次"（一个文件 = 一次观测）粒度上算。
    # 若先把多个批次聚成一个时段再比中位数，两个批次一高一低会互相抵消，
    # 把真实波动抹平（实测：同一关键词 13 分钟内中位数差 23%，
    # 聚成时段后差 0%）。因此：批次用于算漂移，时段用于描述采集窗口。
    obs["ts"] = pd.to_datetime(obs["ts"], errors="coerce")

    wave_info = (obs.groupby("wave")
                 .agg(slot_name=("slot_name", "first"), slot_span=("slot_span", "first"),
                      platform=("platform", "first"), start=("ts", "min"), end=("ts", "max"),
                      obs=("price", "size"), kws=("keyword", "nunique"))
                 .reset_index().sort_values("start"))
    wave_info["start_s"] = wave_info["start"].dt.strftime("%Y-%m-%d %H:%M:%S")
    wave_info["end_s"] = wave_info["end"].dt.strftime("%Y-%m-%d %H:%M:%S")
    wave_info["gap_min"] = (wave_info["start"].diff().dt.total_seconds() / 60).round(1)
    wave_info["in_scope_obs"] = wave_info["wave"].map(
        lambda w: int(((obs["wave"] == w) & (obs["in_scope"] == 1)).sum()))
    wave_out = wave_info[["wave", "slot_name", "slot_span", "platform", "start_s", "end_s",
                           "gap_min", "obs", "in_scope_obs", "kws"]].copy()
    wave_out.columns = ["采样批次", "时段", "时段区间", "平台", "开始", "结束",
                        "距上一批次分钟", "观测数", "品类内观测数", "关键词数"]
    save_csv(wave_out, "mc_wave_metrics.csv")
    print()
    print("— 采样批次（一个文件 = 一次观测）—")
    print(wave_out.to_string(index=False))

    # 时段汇总（描述采集窗口；不用于算漂移）
    slot_info = (obs.groupby("slot_id")
                 .agg(slot_name=("slot_name", "first"), slot_span=("slot_span", "first"),
                      start=("ts", "min"), end=("ts", "max"), obs=("price", "size"),
                      kws=("keyword", "nunique"), plats=("platform", "nunique"))
                 .reset_index().sort_values("slot_id"))
    slot_info["start_s"] = slot_info["start"].dt.strftime("%Y-%m-%d %H:%M")
    slot_info["end_s"] = slot_info["end"].dt.strftime("%Y-%m-%d %H:%M")
    slot_info["minutes"] = ((slot_info["end"] - slot_info["start"]).dt.total_seconds() / 60).round(0)
    common_kw = None
    for sid, sub in obs.groupby("slot_id"):
        kws = set(sub["keyword"].unique())
        common_kw = kws if common_kw is None else (common_kw & kws)
    common_kw = sorted(common_kw) if common_kw else []
    slot_rows = []
    for _, r in slot_info.iterrows():
        sid = r["slot_id"]
        sub = obs[obs["slot_id"] == sid]
        scope = sub[sub["in_scope"] == 1]
        cm = scope[scope["keyword"].isin(common_kw)]
        slot_rows.append({
            "时段ID": int(sid), "时段": r["slot_name"], "区间": r["slot_span"],
            "开始": r["start_s"], "结束": r["end_s"], "时长分钟": r["minutes"],
            "观测数": len(sub), "品类内观测数": len(scope),
            "关键词数": int(r["kws"]), "平台数": int(r["plats"]),
            "价格中位_全量": round(scope["price"].median(), 2) if scope["price"].notna().any() else None,
            "可比关键词数": int(cm["keyword"].nunique()),
            "价格中位_可比口径": round(cm["price"].median(), 2) if cm["price"].notna().any() else None,
        })
    slot_df = pd.DataFrame(slot_rows)
    save_csv(slot_df, "mc_slot_metrics.csv")
    print()
    print(f"— 采集时段（可比口径 = 所有时段都出现过的 {len(common_kw)} 个关键词）—")
    print(slot_df.to_string(index=False))

    # 6.1 同一关键词跨采样批次的价格漂移（同平台内比较）
    scope_obs = obs[obs["in_scope"] == 1]
    wmap = wave_out.set_index("采样批次")
    wtime = wave_info.set_index("wave")["start"]
    drift_rows = []
    for (plat, kw), sub in scope_obs.groupby(["platform", "keyword"]):
        per = sub.groupby("wave")["price"].median().dropna()
        if len(per) >= 2:
            drift_rows.append({
                "平台": label(plat), "关键词": kw, "观测批次数": int(len(per)),
                "价格中位最低": round(per.min(), 2), "价格中位最高": round(per.max(), 2),
                "相对漂移": round((per.max() - per.min()) / per.min(), 4) if per.min() else None,
                "首批与末批间隔分钟": round(
                    (wtime[per.index[-1]] - wtime[per.index[0]]).total_seconds() / 60, 1),
                "各批次中位": " | ".join(
                    "%s %s:%.2f" % (wmap.loc[w, "开始"][11:16], w.replace("mc_taobao_", "").replace("mc_jd_", ""), v)
                    for w, v in per.items()),
            })
    drift = pd.DataFrame(drift_rows)
    if len(drift):
        drift = drift.sort_values("相对漂移", ascending=False)
    save_csv(drift, "mc_slot_repeat_keywords.csv")

    print()
    print("— 同一关键词跨采样批次的价格漂移（同平台内）—")
    print(drift.to_string(index=False) if len(drift) else "   暂无可跨批次比较的重复观测")

    med_drift = round(drift["相对漂移"].median(), 4) if len(drift) else None
    max_drift = round(drift["相对漂移"].max(), 4) if len(drift) else None
    stable_share = round((drift["相对漂移"] <= 0.05).mean(), 3) if len(drift) else None
    if med_drift is not None:
        print(f"   关键词数 {len(drift)}｜中位漂移 {med_drift * 100:.1f}%｜最大漂移 {max_drift * 100:.1f}%｜"
              f"漂移<=5% 的关键词占比 {stable_share}")

    # 6.2 关键词选择效应：同一批次内，不同搜索词之间的价格离散度
    sel_rows = []
    for w, sub in scope_obs.groupby("wave"):
        kwmed = sub.groupby("keyword")["price"].median()
        if len(kwmed) < 5:
            continue
        sel_rows.append({
            "采样批次": w,
            "开始": str(wmap.loc[w, "开始"]),
            "关键词数": len(kwmed),
            "关键词价格中位中位": round(kwmed.median(), 2),
            "关键词价格中位极差": round(kwmed.max() - kwmed.min(), 2),
            "关键词选择效应": rel_disp(kwmed),
        })
    sel = pd.DataFrame(sel_rows)
    save_csv(sel, "mc_keyword_selection_effect.csv")
    print()
    print("— 关键词选择效应（同一批次内，不同搜索词之间的价格离散度）—")
    print(sel.to_string(index=False) if len(sel) else "   样本不足")

    # 6.3 两种效应量级对比
    effect_rows = []
    sel_med = round(sel["关键词选择效应"].median(), 4) if len(sel) else None
    if sel_med is not None:
        effect_rows.append({"效应": "关键词选择", "度量": "同批次内各搜索词价格中位的 (max-min)/median",
                             "值": sel_med})
    if med_drift is not None:
        effect_rows.append({"效应": "采样时间", "度量": "同搜索词跨批次价格中位漂移 (max-min)/min 的中位数",
                             "值": med_drift})
    if sel_med is not None and med_drift:
        effect_rows.append({"效应": "倍数（关键词选择 / 采样时间）", "度量": "前者 / 后者",
                             "值": round(sel_med / med_drift, 2)})
    effect = pd.DataFrame(effect_rows)
    save_csv(effect, "mc_effect_comparison.csv")
    print()
    print("— 关键词选择效应 vs 采样时间效应 —")
    print(effect.to_string(index=False))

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
    colors = {"taobao": "#c96f3f", "jd": "#2f6f6b"}
    if platforms:
        fig, axes = plt.subplots(2, 2, figsize=(15, 10))
        for p in platforms:
            sub = sku[(sku["platform"] == p) & sku["price"].notna()]
            axes[0][0].hist(sub["price"], bins=25, alpha=0.55, label=label(p), color=colors.get(p))
        axes[0][0].set_title("价格分布（元，品类内）")
        axes[0][0].set_xlabel("实付价")
        axes[0][0].legend()

        if len(pb):
            pivpb = pb.pivot(index="价格带", columns="平台", values="占比").reindex(PRICE_BANDS)
            pivpb.plot(kind="bar", stacked=True, ax=axes[0][1], colormap="YlOrBr")
            axes[0][1].set_title("价格带结构（占比）")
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
        fig, axes = plt.subplots(1, 2, figsize=(15, 5.5))
        comp = slot_df[slot_df["价格中位_可比口径"].notna()]
        axes[0].plot(comp["时段"], comp["价格中位_可比口径"], marker="o", color="#2f6f6b",
                     label="价格中位（可比口径）")
        axes[0].plot(slot_df["时段"], slot_df["价格中位_全量"], marker="s", color="#b9b9b9",
                     ls="--", label="价格中位（全量口径）")
        axes[0].set_ylabel("元")
        axes[0].legend(fontsize=8)
        axes[0].set_title("各采样时段的价格中位")
        if len(drift):
            d = drift.sort_values("相对漂移")
            axes[1].barh(d["关键词"], d["相对漂移"] * 100,
                         color=["#c96f3f" if v > 0.05 else "#2f6f6b" for v in d["相对漂移"]])
            axes[1].axvline(5, color="black", ls=":", lw=1)
            axes[1].set_xlabel("跨时段价格中位漂移 %")
            axes[1].set_title("同一关键词跨时段漂移（>5% 标红）")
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
