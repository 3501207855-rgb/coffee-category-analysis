# -*- coding: utf-8 -*-
"""咖啡液品类结构分析：清洗 -> 字段解析 -> 价格带/规格/品牌结构。

输入：data/raw/*.csv（淘宝搜索结果页原始采集，多关键词）
输出：data/processed/coffee_clean.csv（全量，含 in_scope 标记）
      data/processed/coffee_inscope.csv（品类内，主分析口径）
      output/figures/*.png
      output/tables/*.csv

口径说明（结论必须与之一致）：
- price 为页面展示价，单位元。结算条件未知。
- sales_min 取页面"X+人付款"的下界，非真实成交件数，仅可做同口径相对比较。
- 品类边界：仅保留标题含"咖啡液"的商品（淘宝该关键词结果会带入即饮饮料、咖啡粉等相邻品类）。
- 规格、品牌、单位成本均由标题/店铺名解析，解析不出来的按缺失处理，不猜测。
- 容量口径与重量口径严格分开：
  price_per_100ml 只由 ml/L 标题推出；
  price_per_100g 与 price_per_kg 只由 g/kg/斤 标题推出。
  不做 "1kg 咖啡液 ≈ 1L" 的密度假设，因为条装/颗装咖啡液的 ml 与 g 不可直接互换。
- 整件量（total_ml / total_g）只在可判定时给出，两种可判定情形：
  (a) 标题同时给出单件量与件数（如 "15ml*30"、"3条*33g"）；
  (b) 标题只给出单件量，但该单件量 >= 500ml / 500g，即大瓶、大桶、整罐单件售卖。
  其余情形（如标题只给 "15ml" 而整件数量被平台截断）按整件量缺失处理，
  不用单件量硬算整件单位成本——那样会成倍高估。
- 品牌识别带来源与分层：
  brand_source = dict（标题或店铺名命中品牌词典）
                / title_shop（标题前缀候选且被店铺名佐证）
                / none（未命中词典）
  brand_tier  = 品牌（brand 有值）
              / 长尾店铺（仅能从店铺名反推出店名，多为白牌/小众店）
              / 未识别
  shop_brand 为店铺名反推结果，仅用于店铺维度分析，不与品牌混用。
"""
import glob
import os
import re

import pandas as pd

RAW_DIR = "data/raw"
OUT_DIR = "data/processed"
FIG_DIR = "output/figures"
TAB_DIR = "output/tables"

COLUMNS = ["keyword", "title", "price", "sales", "shop", "item_id", "is_ad"]

BRAND_KEYWORDS = [
    "瑞幸", "luckin", "隅田川", "AGF", "挪瓦", "NOWWA", "知乎知物", "三顿半", "永璞",
    "seesaw", "Seesaw", "库迪", "COTTI", "cotti", "Manner", "MANNER", "雀巢", "NESCAFÉ",
    "nescafe", "星巴克", "STARBUCKS", "costa", "COSTA", "贝纳颂", "元气森林", "燃茶",
    "麦斯威尔", "MAXIM", "maxim", "菲诺", "illy", "ILLY", "辛鹿", "Sinloy", "摩可纳",
    "Moccona", "moccona", "chillglass", "Tims", "tims", "花田萃", "谷本", "UCC", "悠诗诗",
    "JOYINBAG", "兜饮", "金猫", "盒马", "moin", "魔饮", "轻上", "三得利", "blendy",
    # 2026-12-14 人工核对 110 条样本后补充的品牌。
    # 原词典只覆盖第一阶段的高频品牌，导致品牌准确率只有 76.36%。
    # 这些品牌在第二阶段 48 词采样里真实出现，属于"漏识别"而非"误识别"。
    "TAG泰阁", "泰阁", "唯芙卡", "SLAB TOWN", "SLABTOWN", "闪现", "华桑",
    "奈娃", "咖蒙", "COMENG", "ARGITAL", "罗迪", "咕咚咚", "植小露",
    "博多家园", "火山冰川", "晶花", "秋珀", "锐康", "coffeenergy", "连咖啡",
    "Mr.VASA", "半觅", "泓菩", "悠禾", "金吾", "RaSay",
    # 第二轮人工核对后补充：剩余 10 个品牌错误全部来自词典缺词。
    "后谷", "观树", "伊藤园", "tullys", "明谦", "高领域", "京东京造",
    "沃集鲜", "Peets", "皮爷", "VI咖啡",
    # 第三轮人工核对后补充：剩余品牌错误全部来自词典缺词。
    "拉瓦萨", "LAVAZZA", "TRABLIT", "萃丽", "DGF", "迪吉福", "貂鼠", "权焠帮",
    "礼想纪", "CONF", "奥乐齐", "Grandessa", "炭仌", "云摩", "乔家栅",
]

