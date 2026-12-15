"""样本质量标记与分层口径。

本模块提供三类互相独立的标记，用于识别"搜索结果页展示信息不可靠"的样本：

  S1 价格不稳定     同一商品（平台+商品ID）在不同采样批次间价格变异超过阈值。
                    列表页标价若来自多规格商品的最低价，切换展示规格时价格会跳变，
                    因此该商品的价格不应直接用于结论。
  S2 单位成本离群   同一搜索词下，单位成本落在该词分布的 P5/P95 之外。
                    阈值由数据自身算出（同关键词分位数），不是人工拍的固定值。
  S3 广告位极低价   同时是广告位，且价格落在该搜索词价格分布的 P5 以下。
                    这一条完全不依赖规格解析，可作为 S1/S2 的交叉校验。

另外提供两个分层字段：
  is_expiry   标题含临期/清仓/特价处理等字样 -> 临期或清仓样本
  is_promo    标题含促销字样，或该条为广告位 -> 三态：是 / 否 / 未判定
  shop_type   官方店 / 经销商 / 未判定，按店铺名判定，不猜。

设计原则：
  * 标记与剔除是两件事。标记只说明"这条可能不可靠"，剔除口径由调用方决定。
  * 无法确认的一律判为"未判定"，不猜测、不填充。
  * 所有阈值都可以由 data/processed 里的数据重算，不依赖任何手工输入。
"""

import re

# ---------------------------------------------------------------- 阈值常量

# S1：同商品跨批次价格相对变异超过该比例即标记为价格不稳定。
PRICE_VAR_SUSPECT = 0.30

# S2：同搜索词单位成本分布的离群分位（双侧）。
UNIT_COST_LO_Q = 0.05
UNIT_COST_HI_Q = 0.95

# S3：同搜索词价格分布的低价分位。
PRICE_LO_Q = 0.05

# 只有在"同一商品至少被观测两次"时才计算价格变异。
MIN_OBS_FOR_PRICE_VAR = 2

# ---------------------------------------------------------------- 文本规则

# 临期 / 清仓。命中即视为"临期或清仓样本"。
RE_EXPIRY = re.compile(
    r"临期|临期特惠|清仓|特价处理|尾货|保质期|临近过期|到期|清仓价|处理价"
)

# 促销 / 活动字样。只表示"标题自称在促销"，不代表实际成交价。
RE_PROMO = re.compile(
    r"大促|促销|特价|活动|限时|秒杀|百亿补贴|聚划算|券后|折后|补贴|福利|秒杀价|直降|降价|上新"
)

# 官方 / 旗舰店判定关键词。
RE_OFFICIAL = re.compile(r"官方|旗舰|自营|专卖店|专营店|专柜")

# 淘宝分销代理的店铺命名特征：这些店虽然挂着"旗舰店"，但不是品牌直营。
# 实际数据里"回头客10万花田萃旗舰店""回头客1万百亿补贴品牌优选"这类店铺
# 大量存在，若只按"旗舰店"判官方会严重高估官方店占比。
RE_RESELLER_PREFIX = re.compile(r"回头客\d+万|回头客\d+|\d+年老店|\d+年专注|\d+年店")

# 显式声明官方直营：店名里直接出现"官方"二字。
RE_EXPLICIT_OFFICIAL = re.compile(r"官方")

# 判定为"官方"时还要求店铺名里含品牌词，避免"XX官方旗舰店"其实是别家。


def mark_expiry(title):
    """是否临期/清仓。返回 True / False。无法从标题判断时返回 False（不臆测）。"""
    return bool(RE_EXPIRY.search(str(title)))


def mark_promo(title, is_ad):
    """是否处于促销期。三态，返回中文字符串：

      "是"     标题自称在促销（大促/百亿补贴/活动等字样）
      "否"     标题无促销字样，且该条不是广告位
      "未判定" 标题无促销字样，但该条是广告位

    广告位标价含活动，但页面并未说明是否正在促销，所以不能断言。
    用字符串而非 bool/None，是为了让三态在 CSV 里原样保留，
    避免 pandas 把 None 读成 NaN 后语义丢失。
    """
    t = str(title)
    if RE_PROMO.search(t):
        return "是"
    if str(is_ad) == "1":
        return "未判定"
    return "否"


