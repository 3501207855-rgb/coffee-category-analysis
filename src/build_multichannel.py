# -*- coding: utf-8 -*-
"""阶段二数据建库：跨平台（淘宝 + 京东）多时段采集数据的清洗与字段解析。

输入：data/raw_mc/*.csv
      统一 10 列：platform,keyword,page,collected_at,title,price,sales,shop,item_id,is_ad
输出：data/processed/mc_obs.csv      观测级：每条采集记录一行（保留重复观测，用于时段稳定性）
      data/processed/mc_sku.csv      商品级：按 (platform,item_id) 去重
      data/processed/mc_inscope.csv  商品级 + 品类内（标题含"咖啡液"），阶段二主分析口径

口径纪律（与阶段一 src/analyze.py 完全一致，解析函数直接复用，不另写一套）：
- 品牌分层：品牌 / 长尾店铺 / 未识别，规则见 analyze.parse_brand。
- 规格与单位成本：只由"整件量"推出；容量口径与重量口径严格分开；
  不做 1kg 咖啡液 ≈ 1L 的密度假设。
- 销量下界：两平台文案不同，分别解析，但都只是下界，不是真实成交件数。
- 时段 slot = 采集日期 + 小时；用于检验"结论是不是只是某个时刻的快照"。
"""
import glob
import os
import sys

import pandas as pd

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SRC_DIR)
import analyze  # noqa: E402  阶段一解析口径复用
import quality  # noqa: E402  样本质量标记与分层口径

ROOT = os.path.dirname(SRC_DIR)
RAW_MC = os.path.join(ROOT, "data", "raw_mc")
OUT = os.path.join(ROOT, "data", "processed")

MC_COLUMNS = ["platform", "keyword", "page", "collected_at", "title", "price",
              "sales", "shop", "item_id", "is_ad"]

# 相邻采样批次间隔超过该分钟数即视为不同时段
SLOT_GAP_MIN = 15


import config  # noqa: E402  数据截止时间切片


def parse_sales_mc(text, platform):
    """两平台销量文案 -> 下界数值；解析不出按缺失处理。

    淘宝 "1000+人付款" / "10万+人付款"；京东 "20万+" / "已售100万+"。
    """
    t = str(text).strip()
    if not t:
        return None
    t = t.replace("人付款", "").replace("已售", "").replace("+", "").replace("件", "").strip()
    mult = 1
    for suffix, m in (("万", 10000), ("亿", 100000000)):
        if t.endswith(suffix):
            mult = m
            t = t[:-1]
            break
    try:
        return int(float(t) * mult)
    except ValueError:
        return None


def load_batch_manifest():
    """读取 data/raw_mc/_batches.csv —— 哪些原始文件计入统计的唯一事实来源。

    清单缺失时直接报错：没有清单就无法判断某个批次是不是冒烟测试，
    而这会让时段聚类和全部统计口径失去可复核性。
    """
    mpath = os.path.join(RAW_MC, "_batches.csv")
    if not os.path.exists(mpath):
        raise SystemExit("缺少 data/raw_mc/_batches.csv：批次清单是统计口径的唯一事实来源")
    m = pd.read_csv(mpath, dtype=str, keep_default_na=False).fillna("")
    if "file" not in m.columns or "include" not in m.columns:
        raise SystemExit("_batches.csv 至少需要 file 与 include 两列")
    return m


def load_mc_raw():
    """按批次清单读取原始数据。只计入 include=1 的文件。

    原始文件一律不改写、不删除；被排除的文件仍在磁盘上，只是不进统计。
    """
    manifest = load_batch_manifest()
    # registered：所有登记过的文件；included：其中计入统计的。
    # 两者必须分开：被排除的文件同样是"已登记"，只是不计入。
    registered = {r["file"]: r for r in manifest.to_dict("records")}
    included = {k: v for k, v in registered.items() if v["include"] == "1"}
    frames = []
    for path in sorted(glob.glob(os.path.join(RAW_MC, "*.csv"))):
        name = os.path.basename(path)
        if name == "_batches.csv":
            continue
        if name not in registered:
            raise SystemExit("原始文件 %s 未登记在 _batches.csv，无法确定它是否计入统计" % name)
        if name not in included:
            continue
        df = pd.read_csv(path, dtype=str, keep_default_na=False).fillna("")
        for col in MC_COLUMNS:
            if col not in df.columns:
                df[col] = ""
        df = df[MC_COLUMNS]
        df["source_file"] = name
        df["batch_kind"] = registered[name].get("kind", "")
        frames.append(df)
    if not frames:
        raise SystemExit("批次清单里没有任何 include=1 的文件")
    return pd.concat(frames, ignore_index=True)