# 第一版品牌词典（人工核对之前的基线）。保留它是为了让"词典补充前"的准确率基线
# 可以在同一批人工真值上重算，而不是靠一句无法复核的旧结论。
# 改 BRAND_KEYWORDS 时不要动这里。
BRAND_KEYWORDS_V1 = [
    "瑞幸", "luckin", "隅田川", "AGF", "挪瓦", "NOWWA", "知乎知物", "三顿半", "永璞",
    "seesaw", "Seesaw", "库迪", "COTTI", "cotti", "Manner", "MANNER", "雀巢", "NESCAFÉ",
    "nescafe", "星巴克", "STARBUCKS", "costa", "COSTA", "贝纳颂", "元气森林", "燃茶",
    "麦斯威尔", "MAXIM", "maxim", "菲诺", "illy", "ILLY", "辛鹿", "Sinloy", "摩可纳",
    "Moccona", "moccona", "chillglass", "Tims", "tims", "花田萃", "谷本", "UCC", "悠诗诗",
    "JOYINBAG", "兜饮", "金猫", "盒马", "moin", "魔饮", "轻上", "三得利", "blendy",
]

BRAND_CANON = {
    "luckin": "瑞幸", "cotti": "库迪", "seesaw": "Seesaw", "manner": "Manner",
    "nescafe": "雀巢", "starbucks": "星巴克", "costa": "COSTA", "maxim": "麦斯威尔",
    "illy": "illy", "moccona": "摩可纳", "tims": "Tims", "blendy": "三得利",
    "nescafé": "雀巢", "nowwa": "挪瓦",
}

BLOCK_BRAND_WORDS = {
    "浓缩", "超浓缩", "冷萃", "速溶", "即溶", "冻干", "咖啡", "咖啡液", "液", "黑咖", "咖啡粉",
    "拿铁", "美式", "意式", "商用", "家用", "冷热", "浓缩液", "摩卡", "榛果", "巧克力", "原味",
    "无糖", "零糖", "低糖", "0糖", "0脂", "高倍", "超浓", "浓咖", "特浓", "生椰",
}

GENERIC_SHOP_WORDS = [
    "咖啡液", "咖啡", "冷萃", "浓缩", "速溶", "即溶", "冻干", "液", "拿铁", "美式", "意式",
    "生椰", "奶茶", "茶饮", "茶叶", "红茶", "绿茶", "食品", "调味品", "零食", "饮料", "烘焙",
    "批发", "零售", "原料", "食材", "商用", "专用", "生活馆", "杂货", "好物", "优选", "严选",
    "甄选", "专供", "全球", "海外", "进口", "日韩", "官方", "国货", "折扣", "超市", "农场",
    "数码", "家居", "母婴", "俱乐部", "中心", "贸易", "商贸", "实业", "科技", "集团", "有限",
    "公司", "宇宙", "工厂", "基地", "旗舰店", "专卖店", "专营店", "企业店", "自营",
    "商行", "食品店", "老店", "专营", "专卖", "官方旗舰店", "饮品", "果茶", "甜品", "线上",
]

AD_LABELS = ["百亿补贴", "品牌优选", "天猫超市", "淘宝农场", "官方推荐",
             "国际", "百亿", "秒杀", "优选", "甄选", "特卖", "会场"]

SHOP_PREFIX_RE = re.compile(r"^(回头客[\d.]+[万亿]?|[\d.]+年老店|[\d.]+年)")
SHOP_SUFFIXES = ["官方旗舰店", "旗舰店", "专卖店", "专营店", "企业店", "工厂店", "自营",
                 "专供店", "专营", "专卖店", "商行", "食品店", "店"]

B2B_WORDS = ["商用", "奶茶店", "咖啡店", "餐饮", "批发", "摆摊", "商用原料", "原料批发", "商用专用"]
BIGSIZE_WORDS = ["1kg", "1KG", "1千克", "1L", "1升", "2L", "2升", "大桶", "桶装", "5kg", "5KG", "斤"]

PRICE_BANDS = ["0-10元", "10-20元", "20-30元", "30-50元", "50-100元", "100元以上", "未知"]

# 单件量达到该阈值时，认为"标题给出的单件量就是整件量"（大瓶/大桶/整罐单件售卖）
SINGLE_IS_WHOLE_ML = 500
SINGLE_IS_WHOLE_G = 500