def mark_shop_type(shop, brand=None):
    """店铺类型分层：官方 / 经销商 / 未判定。

    判定规则（宁可判"未判定"，也不把分销店误算成官方店）：
      1. 店铺名为空 -> 未判定
      2. 品牌未识别 -> 未判定（连商品属于哪个品牌都不确定，无法谈官方）
      3. 店铺名不含该品牌词 -> 经销商（卖的是别人的牌子）
      4. 店铺名同时含品牌词和官方标识词 -> 官方
      5. 店铺名含品牌词但无官方标识词 -> 经销商

    注意：淘宝上"XX旗舰店"经常是第三方代运营店（例如"回头客10万花田萃
    旗舰店"这类前缀是淘宝分销代理命名），因此仅凭"旗舰店"三个字不能判官方，
    必须同时命中品牌词。
    """
    s = str(shop or "")
    if not s.strip():
        return "未判定"
    b = str(brand or "")
    if b in ("未识别", "None", "", "nan"):
        return "未判定"
    if b.lower() not in s.lower():
        return "经销商"
    # 先看显式的"官方"字样：店名直接写"官方旗舰店/官方专卖店"，
    # 视为品牌直营，即使它同时带有分销代理前缀（如"回头客30万雀巢官方旗舰店"）。
    if RE_EXPLICIT_OFFICIAL.search(s):
        return "官方"
    # 只有"旗舰店/专营店"而没有"官方"字样，且是淘宝分销代理命名 -> 经销商。
    if RE_RESELLER_PREFIX.search(s):
        return "经销商"
    return "官方" if RE_OFFICIAL.search(s) else "经销商"


# 商品形态：把即饮瓶罐装与浓缩小包装分开。
# 为什么要分：两者的每 100ml 成本不在一个量级，混在一起算中位数没有业务含义。
FORM_RTD_WORDS = ["即饮", "饮料", "瓶装", "罐装", "金罐", "利乐", "开盖即饮"]
FORM_B2B_WORDS = ["奶茶店", "商用", "餐饮", "原料", "烘焙", "批发", "桶装"]
FORM_SMALL_UNITS = ("条", "袋", "颗", "杯", "包", "粒", "枚")
FORM_LARGE_UNITS = ("瓶", "罐", "桶")


def product_form(title, unit_name=None, spec_value=None, spec_unit=None):
    """判定商品形态：浓缩小包装 / 即饮瓶罐装 / 商用大包装 / 未判定。

    规则（按顺序）：
    1) 件数单位是小包装单位（条/袋/颗/杯/包/粒/枚）=> 浓缩小包装；
    2) 件数单位是瓶/罐/桶：标题带即饮/饮料/瓶装/罐装等词 => 即饮瓶罐装，否则 => 商用大包装；
    3) 没有件数信息：标题带即饮/饮料等词 => 即饮瓶罐装；带商用/奶茶店等词 => 商用大包装；
    4) 单件规格 <= 50ml 或 <= 50g => 浓缩小包装（典型条装浓缩液）；
    5) 其余 => 未判定（不猜）。
    """
    t = str(title)
    u = str(unit_name or "")
    if u in FORM_SMALL_UNITS:
        return "浓缩小包装"
    if u in FORM_LARGE_UNITS:
        if any(w in t for w in FORM_RTD_WORDS) or "冷萃" in t or "冰美式" in t:
            return "即饮瓶罐装"
        return "商用大包装"
    if any(w in t for w in FORM_RTD_WORDS):
        return "即饮瓶罐装"
    if any(w in t for w in FORM_B2B_WORDS):
        return "商用大包装"
    if spec_value is not None and spec_unit in ("ml", "g"):
        if spec_value <= 50:
            return "浓缩小包装"
    return "未判定"