def enrich(df):
    """加平台无关的派生字段（复用阶段一解析口径）。"""
    out = df.copy()
    out["price"] = pd.to_numeric(out["price"], errors="coerce")
    out["sales_min"] = [parse_sales_mc(s, p) for s, p in zip(out["sales"], out["platform"])]
    # 销量文案分两种，必须分开：「N+人付款」是成交侧信号，「N+人看过」是曝光侧信号。
    detail = [quality.parse_sales_detail(s) for s in out["sales"]]
    out["sales_kind"] = [d[0] for d in detail]
    out["pay_min"] = [d[1] if d[0] == "付款" else None for d in detail]
    out["pay_censored"] = [d[2] if d[0] == "付款" else None for d in detail]
    out["view_min"] = [d[1] if d[0] == "看过" else None for d in detail]
    parsed = [analyze.parse_brand(t, s) for t, s in zip(out["title"], out["shop"])]
    out["brand"] = [p[0] for p in parsed]
    out["brand_source"] = [p[1] for p in parsed]
    out["shop_brand"] = [p[2] if p[2] else "" for p in parsed]
    spec = out["title"].map(analyze.parse_spec).apply(pd.Series)
    out = pd.concat([out, spec], axis=1)
    out["price_band"] = out["price"].map(analyze.price_band)
    out["in_scope"] = out["title"].str.contains("咖啡液", na=False).astype(int)
    out["is_b2b"] = out["title"].apply(lambda t: int(any(k in str(t) for k in analyze.B2B_WORDS)))
    out["is_bigsize"] = out["title"].apply(lambda t: int(any(k in str(t) for k in analyze.BIGSIZE_WORDS)))
    # 旧字段 is_promo 把"广告位"和"店铺促销标签"混为一谈，语义含混。
    # 保留它以兼容已有产物，但改名 is_ad_or_promo_shop 明确其含义；
    # 真正用于分层的 promo_state 见 quality.mark_promo（三态：是/否/未判定）。
    promo_flag = out["shop"].map(lambda s: any(k in str(s) for k in analyze.AD_LABELS))
    out["is_ad_or_promo_shop"] = ((out["is_ad"] == "1") | promo_flag).astype(int)
    out["is_promo"] = out["is_ad_or_promo_shop"]
    out["shop_clean"] = out["shop"].map(lambda s: analyze.clean_shop(s)[0])
    out["brand_tier"] = "未识别"
    out.loc[out["brand"] != "未识别", "brand_tier"] = "品牌"
    out.loc[(out["brand"] == "未识别") & (out["shop_brand"] != ""), "brand_tier"] = "长尾店铺"
    out["price_per_100ml"] = (out["price"] / out["total_ml"] * 100).round(2)
    out["price_per_100g"] = (out["price"] / out["total_g"] * 100).round(2)
    out["price_per_kg"] = (out["price"] / out["total_g"] * 1000).round(2)
    out["price_per_100ml_unit"] = (out["price"] / out["unit_ml"] * 100).round(2)
    ts = pd.to_datetime(out["collected_at"], errors="coerce")
    out["day"] = ts.dt.strftime("%Y-%m-%d")
    out["hour"] = ts.dt.hour
    out["slot"] = ts.dt.strftime("%Y-%m-%d %H时")
    out["ts"] = ts
    out["wave"] = out["source_file"]
    return out


def assign_slots(obs):
    """采样批次聚类成时段。

    一个原始文件 = 一个采样批次（一次观测）；
    相邻批次间隔超过 SLOT_GAP_MIN 分钟即视为不同时段（同一轮连续采集算一个时段）。
    建库与 README 校验脚本共用这一份实现，保证口径一致。
    """
    wave_start = obs.groupby("wave")["ts"].min().sort_values()
    wave_end = obs.groupby("wave")["ts"].max()
    slot_of, prev, sid = {}, None, 0
    for wave, t in wave_start.items():
        if prev is None or (t - prev).total_seconds() > SLOT_GAP_MIN * 60:
            sid += 1
        slot_of[wave] = sid
        prev = t
    out = obs.copy()
    out["slot_id"] = out["wave"].map(slot_of)
    slot_label, slot_lo, slot_hi = {}, {}, {}
    for wave, i in slot_of.items():
        slot_label[i] = "S%d" % i
        lo, hi = wave_start[wave], wave_end[wave]
        slot_lo[i] = min(slot_lo.get(i, lo), lo)
        slot_hi[i] = max(slot_hi.get(i, hi), hi)
    out["slot_name"] = out["slot_id"].map(slot_label)
    out["slot_span"] = out["slot_id"].map(
        lambda i: "%s~%s" % (slot_lo[i].strftime("%m-%d %H:%M"), slot_hi[i].strftime("%H:%M")))
    return out