COUNT_UNITS = "颗|条|袋|杯|包|瓶|盒|罐|桶|支|粒|枚"
SPEC_UNITS = "ml|mL|ML|毫升|L|升|l|g|G|克|kg|KG|千克|斤"

RE_PACK_CNT_FIRST = re.compile(r"(\d+)\s*(" + COUNT_UNITS + r")\s*[\*xX×]\s*(\d+(?:\.\d+)?)\s*(" + SPEC_UNITS + r")")
RE_PACK_SPEC_FIRST = re.compile(r"(\d+(?:\.\d+)?)\s*(" + SPEC_UNITS + r")\s*[\*xX×]\s*(\d+)")
# 紧跟在包装数字后面的件数单位名（例如 "15ml*30袋" 的 "30袋"）。
RE_UNIT_AFTER_NUM = re.compile(r"^\s*(" + COUNT_UNITS + ")")
RE_CNT_ANY = re.compile(r"(\d+)\s*(" + COUNT_UNITS + ")")
# 所有件数候选，用于检测"同一单位出现两个不同件数"的规格混写。
RE_CNT_ALL = re.compile(r"(\d+)\s*(" + COUNT_UNITS + ")")
# 每盒数量与外层盒数分开保留。不以“可冲几杯”代替实际售卖件数。
RE_LAYER_PACK = re.compile(
    r"(\d+)\s*(枚|颗|粒|条|袋|包|瓶|杯|支|罐|片)\s*[)）】]?\s*[*xX×]\s*(\d+)\s*(袋|盒|包|箱|组|提)")
RE_OUTER = re.compile(r"^\s*[)）】]?\s*[*xX×]\s*(\d+)\s*(盒|袋|包|箱|组|提)")
RE_OPTION = re.compile(r"\d+\s*(?:" + COUNT_UNITS + r")?\s*[/／、]\s*\d+\s*(?:" + COUNT_UNITS + r")")
RE_BOX_CUPS = re.compile(r"\d+\s*盒(?:装|共|合计|总计|\s)*\d+\s*(?:杯|条|颗|袋)")
RE_EXTRA_VOLUME = re.compile(r"\d+(?:\.\d+)?\s*(?:" + SPEC_UNITS + r")\s*[+＋].{0,10}?\d+(?:\.\d+)?\s*(?:" + SPEC_UNITS + r")")
RE_DECLARED_TOTAL = re.compile(r"(\d+(?:\.\d+)?)\s*(" + SPEC_UNITS + r")\s*[(（【]\s*$")
# 配料规格：数字属于配料而不是本品（如"椰浆125g"是椰浆的重量）。
RE_COMPONENT_SPEC = re.compile(
    r"(椰浆|厚椰乳|椰奶|牛奶|奶精|植脂末|淡奶油)\s*\d+(?:\.\d+)?\s*"
    r"(?:ml|mL|ML|毫升|L|升|l|g|G|克|kg|KG|千克|斤)")
# 价格档位结构：79元任选3盒 里的数字是可选档位，不是件数。
RE_PRICE_TIER = re.compile(r"[0-9]+元[^0-9]{0,6}任选[0-9]+[盒包瓶杯件个]|任选[0-9]+[盒包瓶杯件个]|到手[0-9]+[杯盒包瓶]|拍[0-9]+发[0-9]+")
RE_SINGLE_ML = re.compile(r"(\d+(?:\.\d+)?)\s*(?:ml|mL|ML|毫升)")
RE_SINGLE_L = re.compile(r"(\d+(?:\.\d+)?)\s*(?:L升|升|L|l)(?![a-zA-Z])")
RE_SINGLE_G = re.compile(r"(\d+(?:\.\d+)?)\s*[.、]?\s*(?:g|G|克)")
# 兼容 704.g 这种小数点紧贴单位的写法（人工核对发现的漏识别）。
RE_SINGLE_KG = re.compile(r"(\d+(?:\.\d+)?)\s*(?:kg|KG|千克)")
RE_SINGLE_JIN = re.compile(r"(\d+(?:\.\d+)?)\s*斤")

UNIT_NAME_CANON = {"粒": "颗"}


def setup_font():
    """跨平台字体回退：按实际可用性挑选中文字体，避免换台电脑出图乱码。

    返回实际选中的字体名列表，便于排查出图问题。
    """
    import matplotlib
    from matplotlib import font_manager

    candidates = ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Source Han Sans SC",
                  "PingFang SC", "Heiti SC", "WenQuanYi Micro Hei", "Arial Unicode MS"]
    try:
        available = {f.name for f in font_manager.fontManager.ttflist}
    except Exception:
        available = set()
    picked = [c for c in candidates if c in available]
    if not picked:
        picked = candidates[:1]
    matplotlib.rcParams["font.sans-serif"] = picked + ["DejaVu Sans"]
    matplotlib.rcParams["axes.unicode_minus"] = False
    return picked