def parse_sales_detail(text):
    """销量文案 -> (kind, value, censored)。

    列表页的销量文案有两种，必须分开：
      「N+人付款」= 付款件数（成交侧信号）
      「N+人看过」= 浏览件数（曝光侧信号）
    看过是流量、付款才是成交，混用会把曝光当成需求。

    返回 kind ∈ {'付款', '看过', ''}（空串表示没有文案）；
    value 是数值；censored=1 表示文案带 +（数值是下界而非精确值）。
    """
    t = str(text).strip()
    if not t:
        return "", None, 0
    censored = 1 if "+" in t else 0
    if "人看过" in t:
        kind = "看过"
        t = t.replace("人看过", "")
    else:
        kind = "付款"
        t = t.replace("人付款", "").replace("已售", "").replace("付款", "")
    t = t.replace("+", "").replace("件", "").strip()
    mult = 1
    for suf, m in (("万", 10000), ("亿", 100000000)):
        if t.endswith(suf):
            mult = m
            t = t[:-1]
            break
    try:
        v = float(t) * mult
    except ValueError:
        return "", None, 0
    if v != v or v < 0:      # NaN（缺失值被读成字符串 "nan"）或负数一律按缺失处理
        return "", None, 0
    return kind, int(v), censored


def price_variation_by_item(obs):
    """计算每个商品（平台+商品ID）跨批次的相对价格变异。

    obs 需含 platform / item_id / price 三列。只统计被观测至少两次的商品。
    返回 dict: (platform, item_id) -> 相对变异；未达次数的商品不出现在结果里。
    """
    import collections

    seen = collections.defaultdict(set)
    for _, r in obs.iterrows():
        p = r.get("price")
        if p is None or p != p or float(p) <= 0:
            continue
        seen[(r.get("platform"), r.get("item_id"))].add(float(p))

    out = {}
    for k, prices in seen.items():
        if len(prices) < MIN_OBS_FOR_PRICE_VAR:
            continue
        lo, hi = min(prices), max(prices)
        if lo <= 0:
            continue
        out[k] = (hi - lo) / lo
    return out


def flag_quality(obs, price_var=None):
    """给观测表打上质量标记列，返回新的 DataFrame（不修改入参）。

    新增列：
      price_var_rel     同商品跨批次相对价格变异（不可靠则为 NaN）
      suspect_price     S1 命中
      suspect_unit_cost S2 命中（需已有 price_per_100ml 列）
      suspect_ad_low    S3 命中
      suspect_any       任一命中
      is_expiry         临期/清仓
      is_promo          促销三态
      shop_type         官方/经销商/未判定
    """
    import pandas as pd

    out = obs.copy()
    if price_var is None:
        price_var = price_variation_by_item(out)
    out["price_var_rel"] = [price_var.get((p, i), float("nan"))
                            for p, i in zip(out["platform"], out["item_id"])]
    out["suspect_price"] = out["price_var_rel"] > PRICE_VAR_SUSPECT

    out["is_expiry"] = out["title"].map(mark_expiry)
    # promo_state 三态：是 / 否 / 未判定（广告位但标题未说明是否促销）。
    # 刻意不叫 is_promo，避免与 build_multichannel 里的 int 型 is_promo 混淆。
    out["promo_state"] = [mark_promo(t, a) for t, a in zip(out["title"], out["is_ad"])]
    out["shop_type"] = [mark_shop_type(s, b) for s, b in zip(out.get("shop", ""), out.get("brand", ""))]

    out["suspect_unit_cost"] = False
    out["suspect_ad_low"] = False

    # S2：同搜索词单位成本的 P5/P95 参照。阈值由该搜索词自身分布算出。
    if "price_per_100ml" in out.columns:
        for kw, grp in out.groupby("keyword"):
            uc = grp["price_per_100ml"].dropna()
            if len(uc) < 20:
                continue
            lo = uc.quantile(UNIT_COST_LO_Q)
            hi = uc.quantile(UNIT_COST_HI_Q)
            idx = grp.index
            vals = out.loc[idx, "price_per_100ml"]
            out.loc[idx, "suspect_unit_cost"] = ((vals < lo) | (vals > hi)).fillna(False)

    # S3：同搜索词价格 P5 以下且是广告位。
    for kw, grp in out.groupby("keyword"):
        pr = grp["price"].dropna()
        if len(pr) < 20:
            continue
        lo = pr.quantile(PRICE_LO_Q)
        idx = grp.index
        vals = out.loc[idx, "price"]
        is_ad = out.loc[idx, "is_ad"].astype(str)
        out.loc[idx, "suspect_ad_low"] = ((vals < lo) & (is_ad == "1")).fillna(False)

    out["suspect_any"] = (out["suspect_price"] | out["suspect_unit_cost"]
                          | out["suspect_ad_low"])
    return out