# -*- coding: utf-8 -*-
"""阶段二分析：跨平台对比 + 多时段稳定性 + 单位成本加厚。

输入：data/processed/mc_inscope.csv（商品级，品类内）
      data/processed/mc_obs.csv（观测级，用于时段稳定性）
输出：output/tables/mc_*.csv
      output/figures/05_platform_price_compare.png
      output/figures/06_slot_stability.png
      output/figures/07_platform_brand_spec.png

方法要点
- 跨平台比较一律用"同关键词"配对（matched keyword）：
  先算每个 (平台, 关键词) 的价格中位数，再取两平台同一关键词的中位数之比，
  最后对两平台都有的关键词取中位数。这样比较的是同一条搜索词下的供给，
  避免两平台关键词结构不同造成的伪差异。
- 时段稳定性用"同一关键词在不同时段的重复观测"：
  若某关键词在 >=2 个时段都有观测，比较它的价格中位数变动幅度。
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
MIN_N = 5            # 低于此样本量的分组只报数不报中位
MIN_N_PREMIUM = 8    # 主张溢价复检的最小样本门槛（与阶段一一致）

# 主张词：直接复用阶段一的分类口径，复检阶段一结论在另一平台是否成立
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


def main():
    os.makedirs(TAB_DIR, exist_ok=True)
    os.makedirs(FIG_DIR, exist_ok=True)

    sku = pd.read_csv(SKU_CSV, dtype=str, encoding="utf-8-sig")
    obs = pd.read_csv(OBS_CSV, dtype=str, encoding="utf-8-sig")
    for d in (sku, obs):
        for c in ["price", "sales_min", "price_per_100ml", "price_per_100g",
                  "price_per_kg", "total_ml", "total_g", "is_promo", "is_ad",
                  "is_b2b", "in_scope", "keyword_hits"]:
            if c in d.columns:
                d[c] = pd.to_numeric(d[c], errors="coerce")
        d["title"] = d["title"].fillna("")

    platforms = [p for p in ["taobao", "jd"] if p in set(sku["platform"])]

    print("=" * 72)
    print("阶段二 · 跨平台与多时段分析")
    print("=" * 72)
    print(f"品类内商品级样本 {len(sku)}（{', '.join(label(p) for p in platforms)}）；"
          f"观测级样本 {len(obs)}；时段数 {obs['slot'].nunique()}")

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
    common = common[(cnt.loc[common.index, "taobao"] >= 3) & (cnt.loc[common.index, "jd"] >= 3)] \
        if set(["taobao", "jd"]).issubset(piv.columns) else common.iloc[0:0]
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
        print(f"— 同关键词配对可比的价格差（两平台都出现的 {len(matched)} 个关键词，"
              f"每边 SKU>=3）—")
        print(matched.to_string(index=False))
        print(f"   京东/淘宝 价格中位比的中位数 = {ratio_med}（同一条搜索词下的供给结构对比）")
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
    sp_df = pd.DataFrame(sp_rows)
    save_csv(sp_df, "mc_platform_spec.csv")

    uc_rows = []
    for p in platforms:
        sub = sku[sku["platform"] == p]
        for label_, col, unit in (("每100ml", "price_per_100ml", "元/100ml"),
                                  ("每100g", "price_per_100g", "元/100g")):
            v = sub[sub[col].notna()][col]
            uc_rows.append({
                "平台": label(p), "口径": label_, "可算样本": len(v),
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
        rows_b = [{"平台": label(p), "品牌": b, "SKU数": int(c),
                   "占比": round(c / len(sub), 3)}
                  for b, c in bc.head(12).items()]
        save_csv(pd.DataFrame(rows_b), f"mc_brand_top_{p}.csv")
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

    # ---------------- 6. 时段稳定性 ----------------
    obs["price"] = pd.to_numeric(obs["price"], errors="coerce")
    obs["sales_min"] = pd.to_numeric(obs["sales_min"], errors="coerce")
    obs["price_per_100ml"] = pd.to_numeric(obs["price_per_100ml"], errors="coerce")
    slot_rows = []
    for slot, sub in obs.groupby("slot"):
        scope = sub[sub["in_scope"] == 1]
        slot_rows.append({
            "时段": slot,
            "平台数": sub["platform"].nunique(),
            "观测数": len(sub),
            "品类内观测数": len(scope),
            "关键词数": sub["keyword"].nunique(),
            "价格中位": round(scope["price"].median(), 2) if scope["price"].notna().any() else None,
            "销量下界中位": scope["sales_min"].median(),
            "每100ml中位": round(scope["price_per_100ml"].median(), 2)
            if scope["price_per_100ml"].notna().any() else None,
        })
    slot_df = pd.DataFrame(slot_rows).sort_values("时段")
    save_csv(slot_df, "mc_slot_metrics.csv")
    print()
    print("— 时段指标 —")
    print(slot_df.to_string(index=False) if len(slot_df) else "   无")

    stab_rows = []
    for metric in ["品类内观测数", "关键词数", "价格中位", "销量下界中位", "每100ml中位"]:
        if metric not in slot_df.columns:
            continue
        v = pd.to_numeric(slot_df[metric], errors="coerce").dropna()
        if len(v) == 0:
            continue
        mean = v.mean()
        stab_rows.append({
            "指标": metric, "时段数": len(v),
            "均值": round(mean, 3), "标准差": round(v.std(ddof=0), 4),
            "变异系数CV": round(v.std(ddof=0) / mean, 4) if mean else None,
            "最小": v.min(), "最大": v.max(), "极差": round(v.max() - v.min(), 3),
            "相对极差": round((v.max() - v.min()) / mean, 4) if mean else None,
        })
    stab = pd.DataFrame(stab_rows)
    save_csv(stab, "mc_slot_stability.csv")
    print()
    print("— 时段稳定性（CV = 标准差/均值）—")
    print(stab.to_string(index=False) if len(stab) else "   样本不足")

    # 同关键词跨时段的重复观测
    rep = []
    kw_slot = obs[obs["in_scope"] == 1].groupby(["keyword", "slot"])["price"].median().reset_index()
    for kw, sub in kw_slot.groupby("keyword"):
        if sub["slot"].nunique() >= 2:
            v = sub["price"].dropna()
            rep.append({
                "关键词": kw, "时段数": sub["slot"].nunique(),
                "价格中位最低": v.min(), "价格中位最高": v.max(),
                "相对波动": round((v.max() - v.min()) / v.min(), 4) if v.min() else None,
            })
    rep_df = pd.DataFrame(rep)
    save_csv(rep_df, "mc_slot_repeat_keywords.csv")
    print()
    print("— 同关键词跨时段重复观测 —")
    print(rep_df.to_string(index=False) if len(rep_df) else
          "   暂无同一关键词在 2 个以上时段的重复观测（时段稳定性暂不可检验）")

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
    claims = pd.DataFrame(claim_rows)
    save_csv(claims, "mc_claim_by_platform.csv")

    # ---------------- 8. 图 ----------------
    if len(platforms) >= 1:
        fig, axes = plt.subplots(2, 2, figsize=(15, 10))
        colors = {"taobao": "#c96f3f", "jd": "#2f6f6b"}
        for p in platforms:
            sub = sku[(sku["platform"] == p) & sku["price"].notna()]
            axes[0][0].hist(sub["price"], bins=25, alpha=0.55, label=label(p),
                             color=colors.get(p))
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
        ax1 = axes[0]
        ax1.plot(slot_df["时段"], slot_df["品类内观测数"], marker="o", color="#2f6f6b",
                 label="品类内观测数")
        ax1.set_ylabel("观测数")
        ax2 = axes[1]
        if slot_df["价格中位"].notna().any():
            ax2.plot(slot_df["时段"], slot_df["价格中位"], marker="o", color="#c96f3f",
                     label="价格中位")
        if slot_df["每100ml中位"].notna().any():
            ax2.plot(slot_df["时段"], slot_df["每100ml中位"], marker="s", color="#4a7ba7",
                     label="每100ml中位")
        ax2.set_ylabel("数值")
        ax2.legend()
        for ax in axes:
            ax.tick_params(axis="x", rotation=25)
        axes[0].set_title("各时段品类内观测数")
        axes[1].set_title("各时段价格与单位成本中位数")
        plt.tight_layout()
        plt.savefig(os.path.join(FIG_DIR, "06_slot_stability.png"), dpi=140)
        plt.close()

    if len(platforms) >= 1:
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
                        color=[colors.get(q, "#999") for q in conc["平台"]],
                        label="CR3")
            axes[1].bar([a + 0.2 for a in x], conc["CR5"], width=0.4,
                        color=[colors.get(q, "#999") for q in conc["平台"]],
                        alpha=0.55, label="CR5")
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