def parse_sales(text):
    """'60万+人付款' -> 600000；'1000+人付款' -> 1000；无值 -> None"""
    t = str(text).replace("人付款", "").replace("+", "").strip()
    if not t:
        return None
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


def canon_brand(kw):
    return BRAND_CANON.get(kw.lower(), kw)


def clean_shop(shop):
    """清洗店铺名。返回 (清洗后名称, 是否平台推广标签)"""
    s = str(shop).strip()
    if not s:
        return "", False
    if any(k in s for k in AD_LABELS):
        return "", True
    s = re.sub(r"[（(].*?[)）]", "", s)
    s = SHOP_PREFIX_RE.sub("", s).strip()
    for suf in SHOP_SUFFIXES:
        if s.endswith(suf) and len(s) > len(suf):
            s = s[: -len(suf)]
            break
    s = s.replace("【", "").replace("】", "").strip(" -·|")
    return s, False


def shop_core(shop):
    """从店铺名剔除通用零售词，得到可能的店名/品牌核心词；无有效核心返回 None"""
    s, _ = clean_shop(shop)
    if not s:
        return None
    for w in GENERIC_SHOP_WORDS:
        s = s.replace(w, "")
    s = s.strip(" -·|,，、")
    if len(s) < 2 or len(s) > 8:
        return None
    if re.search(r"[0-9]", s):
        return None
    if s in BLOCK_BRAND_WORDS:
        return None
    return s


def title_brand_candidates(title):
    """标题前缀候选：第一个品类词之前的部分"""
    core = re.sub(r"^[\[【（(][^\]】）)]*[\]】）)]\s*", "", str(title)).strip()
    for stop in ("咖啡液", "浓缩", "冷萃", "速溶", "咖啡", "液", "冻干"):
        idx = core.find(stop)
        if idx > 0:
            cand = core[:idx]
            cand = cand.replace("日本进口", "").replace("进口", "").strip()
            if 1 < len(cand) <= 10 and cand not in BLOCK_BRAND_WORDS \
                    and not re.search(r"[0-9倍xX*]", cand):
                return cand
    return None


def parse_brand(title, shop, keywords=None):
    """返回 (品牌, 来源标记, 店铺反推名)。品牌只在词典命中或被店铺佐证时才给出。

    keywords 用于做规则消融（如"词典补充前的基线"），默认用当前词典。
    """
    kws = BRAND_KEYWORDS if keywords is None else keywords
    t = str(title)
    low = t.lower()
    for kw in kws:
        if kw.lower() in low:
            return canon_brand(kw), "dict", shop_core(shop)
    s_clean, _ = clean_shop(shop)
    if s_clean:
        for kw in kws:
            if kw.lower() in s_clean.lower():
                return canon_brand(kw), "dict", shop_core(shop)
    cand = title_brand_candidates(t)
    if cand and s_clean and cand in s_clean:
        return cand, "title_shop", shop_core(shop)
    return "未识别", "none", shop_core(shop)


def norm_unit(unit):
    u = str(unit)
    if u in ("ml", "mL", "ML", "毫升"):
        return "ml"
    if u in ("L", "升", "l"):
        return "L"
    if u in ("g", "G", "克"):
        return "g"
    if u in ("kg", "KG", "千克"):
        return "kg"
    if u == "斤":
        return "斤"
    return u


def _scale(unit, qty):
    if unit == "ml":
        return qty
    if unit == "L":
        return qty * 1000
    if unit == "g":
        return qty
    if unit == "kg":
        return qty * 1000
    if unit == "斤":
        return qty * 500
    return None


def _count_candidates(text):
    """收集标题里所有件数候选 [(件数, 单位)]，用于检测"同一商品多个规格混写"。"""
    return [(int(v), UNIT_NAME_CANON.get(u, u)) for v, u in RE_CNT_ALL.findall(text)]


def _count_conflict(cands):
    """同一单位的件数出现两个不同取值 → 标题混写了多个规格，件数不可判定。

    例："【12瓶】生椰拿铁整箱215ml*24瓶" 同时出现 12 瓶与 24 瓶。
    这类商品的列表页标价对应哪一档规格无法确认，
    取其中任意一个都会得到错误的单位成本，因此按缺失处理。
    """
    by_unit = {}
    for v, u in cands:
        by_unit.setdefault(u, set()).add(v)
    return any(len(vs) > 1 for vs in by_unit.values())