def build_sku_scope(obs):
    """由观测级表生成商品级表与品类内商品级表。

    口径（唯一）：行身份取「最早一次观测」（显式排序，否则"首次"取决于批次清单登记顺序）；
    价格类字段取「同一商品各次观测的中位数」。
    为什么价格类要用中位数：最早的观测可能缺价格或规格，取 first 会把后面有效的值一起丢掉；
    而且 pandas 的 agg("first") 会跳过空值、drop_duplicates(keep="first") 不会，
    两条路径会给出不同的商品级价格（曾导致 README 表格里同时出现 20.1 与 20.30）。
    analyze_quality.sku_level() 必须用同一条规则。

    抽成独立函数的原因：留一法稳健性检查（src/analyze_h7_robustness.py）需要在
    「去掉某个批次」之后重新聚合商品层。只在成品表上删行是错的——商品的价格中位数、
    最早一次观测的身份、关键词归属都会因为少一个批次而改变，
    所以每一折都必须从观测级表重新聚合。
    """
    sku = (obs.sort_values("collected_at")
              .drop_duplicates(subset=["platform", "item_id"], keep="first")
              .reset_index(drop=True))
    num_cols = [c for c in ["price", "price_per_100ml", "price_per_100g",
                            "total_ml", "total_g", "spec_value"] if c in obs.columns]
    med = obs.groupby(["platform", "item_id"])[num_cols].median().reset_index()
    med = med.rename(columns={c: c + "_med" for c in num_cols})
    sku = sku.merge(med, on=["platform", "item_id"], how="left")
    for c in num_cols:
        sku[c] = sku[c + "_med"]
    sku = sku.drop(columns=[c + "_med" for c in num_cols])
    kw_hit = (obs.groupby(["platform", "item_id"])["keyword"].nunique()
              .rename("keyword_hits").reset_index())
    sku = sku.merge(kw_hit, on=["platform", "item_id"], how="left")

    # 逐商品的质量标记汇总：任一观测命中即为该商品可疑。
    sus = obs.groupby(["platform", "item_id"])[
        ["suspect_price", "suspect_unit_cost", "suspect_ad_low", "suspect_any",
         "is_expiry"]
    ].max().reset_index()
    sus.columns = ["platform", "item_id", "suspect_price", "suspect_unit_cost",
                    "suspect_ad_low", "suspect_any", "is_expiry"]
    sku = sku.merge(sus, on=["platform", "item_id"], how="left")
    scope = sku[sku["in_scope"] == 1].copy().reset_index(drop=True)
    return sku, scope


def main():
    os.makedirs(OUT, exist_ok=True)
    raw = load_mc_raw()
    obs = enrich(raw)

    # 质量标记需要跨批次信息（价格变异），所以在聚类之后、落盘之前打。
    # 先按「数据截止时间」切片，再算质量标记与时段聚类，最后才落盘：
    # 否则 mc_obs.csv 会含截止后的行，而 mc_sku / mc_inscope 不含，
    # 观测表与商品表口径分裂，slot_id 编号也可能对不上（口径见 src/config.py）。
    obs = config.slice_by_cutoff(obs)
    obs = quality.flag_quality(obs)
    obs = assign_slots(obs)
    obs.to_csv(os.path.join(OUT, "mc_obs.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")

    sku, scope = build_sku_scope(obs)
    sku.to_csv(os.path.join(OUT, "mc_sku.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    scope.to_csv(os.path.join(OUT, "mc_inscope.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")

    print("观测行数:", len(obs), "| 商品级:", len(sku), "| 品类内:", len(scope))
    print("-- 观测按平台 --")
    print(obs.groupby("platform").size().to_string())
    print("-- 品类内按平台 --")
    print(scope.groupby("platform").size().to_string())
    print("-- 观测按时段 --")
    print(obs["slot"].value_counts().sort_index().to_string())
    print("-- 品类内品牌分层 --")
    print(scope.groupby(["platform", "brand_tier"]).size().to_string())


if __name__ == "__main__":
    main()