def _pack_signature(match, count_first=False):
    """同一标题可以重复同一个规格，不能同时指向两种不同的包装。"""
    if count_first:
        count, _, size, unit = match.groups()
    else:
        size, unit, count = match.groups()
    unit = norm_unit(unit)
    measure = "ml" if unit in {"ml", "L"} else "g"
    return measure, round(_scale(unit, float(size)), 6), int(count)


def _pack_conflict(text):
    # “3条*33g×2盒”中的“33g×2”共享了同一段单件量，不能算第二个规格。
    reverse = list(RE_PACK_CNT_FIRST.finditer(text))
    specs = {_pack_signature(m, True) for m in reverse}
    specs.update(_pack_signature(m) for m in RE_PACK_SPEC_FIRST.finditer(text)
                 if not any(first.start() <= m.start() < first.end() for first in reverse))
    return (len(specs) > 1 or _count_conflict(_count_candidates(text))
            or bool(RE_OPTION.search(text) or RE_BOX_CUPS.search(text) or RE_EXTRA_VOLUME.search(text)))


def parse_spec(title):
    """解析规格。区分"整件量"（可判定）与"单件量"（整件数量缺失时不足以推单位成本）。

    与数据有效性直接相关的三条规则：
    1) 配料规格剥离：椰浆125g 里的数字属于配料而不是本品，按缺失处理；
    2) 规格混写检测：同一单位的件数出现两个不同取值时，件数不可判定，按缺失处理；
    3) 价格档位剥离：79元任选3盒 里的数字是可选档位，不是件数。
    """
    t = RE_COMPONENT_SPEC.sub(" ", str(title))
    t_tier = RE_PRICE_TIER.sub(" ", t)
    conflict = _pack_conflict(t_tier)
    inner = outer = None
    t = t_tier

    spec_val = spec_unit = None
    count_val = count_unit = None
    count_known = 0  # 1 = 件数来自包装写法（规格 × 件数），可用于推整件量

    m = RE_PACK_CNT_FIRST.search(t)
    if m:
        # 写法一：件数在前 "3条*33g"
        spec_val, spec_unit = float(m.group(3)), norm_unit(m.group(4))
        count_val = int(m.group(1))
        count_unit = UNIT_NAME_CANON.get(m.group(2), m.group(2))
        count_known = 1
    else:
        m = RE_PACK_SPEC_FIRST.search(t)
        if m:
            # 写法二：单件规格在前 "15ml*30" / "10g*18颗"
            um = RE_UNIT_AFTER_NUM.match(t[m.end():])
            spec_val, spec_unit = float(m.group(1)), norm_unit(m.group(2))
            count_val = int(m.group(3))
            count_unit = UNIT_NAME_CANON.get(um.group(1), um.group(1)) if um else None
            count_known = 1
        else:
            single = None
            for rx, unit in ((RE_SINGLE_ML, "ml"), (RE_SINGLE_L, "L"), (RE_SINGLE_G, "g"),
                             (RE_SINGLE_KG, "kg"), (RE_SINGLE_JIN, "斤")):
                sm = rx.search(t)
                if sm:
                    single = (float(sm.group(1)), unit)
                    break
            if single is not None:
                # 写法三：单件规格 + 邻近件数 "250ml 12杯"
                spec_val, spec_unit = single
                cm = RE_CNT_ANY.search(t_tier)
                if cm:
                    count_val = int(cm.group(1))
                    count_unit = UNIT_NAME_CANON.get(cm.group(2), cm.group(2))
                    count_known = 1
                else:
                    count_val, count_known = 1, 0
            else:
                # 写法四：只有件数没有容量 "32杯盒装"
                cm = RE_CNT_ANY.search(t_tier)
                if cm:
                    count_val = int(cm.group(1))
                    count_unit = UNIT_NAME_CANON.get(cm.group(2), cm.group(2))
                    count_known = 0

    # 明确的包装乘法按全标题展开。只识别相邻的乘号和已知外层单位，
    # “30 杯装（5 盒独立包装）”不会再乘 5。优惠资格和选中 SKU 仍无法从标题确定。
    if m:
        after = t[m.end():]
        if m.re is RE_PACK_SPEC_FIRST:
            after = RE_UNIT_AFTER_NUM.sub("", after)
        more = RE_OUTER.match(after)
        if more:
            inner, outer = count_val, int(more[1])
            count_val = inner * outer
            if RE_OUTER.match(after[more.end():]):
                conflict = True
        declared = RE_DECLARED_TOTAL.search(t[:m.start()])
        if declared:
            du = norm_unit(declared[2])
            total = _scale(du, float(declared[1]))
            expected = {_scale(spec_unit, spec_val * n) for n in [count_val, inner or count_val]}
            if ((du in ("ml", "L")) != (spec_unit in ("ml", "L"))
                    or not any(abs(total - n) < 1e-6 for n in expected)):
                conflict = True
    else:
        layer = RE_LAYER_PACK.search(t)
        if layer:
            inner, outer = int(layer[1]), int(layer[3])
            count_unit = UNIT_NAME_CANON.get(layer[2], layer[2])
            count_val, count_known = inner * outer, 1

    if (count_val is not None and count_val <= 0) or (spec_val is not None and spec_val <= 0):
        conflict = True
    if conflict:
        count_val = count_unit = inner = outer = None
        count_known = 0

    out = {"spec_value": spec_val, "spec_unit": spec_unit, "unit_count": count_val,
           "unit_name": count_unit, "count_known": count_known,
           "pack_inner": inner, "pack_outer": outer, "pack_ambiguous": conflict,
           "total_ml": None, "total_g": None, "unit_ml": None, "unit_g": None}
    if spec_val is not None and spec_unit is not None:
        out["unit_ml"] = _scale(spec_unit, spec_val) if spec_unit in ("ml", "L") else None
        out["unit_g"] = _scale(spec_unit, spec_val) if spec_unit in ("g", "kg", "斤") else None
        if conflict:
            # 规格冲突时不能再凭单瓶 >= 500 ml 的假设回填整件量。
            return out
        if count_known and count_val is not None:
            if spec_unit in ("ml", "L"):
                out["total_ml"] = _scale(spec_unit, spec_val * count_val)
            elif spec_unit in ("g", "kg", "斤"):
                out["total_g"] = _scale(spec_unit, spec_val * count_val)
        elif spec_unit in ("ml", "L") and _scale(spec_unit, spec_val) >= SINGLE_IS_WHOLE_ML:
            # 必须先 _scale 再比较阈值：1L 需换算为 1000ml 才能与 500ml 阈值比较。
            out["total_ml"] = _scale(spec_unit, spec_val)
        elif spec_unit in ("g", "kg", "斤") and _scale(spec_unit, spec_val) >= SINGLE_IS_WHOLE_G:
            out["total_g"] = _scale(spec_unit, spec_val)
    return out


def price_band(p):
    if pd.isna(p):
        return "未知"
    if p < 10:
        return "0-10元"
    if p < 20:
        return "10-20元"
    if p < 30:
        return "20-30元"
    if p < 50:
        return "30-50元"
    if p < 100:
        return "50-100元"
    return "100元以上"


def load_raw():
    """读取所有原始采集 CSV。早期单关键词文件没有 keyword 列，统一补为 '咖啡液'。"""
    frames = []
    for path in sorted(glob.glob(os.path.join(RAW_DIR, "*.csv"))):
        df = pd.read_csv(path, dtype=str).fillna("")
        for col in COLUMNS:
            if col not in df.columns:
                df[col] = "咖啡液" if col == "keyword" else ""
        df = df[COLUMNS]
        df["source_file"] = os.path.basename(path)
        frames.append(df)
    if not frames:
        raise SystemExit("data/raw 下没有采集到的 csv")
    return pd.concat(frames, ignore_index=True)


def build_clean(raw):
    df = raw.copy()
    df["price"] = pd.to_numeric(df["price"], errors="coerce")
    df["sales_min"] = df["sales"].map(parse_sales)
    parsed = [parse_brand(t, s) for t, s in zip(df["title"], df["shop"])]
    df["brand"] = [p[0] for p in parsed]
    df["brand_source"] = [p[1] for p in parsed]
    df["shop_brand"] = [p[2] if p[2] else "" for p in parsed]
    df = pd.concat([df, df["title"].map(parse_spec).apply(pd.Series)], axis=1)
    df["price_band"] = df["price"].map(price_band)
    df["in_scope"] = df["title"].str.contains("咖啡液", na=False).astype(int)
    df["is_b2b"] = df["title"].apply(lambda t: int(any(k in str(t) for k in B2B_WORDS)))
    df["is_bigsize"] = df["title"].apply(lambda t: int(any(k in str(t) for k in BIGSIZE_WORDS)))
    promo_flag = df["shop"].map(lambda s: any(k in str(s) for k in AD_LABELS))
    df["is_promo"] = ((df["is_ad"] == "1") | promo_flag).astype(int)
    df["shop_clean"] = df["shop"].map(lambda s: clean_shop(s)[0])
    df["brand_tier"] = "未识别"
    df.loc[df["brand"] != "未识别", "brand_tier"] = "品牌"
    df.loc[(df["brand"] == "未识别") & (df["shop_brand"] != ""), "brand_tier"] = "长尾店铺"
    df["price_per_100ml"] = (df["price"] / df["total_ml"] * 100).round(2)
    df["price_per_100g"] = (df["price"] / df["total_g"] * 100).round(2)
    df["price_per_kg"] = (df["price"] / df["total_g"] * 1000).round(2)
    df["price_per_100ml_unit"] = (df["price"] / df["unit_ml"] * 100).round(2)
    return df.drop_duplicates(subset=["item_id"]).reset_index(drop=True)


def main():
    raw = load_raw()
    df = build_clean(raw)
    scope = df[df["in_scope"] == 1].copy()

    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(FIG_DIR, exist_ok=True)
    os.makedirs(TAB_DIR, exist_ok=True)
    df.to_csv(os.path.join(OUT_DIR, "coffee_clean.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    scope.to_csv(os.path.join(OUT_DIR, "coffee_inscope.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    setup_font()

    known = scope[scope["price"].notna() & scope["sales_min"].notna()]
    ml = scope[scope["price_per_100ml"].notna()]
    gk = scope[scope["price_per_100g"].notna()]

    print("=" * 70)
    print("咖啡液品类结构分析 · 数据摘要")
    print("=" * 70)
    print(f"原始行数                 : {len(raw)}")
    print(f"去重后商品数             : {len(df)}")
    print(f"品类内（标题含咖啡液）   : {len(scope)}")
    print(f"价格有效 / 付款文案有效      : {scope['price'].notna().sum()} / {scope['sales_min'].notna().sum()}")
    print(f"整件口径 可算每100ml     : {len(ml)}")
    print(f"整件口径 可算每100g      : {len(gk)}")
    print(f"无整件量(仅单件量,不计单位成本): {(scope['total_ml'].isna() & scope['total_g'].isna()).sum()}")
    print(f"价格区间                 : {scope['price'].min()} ~ {scope['price'].max()}，中位数 {scope['price'].median()}")
    print(f"商用标记 / 大规格标记    : {(scope['is_b2b'] == 1).sum()} / {(scope['is_bigsize'] == 1).sum()}")
    print(f"广告位 / 含推广文案店铺  : {(scope['is_ad'] == '1').sum()} / {(scope['is_promo'] == 1).sum()}")
    print(f"非推广位（店铺名可用）   : {(scope['is_promo'] == 0).sum()}")
    print()
    print("— 品牌分层 —")
    print(scope["brand_tier"].value_counts().to_string())
    print("品牌词典命中:", int((scope["brand_source"] == "dict").sum()),
          "| 标题+店铺佐证:", int((scope["brand_source"] == "title_shop").sum()))
    print()
    print("— 各搜索词命中数（去重后，品类内）—")
    print(scope["keyword"].value_counts().to_string())
    print()
    print("— 价格带 × SKU 数 × 付款文案中位 —")
    g = scope.groupby("price_band").agg(sku=("price", "size"), 付款文案中位=("sales_min", "median"))
    g = g.reindex(PRICE_BANDS).dropna(how="all")
    print(g.to_string())
    g.to_csv(os.path.join(TAB_DIR, "price_band_summary.csv"), encoding="utf-8-sig", lineterminator="\n")
    print()
    print("— 品牌 TOP12（品牌层）—")
    print(scope.loc[scope["brand_tier"] == "品牌", "brand"].value_counts().head(12).to_string())
    print()
    print(f"— 每 100ml（整件口径 n={len(ml)}）— 中位数 {ml['price_per_100ml'].median()}，"
          f"区间 {ml['price_per_100ml'].min()} ~ {ml['price_per_100ml'].max()}")
    print(f"— 每 100g（整件口径 n={len(gk)}）— 中位数 {gk['price_per_100g'].median()}，"
          f"区间 {gk['price_per_100g'].min()} ~ {gk['price_per_100g'].max()}")
    print()
    print("— 规格形态 —")
    print(scope["unit_name"].value_counts().head(10).to_string())
    print()
    print("— 20元宽价格箱，空箱（≤1 SKU）—")
    bins = pd.cut(scope["price"].dropna(), bins=range(0, 360, 20), right=False)
    vc = bins.value_counts().sort_index()
    empty = [f"{int(b.left)}-{int(b.right)}元:{int(c)}" for b, c in vc.items() if c <= 1]
    print(" ".join(empty) if empty else "无")
    print()
    print("— 品牌明细 —")
    bd = scope[scope["brand_tier"] == "品牌"].groupby(["brand", "brand_source"]).agg(
        sku=("price", "size"), 价格中位=("price", "median"),
        付款文案中位=("sales_min", "median"),
        每100ml中位=("price_per_100ml", "median")).round(2)
    bd = bd.sort_values("sku", ascending=False)
    print(bd.head(22).to_string())
    bd.reset_index().to_csv(os.path.join(TAB_DIR, "brand_summary.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")

    fig, axes = plt.subplots(2, 2, figsize=(14, 10))
    vc = scope["price_band"].value_counts().reindex(PRICE_BANDS).fillna(0)
    axes[0][0].bar(PRICE_BANDS, vc.values, color="#2f6f6b")
    axes[0][0].set_title("价格带 SKU 分布")
    axes[0][0].set_ylabel("商品数")
    for i, v in enumerate(vc.values):
        axes[0][0].text(i, v + 1, str(int(v)), ha="center", fontsize=9)
    axes[0][1].hist(scope["price"].dropna(), bins=30, color="#c96f3f")
    axes[0][1].set_title("价格分布（元）")
    axes[0][1].set_xlabel("展示价")
    med = known.groupby("price_band")["sales_min"].median().reindex(PRICE_BANDS)
    axes[1][0].bar(med.index, med.values, color="#4a7ba7")
    axes[1][0].set_title("各价带付款文案数值中位（含截断）")
    axes[1][0].tick_params(axis="x", rotation=25)
    tier = scope["brand_tier"].value_counts().reindex(["品牌", "长尾店铺", "未识别"]).fillna(0)
    axes[1][1].bar(tier.index, tier.values, color=["#2f6f6b", "#c96f3f", "#b9b9b9"])
    axes[1][1].set_title("供给分层：品牌 / 长尾店铺 / 未识别")
    axes[1][1].set_ylabel("商品数")
    for i, v in enumerate(tier.values):
        axes[1][1].text(i, v + 1, str(int(v)), ha="center", fontsize=9)
    plt.tight_layout()
    out1 = os.path.join(FIG_DIR, "01_price_structure.png")
    plt.savefig(out1, dpi=140)
    plt.close()

    fig, axes = plt.subplots(2, 2, figsize=(14, 10))
    un = scope["unit_name"].value_counts().head(8)
    axes[0][0].barh(un.index[::-1], un.values[::-1], color="#2f6f6b")
    axes[0][0].set_title("规格形态分布（标题可解析）")
    axes[0][0].set_xlabel("商品数")
    axes[0][1].hist(ml["price_per_100ml"], bins=20, color="#c96f3f")
    axes[0][1].set_title("每 100ml 价格分布（元，整件口径）")
    axes[0][1].set_xlabel("每 100ml 元")
    home = ml.loc[ml["is_b2b"] == 0, "price_per_100ml"].dropna()
    biz = ml.loc[ml["is_b2b"] == 1, "price_per_100ml"].dropna()
    keep = [d for d in (home, biz) if len(d) > 0]
    labels = [f"{lb} n={len(d)}" for lb, d in (("家用标记", home), ("商用标记", biz)) if len(d) > 0]
    axes[1][0].boxplot(keep, tick_labels=labels, showfliers=False)
    axes[1][0].set_title("家用 vs 商用：每 100ml 价格（整件口径）")
    axes[1][0].set_ylabel("每 100ml 元")
    for b2b, color, label in ((0, "#2f6f6b", "家用"), (1, "#c96f3f", "商用")):
        s = ml[ml["is_b2b"] == b2b]
        axes[1][1].scatter(s["price"], s["price_per_100ml"], s=24, alpha=0.65,
                           color=color, label=label, edgecolors="none")
    axes[1][1].set_xlabel("单件展示价（元）")
    axes[1][1].set_ylabel("每 100ml（元）")
    axes[1][1].set_title("单件价格 vs 单位成本（整件口径）")
    axes[1][1].legend()
    plt.tight_layout()
    out3 = os.path.join(FIG_DIR, "03_spec_unit_cost.png")
    plt.savefig(out3, dpi=140)
    plt.close()

    spec_cnt = scope.groupby("unit_name").agg(
        sku=("price", "size"),
        价格中位=("price", "median"),
        每100ml中位=("price_per_100ml", "median"),
        每100g中位=("price_per_100g", "median")).round(2)
    spec_cnt = spec_cnt[spec_cnt["sku"] >= 2].sort_values("sku", ascending=False)
    spec_cnt.to_csv(os.path.join(TAB_DIR, "spec_structure.csv"), encoding="utf-8-sig", lineterminator="\n")

    print()
    print("图已保存:")
    for p in (out1, out3):
        print("  ", p)


if __name__ == "__main__":
    main()
