# -*- coding: utf-8 -*-
"""校验 README 与 SUMMARY 里的关键数字是否与仓库内数据一致。

为什么需要这个脚本：文档里写满了具体数字（样本量、价格中位、占比、单位成本……）。
人肉核对会漂移，一旦数据或代码改了而文档没改，结论就自相矛盾。
本脚本从 data/raw、data/raw_mc、data/processed 重新算一遍关键指标，
与 README / SUMMARY 里的数字逐条比对，任何一条对不上就以退出码 1 报错。
CI 每次提交都跑它。

用法：
    python src/verify_readme.py
退出码 0 表示全部一致，1 表示存在不一致（并打印差异明细）。
"""
import glob
import os
import re
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import analyze_quality as aq  # noqa: E402  复用 bootstrap 实现，避免两套算法
import build_readme  # noqa: E402  复用自动表格渲染，检查 README 是否最新
import config  # noqa: E402  数据截止时间的唯一事实来源

TOL = 0.05          # 百分比 / 倍数类断言容差
PRICE_TOL = 0.02    # 价格类断言容差（元）

# 文档声明的数据截止时间：只从 config 取，不得在本文件再硬编码第二个时间戳。
MC_CUTOFF = config.DATA_CUTOFF

CHECKS = []


def chk(section, name, got, want, tol=TOL):
    try:
        ok = abs(float(got) - float(want)) <= tol
    except (TypeError, ValueError):
        ok = str(got) == str(want)
    CHECKS.append((section, name, got, want, ok))


def read(path):
    return pd.read_csv(path, encoding="utf-8-sig")


CN_COUNT = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6}
COUNT_HEAD = re.compile(
    r"^(?:>\s*)?\**([^，。；：*]{0,20}?)([一二两三四五六])(?:个|条|点)"
    r"([^，。；：*]{0,20}?)(?:\*\*)?[：:]\s*$")
LIST_ITEM = re.compile(r"^\d+[.、)]\s")


def count_list_mismatches(lines):
    """标题里写「三个最可靠的发现：」这类数量词时，紧随的清单必须真的有那么条。

    背景：多轮修订后出现过「两个边界」列 4 条、「三个发现」列 4 条、
    「三点」列 4 条、「三条限定词」列 4 条。数字校验只锁数字，锁不住这类编辑残留。
    支持三种清单：引用块里的编号项（> 1.）、同一级的编号项（1.）、以及项目符号
    标题下更深一层的子项目符号（- 三个口径…：\n  - …）。
    """
    bad = []
    for i, raw in enumerate(lines):
        s = raw.strip()
        if "每" in s or "命令" in s:
            continue
        m = COUNT_HEAD.match(s)
        if not m:
            continue
        claim = CN_COUNT[m.group(2)]
        quote = raw.lstrip().startswith(">")
        base_indent = len(raw) - len(raw.lstrip(" "))
        header_is_bullet = bool(re.match(r"^[-*]\s", s))
        j, cnt = i + 1, 0
        while j < len(lines):
            line = lines[j]
            t = line.strip()
            if t == "" or t == ">":
                j += 1
                continue
            if quote:
                if not t.startswith(">"):
                    break
                inner = t.lstrip(">").strip()
                if LIST_ITEM.match(inner):
                    cnt += 1
                    j += 1
                    continue
                break
            ind = len(line) - len(line.lstrip(" "))
            if header_is_bullet:
                if ind > base_indent and re.match(r"^(?:[-*]|\d+[.、)])\s", t):
                    cnt += 1
                    j += 1
                    continue
                break
            if ind == base_indent and LIST_ITEM.match(t):
                cnt += 1
                j += 1
                continue
            if ind > base_indent and re.match(r"^[-*]\s", t):
                cnt += 1
                j += 1
                continue
            break
        if cnt != claim:
            bad.append((i + 1, claim, cnt, s[:44]))
    return bad


def main():
    CHECKS.clear()
    proc = os.path.join(ROOT, "data", "processed")
    obs = read(os.path.join(proc, "mc_obs.csv"))
    sku = read(os.path.join(proc, "mc_sku.csv"))
    scope = read(os.path.join(proc, "mc_inscope.csv"))
    for name, data in [("obs", obs), ("sku", sku), ("scope", scope)]:
        chk("截止时间", name + " 截止后或缺时刻记录", len(data) - len(config.slice_by_cutoff(data)), 0, 0)

    tb = scope[scope["platform"] == "taobao"]
    jd = scope[scope["platform"] == "jd"]

    # ---------------- 规模 ----------------
    chk("规模", "观测数", len(obs), 4367)
    chk("规模", "商品数", len(sku), 1340)
    chk("规模", "品类内商品数", len(scope), 914)
    chk("规模", "淘宝品类内", len(tb), 893)
    chk("规模", "京东品类内", len(jd), 21)
    chk("规模", "淘宝搜索词数", int(tb["keyword"].nunique()), 48)
    chk("规模", "京东搜索词数", int(jd["keyword"].nunique()), 1)
    chk("规模", "采样批次数", int(obs["wave"].nunique()), 15)
    chk("规模", "采样时段数", int(obs["slot_id"].nunique()), 2)
    chk("规模", "首批采集时间", str(obs["collected_at"].min())[:16], "2026-12-14 15:31")
    chk("规模", "末批采集时间", str(obs["collected_at"].max())[:16], "2026-12-14 16:35")

    # ---------------- 批次数 / 时段数与 _batches.csv 联动（评审 Q2） ----------------
    # 为什么必须联动：12-15 的批次与时段数变过（cron01 -> cron02 -> cron03），
    # 文档里的「几个批次、几个时段」靠人记一定会漏。
    # 从 _batches.csv（include=1）逐文件取最早 collected_at，按 cutoff 前后分组，
    # 用与建库相同的 SLOT_GAP_MIN=15 规则数时段，再与文档里的说法对齐。
    bt = read(os.path.join(ROOT, "data", "raw_mc", "_batches.csv"))
    bt = bt[bt["include"] == 1].copy()
    starts = []
    for _, rr in bt.iterrows():
        raw = read(os.path.join(ROOT, "data", "raw_mc", rr["file"]))
        starts.append((rr["file"], pd.to_datetime(raw["collected_at"]).min()))
    starts.sort(key=lambda x: x[1])
    cutoff_ts = pd.Timestamp(MC_CUTOFF)

    def _count_slots(seq):
        n, prev = 0, None
        for _f, t in seq:
            if prev is None or (t - prev).total_seconds() > 15 * 60:
                n += 1
            prev = t
        return n

    pre_b = [s for s in starts if s[1] <= cutoff_ts]
    post_b = [s for s in starts if s[1] > cutoff_ts]
    post_dates = sorted(set(s[1].date() for s in post_b))
    post_slot_n = _count_slots(post_b)
    # 2026-12-18 16:08（延长窗口前）与 2026-12-19 15:39（窗口第 1 天，15:00 定时任务未触发后人工补跑）
    # 各补采两个批次（淘宝 12 词 + 京东 6 词）；2026-12-22 10:03 的定时任务只产出京东 6 词批次，
    # 同日淘宝批次命中登录墙（needLogin，退避重试一次后仍命中），按采集纪律整平台跳过、未生成文件。
    # 2026-12-23 11:22 的定时任务产出淘宝 12 词与京东 6 词两个批次（淘宝开跑前登录态失效，
    # 由用户在右侧浏览器人工登录后恢复），截止后批次 10 → 12、时段 6 → 7、日期 5 → 6、覆盖采样天数 6 → 7
    chk("批次联动", "截止前批次数", len(pre_b), 15, 0)
    chk("批次联动", "截止后批次数", len(post_b), 12, 0)
    chk("批次联动", "截止后时段数", post_slot_n, 7, 0)
    chk("批次联动", "截止后日期数", len(post_dates), 6, 0)
    chk("批次联动", "覆盖采样天数（含基线）",
        len(set(s[1].date() for s in starts)), 7, 0)
    chk("批次联动", "基线批次集合与 _batches.csv 前段一致",
        1 if set(obs["wave"].unique()) == set(s[0] for s in pre_b) else 0, 1, 0)

    # ---------------- 阶段二核心指标（bootstrap 重算） ----------------
    def boot(sub, col):
        med, lo, hi, n = aq.bootstrap_median_ci(sub[col].dropna())
        return med, lo, hi, n

    med, lo, hi, n = boot(tb, "price")
    chk("核心指标", "淘宝价格中位", round(med, 2), 19.98, PRICE_TOL)
    chk("核心指标", "淘宝价格CI下", round(lo, 2), 19.7, PRICE_TOL)
    chk("核心指标", "淘宝价格CI上", round(hi, 2), 21.97, PRICE_TOL)
    chk("核心指标", "淘宝价格样本量", n, 893)

    med, lo, hi, n = boot(tb, "price_per_100ml")
    chk("核心指标", "淘宝每100ml中位", round(med, 2), 4.5, PRICE_TOL)
    chk("核心指标", "淘宝每100mlCI下", round(lo, 2), 3.6, PRICE_TOL)
    chk("核心指标", "淘宝每100mlCI上", round(hi, 2), 6.4, PRICE_TOL)
    chk("核心指标", "淘宝每100ml样本量", n, 209)

    med, lo, hi, n = boot(tb, "price_per_100g")
    chk("核心指标", "淘宝每100g中位", round(med, 2), 8.84, PRICE_TOL)
    chk("核心指标", "淘宝每100gCI下", round(lo, 2), 6.42, PRICE_TOL)
    chk("核心指标", "淘宝每100gCI上", round(hi, 2), 9.96, PRICE_TOL)
    chk("核心指标", "淘宝每100g样本量", n, 54)

    med, lo, hi, n = boot(jd, "price")
    chk("核心指标", "京东价格中位", round(med, 2), 35.9, PRICE_TOL)
    chk("核心指标", "京东价格样本量", n, 21)

    # ---------------- 价格带 ----------------
    band = tb["price_band"].value_counts()
    for b, v in [("0-10元", 198), ("10-20元", 250), ("20-30元", 167),
                 ("30-50元", 163), ("50-100元", 69), ("100元以上", 46)]:
        chk("价格带", "淘宝 %s 商品数" % b, int(band.get(b, 0)), v)
    chk("价格带", "淘宝 10-20元占比%", round(band.get("10-20元", 0) / len(tb) * 100, 2), 28.00, 0.001)
    chk("价格带", "淘宝 100元以上占比%", round(band.get("100元以上", 0) / len(tb) * 100, 2), 5.15, 0.001)

    # ---------------- 质量标记 ----------------
    chk("质量标记", "观测级可疑数", int(obs["suspect_any"].sum()), 836)
    chk("质量标记", "观测级可疑占比%", round(obs["suspect_any"].sum() / len(obs) * 100, 2), 19.14)
    chk("质量标记", "观测级临期数", int(obs["is_expiry"].sum()), 103)
    # 商品级：同一商品只要有一条观测可疑就算可疑（与 src/quality.py 的口径一致）
    sku_any = obs.groupby(["platform", "item_id"])["suspect_any"].max()
    chk("质量标记", "商品级可疑数", int(sku_any.sum()), 97)
    chk("质量标记", "商品级可疑占比%", round(sku_any.sum() / len(sku) * 100, 2), 7.24)

    # ---------------- 敏感性三档 ----------------
    sens = read(os.path.join(ROOT, "output", "tables", "mc_sensitivity.csv"))
    s_tb = sens[sens["平台"] == "taobao"].set_index("口径")
    chk("敏感性", "全量 每100ml中位", float(s_tb.loc["全量", "每100ml中位"]), 4.5, PRICE_TOL)
    chk("敏感性", "剔除可疑 每100ml中位", float(s_tb.loc["剔除可疑", "每100ml中位"]), 4.5, PRICE_TOL)
    chk("敏感性", "保守口径 每100ml中位", float(s_tb.loc["保守口径", "每100ml中位"]), 3.76, PRICE_TOL)
    chk("敏感性", "保守口径 每100ml样本量", int(s_tb.loc["保守口径", "每100ml可算样本"]), 138)
    chk("敏感性", "全量 价格中位", float(s_tb.loc["全量", "价格中位"]), 19.98, PRICE_TOL)
    chk("敏感性", "全量 品类内商品数", int(s_tb.loc["全量", "品类内商品数"]), 893)
    chk("敏感性", "剔除可疑 价格中位", float(s_tb.loc["剔除可疑", "价格中位"]), 21.0, PRICE_TOL)
    chk("敏感性", "保守口径 价格中位", float(s_tb.loc["保守口径", "价格中位"]), 20.1, PRICE_TOL)

    # ---------------- 店铺类型 / 临期促销 ----------------
    shop = read(os.path.join(ROOT, "output", "tables", "mc_official_dealer.csv"))
    sh = shop[shop["平台"] == "taobao"].set_index("店铺类型")
    chk("店铺类型", "淘宝店名命中品牌及标识", int(sh.loc["店名命中品牌及官方类标识", "品类内商品数"]), 42)
    chk("店铺类型", "淘宝其余可识别品牌链接数", int(sh.loc["其他已识别品牌链接", "品类内商品数"]), 567)
    chk("店铺类型", "淘宝未判定商品数", int(sh.loc["未判定", "品类内商品数"]), 284)

    ep = read(os.path.join(ROOT, "output", "tables", "mc_expiry_promo.csv"))
    ep_all = ep[ep["分组"] == "全部"].set_index("促销状态")
    chk("临期促销", "促销位商品数", int(ep_all.loc["是", "品类内商品数"]), 19)
    chk("临期促销", "促销位价格中位", float(ep_all.loc["是", "价格中位"]), 11.92, PRICE_TOL)
    chk("临期促销", "非促销位商品数", int(ep_all.loc["否", "品类内商品数"]), 666)
    chk("临期促销", "非促销位价格中位", float(ep_all.loc["否", "价格中位"]), 20.36, PRICE_TOL)

    # ---------------- 同口径效应 ----------------
    eff = read(os.path.join(ROOT, "output", "tables", "mc_effect_fair.csv"))
    e = eff.set_index("效应")
    chk("效应对比", "采样时间效应", float(e.loc["采样时间效应", "离散度中位"]), 0.1197)
    chk("效应对比", "关键词选择效应", float(e.loc["关键词选择效应", "离散度中位"]), 1.0085)
    chk("效应对比", "采样时间效应样本量", int(e.loc["采样时间效应", "样本量n"]), 12)
    chk("效应对比", "关键词选择效应样本量", int(e.loc["关键词选择效应", "样本量n"]), 8)

    # ---------------- 跨平台（线索） ----------------
    cross = read(os.path.join(ROOT, "output", "tables", "mc_matched_keyword_price.csv"))
    chk("跨平台", "同关键词配对比值", float(cross["京东/淘宝"].iloc[0]), 2.671, 0.001)
    bykw = read(os.path.join(ROOT, "output", "tables", "mc_effect_fair_by_keyword.csv"))
    row = bykw[bykw["搜索词"] == "咖啡液"].iloc[0]
    jd_med = float(aq.bootstrap_median_ci(jd["price"].dropna())[0])
    chk("跨平台", "比值区间下界", round(jd_med / row["最高批次中位"], 2), 2.38, 0.01)
    chk("跨平台", "比值区间上界", round(jd_med / row["最低批次中位"], 2), 3.16, 0.01)

    # ---------------- 解析准确率（用人工真值重算） ----------------
    ev = read(os.path.join(proc, "parse_accuracy_eval.csv"))
    chk("解析准确率", "样本量", len(ev), 128)
    for name, col in [("品牌", "brand_ok"), ("规格", "spec_ok"), ("件数", "count_ok")]:
        chk("解析准确率", "%s 准确率%%" % name,
            round(float(ev[col].mean()) * 100, 2), {"品牌": 100.0, "规格": 100.0, "件数": 99.22}[name])

    # ---------------- 阶段一（淘宝基线） ----------------
    raw_rows = 0
    for p in glob.glob(os.path.join(ROOT, "data", "raw", "*.csv")):
        raw_rows += len(pd.read_csv(p, dtype=str))
    ins1 = read(os.path.join(proc, "coffee_inscope.csv"))
    for c in ["price", "price_per_100ml", "price_per_100g"]:
        ins1[c] = pd.to_numeric(ins1[c], errors="coerce")
    brands1 = ins1[ins1["brand_tier"] == "品牌"]
    bc1 = brands1["brand"].value_counts()
    share1 = bc1 / len(brands1)
    ml1 = ins1[ins1["price_per_100ml"].notna()]
    gk1 = ins1[ins1["price_per_100g"].notna()]
    chk("阶段一", "原始行数", raw_rows, 870)
    chk("阶段一", "品类内商品数", len(ins1), 229)
    chk("阶段一", "价格中位", ins1["price"].median(), 21.8, PRICE_TOL)
    chk("阶段一", "品牌层商品数", len(brands1), 171)
    chk("阶段一", "瑞幸商品数", int(bc1.get("瑞幸", 0)), 64)
    chk("阶段一", "瑞幸占品牌层%", round(bc1.iloc[0] / len(brands1) * 100, 1), 37.4)
    chk("阶段一", "CR3", round(share1.head(3).sum(), 3), 0.526)
    chk("阶段一", "HHI", int((share1 ** 2).sum() * 10000), 1642)
    chk("阶段一", "每100ml可算样本", len(ml1), 45)
    chk("阶段一", "每100ml中位", round(ml1["price_per_100ml"].median(), 2), 4.47, PRICE_TOL)
    chk("阶段一", "每100g可算样本", len(gk1), 18)
    chk("阶段一", "每100g中位", round(gk1["price_per_100g"].median(), 2), 8.5, PRICE_TOL)

    # ---------------- 阶段一复检的评级分布（防止概述数字与表漂移） ----------------
    rc = read(os.path.join(ROOT, "output", "tables", "mc_phase1_recheck.csv"))
    concl = rc[rc["指标类型"] == "结论类"]
    grades = concl["总变化评级"].value_counts().to_dict()
    chk("复检评级", "结论类指标数", len(concl), 18)
    chk("复检评级", "基本一致", int(grades.get("基本一致", 0)), 4)
    chk("复检评级", "小幅变化", int(grades.get("小幅变化", 0)), 5)
    chk("复检评级", "中等变化", int(grades.get("中等变化", 0)), 5)
    chk("复检评级", "明显变化", int(grades.get("明显变化", 0)), 4)

    # ---------------- 单位成本按商品形态分层 ----------------
    form = read(os.path.join(ROOT, "output", "tables", "mc_unit_cost_by_form.csv"))
    local = form[form["平台"] == "淘宝"].set_index("商品形态")
    chk("形态分层", "淘宝浓缩小包装可算", local.loc["浓缩小包装", "每100ml可算样本"], 99, 0)
    chk("形态分层", "淘宝浓缩小包装中位", local.loc["浓缩小包装", "每100ml中位"], 10.76, 0.001)
    fm = form[form["平台"] == "两平台合并"].set_index("商品形态")
    chk("形态分层", "浓缩小包装商品数", int(fm.loc["浓缩小包装", "品类内商品数"]), 294)
    chk("形态分层", "浓缩小包装每100ml中位", float(fm.loc["浓缩小包装", "每100ml中位"]), 10.84, PRICE_TOL)
    chk("形态分层", "浓缩小包装每100ml样本量", int(fm.loc["浓缩小包装", "每100ml可算样本"]), 108)
    chk("形态分层", "即饮瓶罐装商品数", int(fm.loc["即饮瓶罐装", "品类内商品数"]), 142)
    chk("形态分层", "即饮瓶罐装每100ml中位", float(fm.loc["即饮瓶罐装", "每100ml中位"]), 1.88, PRICE_TOL)
    chk("形态分层", "即饮瓶罐装每100ml样本量", int(fm.loc["即饮瓶罐装", "每100ml可算样本"]), 57)
    chk("形态分层", "商用大包装每100ml中位", float(fm.loc["商用大包装", "每100ml中位"]), 3.295, 1e-8)

    # ---------------- 品类边界审计 ----------------
    aud = read(os.path.join(ROOT, "output", "tables", "scope_boundary_audit.csv"))
    a_miss = aud[aud["方向"] == "漏检"].iloc[0]
    a_fp = aud[aud["口径"] == "品类内随机抽样"].iloc[0]
    chk("品类边界", "漏检候选抽样量", int(a_miss["抽样量"]), 40)
    chk("品类边界", "漏检率宽松%", float(a_miss["样本内明确错分%"]), 65.0)
    chk("品类边界", "漏检率严格%", float(a_miss["样本内含模糊错分%"]), 75.0)
    chk("品类边界", "多算随机抽样量", int(a_fp["抽样量"]), 30)
    chk("品类边界", "多算率宽松%", float(a_fp["样本内明确错分%"]), 6.7)
    chk("品类边界", "多算率严格%", float(a_fp["样本内含模糊错分%"]), 13.3)
    cand = read(os.path.join(ROOT, "output", "tables", "scope_boundary_candidates.csv"))
    chk("品类边界", "漏检候选总数", len(cand), 128)

    # ---------------- 品类边界扩展口径敏感性 ----------------
    ss = read(os.path.join(ROOT, "output", "tables", "mc_scope_boundary_sensitivity.csv"))
    ss = ss.set_index("口径")
    chk("边界敏感性", "主口径商品数", int(ss.loc["主口径：标题含咖啡液", "淘宝品类内商品数"]), 893)
    chk("边界敏感性", "主口径价格中位", float(ss.loc["主口径：标题含咖啡液", "价格中位"]), 19.98, PRICE_TOL)
    chk("边界敏感性", "全部候选情景商品数", int(ss.loc["并入全部漏检候选", "淘宝品类内商品数"]), 1019)
    chk("边界敏感性", "全部候选情景价格中位", float(ss.loc["并入全部漏检候选", "价格中位"]), 20.1, PRICE_TOL)
    chk("边界敏感性", "已标候选情景商品数", int(ss.loc["仅并入已标为属品类的漏检候选", "淘宝品类内商品数"]), 917)
    chk("边界敏感性", "主口径每100ml可算样本", int(ss.loc["主口径：标题含咖啡液", "每100ml可算样本"]), 209)
    chk("边界敏感性", "主口径每100ml中位", float(ss.loc["主口径：标题含咖啡液", "每100ml中位"]), 4.50, PRICE_TOL)
    chk("边界敏感性", "全部候选情景每100ml可算样本", int(ss.loc["并入全部漏检候选", "每100ml可算样本"]), 225)
    chk("边界敏感性", "全部候选情景每100ml中位", float(ss.loc["并入全部漏检候选", "每100ml中位"]), 4.34, PRICE_TOL)
    chk("边界敏感性", "已标候选情景价格中位", float(ss.loc["仅并入已标为属品类的漏检候选", "价格中位"]), 20.10, PRICE_TOL)
    chk("边界敏感性", "已标候选情景每100ml中位", float(ss.loc["仅并入已标为属品类的漏检候选", "每100ml中位"]), 4.44, PRICE_TOL)

    # ---------------- 解析准确率：区间、可判定行数、词典基线 ----------------
    acc = read(os.path.join(ROOT, "output", "tables", "parse_accuracy_report.csv"))
    am = acc.set_index("字段")
    chk("解析准确率", "品牌CI下界", float(am.loc["品牌", "CI95下"]), 97.09)
    chk("解析准确率", "件数准确率", float(am.loc["件数", "准确率%"]), 99.22)
    cond = read(os.path.join(ROOT, "output", "tables", "parse_accuracy_conditional.csv"))
    cm = cond.set_index("字段")
    chk("解析准确率", "品牌可判定行数", int(cm.loc["品牌", "可判定行数"]), 98)
    chk("解析准确率", "品牌弃权行数", int(cm.loc["品牌", "弃权行数"]), 30)
    chk("解析准确率", "规格可判定行数", int(cm.loc["规格", "可判定行数"]), 65)
    chk("解析准确率", "件数可判定行数", int(cm.loc["件数", "可判定行数"]), 75)
    base = read(os.path.join(ROOT, "output", "tables", "parse_accuracy_baseline.csv"))
    b0 = base.iloc[0]
    chk("解析准确率", "第一版词典准确率", float(b0["准确率%"]), 81.25)

    # ---------------- 价格稳定性的三种口径（防止数字打架） ----------------
    price_list = obs.groupby(["platform", "item_id"])["price"].apply(
        lambda s: s.dropna().unique().tolist())
    multi = price_list[price_list.apply(len) > 1]
    rel = multi.apply(lambda vs: (max(vs) - min(vs)) / min(vs) if min(vs) > 0 else 0)
    chk("价格稳定性", "全商品重复观测数", int((obs.groupby(["platform", "item_id"]).size() >= 2).sum()), 598)
    chk("价格稳定性", "全商品价格变动数", len(multi), 70)
    chk("价格稳定性", "全商品波动>30%数", int((rel > 0.3).sum()), 60)
    st = read(os.path.join(ROOT, "output", "tables", "mc_price_stability_summary.csv"))
    stv = st.set_index("指标")["值"]
    chk("价格稳定性", "品类内重复观测数", int(stv["重复观测商品数"]), 387)
    chk("价格稳定性", "品类内价格未变占比%", round(float(stv["价格未变占比"]) * 100, 1), 87.1)

    # ---------------- 文案权重与子市场分段 ----------------
    tab = os.path.join(ROOT, "output", "tables")
    dw = read(os.path.join(tab, "mc_demand_weighted.csv")).set_index("口径")
    chk("文案权重", "N加权中位", float(dw.loc["按 N 加权", "点估计(元)"]), 16.8, PRICE_TOL)
    chk("文案权重", "P×N加权中位", float(dw.loc["按 P×N 加权", "点估计(元)"]), 37.38, PRICE_TOL)
    chk("文案权重", "未加权(有付款文案子集)", float(dw.loc["有付款文案", "点估计(元)"]), 19.9, PRICE_TOL)
    chk("文案权重", "有付款文案商品数", int(dw.loc["有付款文案", "商品数"]), 731)
    chk("文案权重", "N加权样本量", int(dw.loc["按 N 加权", "商品数"]), 718)
    chk("文案权重", "P×N加权样本量", int(dw.loc["按 P×N 加权", "商品数"]), 718)
    chk("文案权重", "P×N加权分层区间宽度", float(dw.loc["按 P×N 加权", "分层区间宽度"]), 62.83, 0.01)
    chk("文案权重", "未加权分层区间宽度", float(dw.loc["全部链接", "分层区间宽度"]), 5.0, 0.05)
    chk("文案权重", "N加权分层区间宽度", float(dw.loc["按 N 加权", "分层区间宽度"]), 7.10, 0.01)
    pbd = read(os.path.join(tab, "mc_priceband_supply_vs_demand.csv")).set_index("价格带")
    chk("文案权重", "100元以上P×N权重占比%", float(pbd.loc["100元以上", "P×N权重占比%"]), 23.73, 0.001)
    chk("文案权重", "0-10元N权重占比%", float(pbd.loc["0-10元", "N权重占比%"]), 30.76, 0.001)
    chk("文案权重", "0-10元商品数占比%", float(pbd.loc["0-10元", "商品数占比%"]), 22.17, 0.001)
    sf = read(os.path.join(tab, "mc_segment_form.csv")).set_index("商品形态")
    chk("分段", "浓缩小包装商品数", int(sf.loc["浓缩小包装", "商品数"]), 274)
    chk("分段", "即饮瓶罐装商品数", int(sf.loc["即饮瓶罐装", "商品数"]), 142)
    chk("分段", "商用大包装商品数", int(sf.loc["商用大包装", "商品数"]), 122)
    chk("分段", "未判定商品数", int(sf.loc["未判定", "商品数"]), 355)
    chk("分段", "浓缩小包装每100ml", float(sf.loc["浓缩小包装", "每100ml中位"]), 10.76, PRICE_TOL)
    chk("分段", "即饮瓶罐装每100ml", float(sf.loc["即饮瓶罐装", "每100ml中位"]), 1.88, PRICE_TOL)
    chk("分段", "商用大包装每100ml", float(sf.loc["商用大包装", "每100ml中位"]), 3.295, 1e-8)
    kt = read(os.path.join(tab, "mc_segment_keyword_tiers.csv")).set_index("分段")
    chk("分段", "低价入口N权重占比%", float(kt.loc["低价入口", "N权重占比%"]), 51.16, TOL)
    chk("分段", "高价带P×N权重占比%", float(kt.loc["高价带", "P×N权重占比%"]), 36.14, TOL)
    st = read(os.path.join(tab, "mc_segment_tests.csv")).set_index("假设")
    chk("假设检验", "H1 判定", str(st.loc["H1", "判定"]), "未通过FDR")
    chk("假设检验", "H2 判定", str(st.loc["H2", "判定"]), "通过FDR")
    chk("假设检验", "H3 判定", str(st.loc["H3", "判定"]), "未通过FDR")
    chk("假设检验", "H7 判定", str(st.loc["H7", "判定"]), "通过FDR")
    hs = read(os.path.join(tab, "mc_demand_head_sensitivity.csv"))
    h5 = hs[hs["情形"] == "去掉P×N权重前 5 个商品"]
    chk("文案权重", "去掉头部5个后P×N加权中位", float(h5["P×N加权中位(元)"].iloc[0]), 28.22, PRICE_TOL)
    h20 = hs[hs["情形"] == "去掉P×N权重前 20 个商品"]
    chk("文案权重", "去掉头部20个后P×N加权中位", float(h20["P×N加权中位(元)"].iloc[0]), 23.6, PRICE_TOL)

    # ---------------- 两张效应表都必须自带「不可解释」说明（评审 M4/P1） ----------------
    # 为什么必须断言：mc_effect_comparison.csv 是读者最可能先打开的一张表，
    # 说明如果只写在 README 或另一张表里，这张表里的倍数仍是裸露数字。
    for tbl, label_ in [("mc_effect_comparison.csv", "效应对比表"),
                         ("mc_effect_fair.csv", "同口径效应表")]:
        t = read(os.path.join(ROOT, "output", "tables", tbl))
        has_col = "可比性说明" in t.columns
        joined = " ".join(str(v) for v in t.values.ravel())
        has_note = "不可解释" in joined
        chk("效应说明", "%s 有可比性说明列" % label_, 1 if has_col else 0, 1)
        chk("效应说明", "%s 含不可解释说明" % label_, 1 if has_note else 0, 1)

    # ---------------- 跨天复检 ----------------
    co = read(os.path.join(tab, "mc_crossday_overall.csv")).set_index("指标")
    chk("跨天复检", "首日唯一商品数", int(co.loc["首日唯一商品数", "值"]), 364)
    chk("跨天复检", "次日唯一商品数", int(co.loc["次日唯一商品数", "值"]), 347)
    chk("跨天复检", "两日都出现的商品数", int(co.loc["两日都出现的商品数", "值"]), 209)
    chk("跨天复检", "复现率(首日基数)", float(co.loc["复现率（首日为基数）", "值"]), 57.4, TOL)
    chk("跨天复检", "复现率(次日基数)", float(co.loc["复现率（次日为基数）", "值"]), 60.2, TOL)
    chk("跨天复检", "复检词数", int(co.loc["复检词数", "值"]), 12)
    ck = read(os.path.join(tab, "mc_crossday_by_keyword.csv"))
    tbk = ck[ck["平台"] == "淘宝"]
    chk("跨天复检", "淘宝复检词数", len(tbk), 12)
    chk("跨天复检", "逐词复现率最低%", float(tbk["复现率（次日为基数）"].min()), 40.0, TOL)
    chk("跨天复检", "逐词复现率最高%", float(tbk["复现率（次日为基数）"].max()), 72.9, TOL)

    # ---------------- 三个分类器的人工审计（评审第一优先级） ----------------
    # 为什么必须断言：这些准确率直接决定哪些结论能进结论层。
    # 店铺类型准确率只有 54%，所以「品牌层」相关表述必须带限定词；
    # 如果有人把 README 里的限定词删掉，这里会失败。
    cm = read(os.path.join(tab, "classifier_audit_metrics.csv"))
    for classifier, want in [("品类边界", 0.5143), ("商品形态", 0.74),
                             ("店铺类型", 0.54)]:
        tot = cm[(cm["分类器"] == classifier) & (cm["类别"] == "【合计】")]
        chk("分类器审计", "%s 准确率" % classifier,
            round(float(tot["精确率"].iloc[0]), 4), want, 0.0001)
    bnd_tot = cm[(cm["分类器"] == "品类边界") & (cm["类别"] == "【合计】")]
    chk("分类器审计", "品类边界样本量", int(bnd_tot["样本数"].iloc[0]), 70, 0)
    bnd_rec = cm[(cm["分类器"] == "品类边界") & (cm["类别"] == "属品类")]
    chk("分类器审计", "品类边界·属品类召回",
        round(float(bnd_rec["召回率"].iloc[0]), 4), 0.5, 0.0001)
    brand_rec = cm[(cm["分类器"] == "店铺类型") & (cm["类别"] == "品牌")]
    chk("分类器审计", "店铺类型·品牌类召回",
        round(float(brand_rec["召回率"].iloc[0]), 4), 0.4857, 0.0001)
    form_rec = cm[(cm["分类器"] == "商品形态") & (cm["类别"] == "未判定")]
    chk("分类器审计", "商品形态·未判定召回",
        round(float(form_rec["召回率"].iloc[0]), 4), 0.7, 0.0001)
    ca = read(os.path.join(tab, "classifier_audit_agreement.csv")).set_index("分类器")
    chk("分类器审计", "形态 kappa", round(float(ca.loc["商品形态", "Cohen_kappa"]), 4),
        0.9725, 0.0001)
    chk("分类器审计", "店铺类型 kappa", round(float(ca.loc["店铺类型", "Cohen_kappa"]), 4),
        0.7348, 0.0001)
    chk("分类器审计", "单列边界标签禁止计算 kappa", int("品类边界" in ca.index), 0, 0)
    # 抽样条数必须够
    for classifier, n in [("商品形态", 50), ("店铺类型", 50)]:
        s = cm[(cm["分类器"] == classifier) & (cm["类别"] == "【合计】")]
        chk("分类器审计", "%s 样本量" % classifier, int(s["样本数"].iloc[0]), n, 0)

    # ---------------- H7 留一法稳健性（评审 P6） ----------------
    # 为什么必须断言：H7 扩样前 q=0.0667 未通过、扩样后 q=0.0132 通过，
    # 判定会随样本量翻转。如果留一法显示它并不稳（H7 判定不稳定），
    # 那么 H7 不得进入 SUMMARY 结论层，也不得进入简历描述。
    h7r = read(os.path.join(tab, "mc_h7_leave_one_batch_out.csv"))
    loo = h7r[h7r["折类型"] == "留一"]
    full = h7r[h7r["折类型"] == "全样本"]
    chk("H7稳健性", "留一折数", len(loo), 15, 0)
    eff = loo[loo["是否有效折"] == "是"]
    noop = loo[loo["是否有效折"] == "否"]
    chk("H7稳健性", "有效折数", len(eff), 12, 0)
    chk("H7稳健性", "无效折数", len(noop), 3, 0)
    chk("H7稳健性", "无效折批次", ",".join(sorted(noop["留出批次"])),
        "mc_jd_s1_b01.csv,mc_taobao_s3_b10.csv,mc_taobao_s3_b11.csv")
    chk("H7稳健性", "有效折中未通过FDR折数",
        int((eff["H7_判定"] == "未通过FDR").sum()), 4, 0)
    chk("H7稳健性", "全样本行数", len(full), 1, 0)
    chk("H7稳健性", "全样本q值", round(float(full["H7_FDR_q值"].iloc[0]), 4), 0.0132, 0.0001)
    n_fail = int((loo["H7_判定"] == "未通过FDR").sum())
    chk("H7稳健性", "未通过FDR的折数", n_fail, 4, 0)
    chk("H7稳健性", "留一q值最小", round(float(loo["H7_FDR_q值"].min()), 4), 0.0001, 0.0001)
    chk("H7稳健性", "留一q值最大", round(float(loo["H7_FDR_q值"].max()), 4), 0.1459, 0.0001)
    chk("H7稳健性", "留一效应量最小", round(float(loo["H7_效应量r"].min()), 3), 0.228, 0.001)
    chk("H7稳健性", "留一效应量最大", round(float(loo["H7_效应量r"].max()), 3), 0.475, 0.001)
    ci_lo = float(full["H7_效应量r_CI95下"].iloc[0])
    ci_hi = float(full["H7_效应量r_CI95上"].iloc[0])
    chk("H7稳健性", "效应量CI下界跨零", 1 if ci_lo < 0 < ci_hi else 0, 1, 0)
    chk("H7稳健性", "效应量CI下界", ci_lo, -0.3353, 0.0001)
    chk("H7稳健性", "效应量CI上界", ci_hi, 0.6343, 0.0001)
    # H7 必须在 mc_segment_tests.csv 里仍是「通过FDR」，但文档必须写明它不稳健
    seg_tests = read(os.path.join(tab, "mc_segment_tests.csv"))
    h7 = seg_tests[seg_tests["假设"] == "H7"]
    chk("H7稳健性", "H7 原始判定为通过FDR", str(h7["判定"].iloc[0]), "通过FDR")

    # ---------------- 同口径漂移对照（评审 P5） ----------------
    dc = read(os.path.join(tab, "mc_drift_caliber.csv")).set_index("口径")
    s1b = dc.loc[[i for i in dc.index if i.startswith("S1b")][0]]
    s2r = dc.loc[[i for i in dc.index if i.startswith("S2")][0]]
    cr = dc.loc[[i for i in dc.index if i.startswith("D ")][0]]
    chk("同口径漂移", "跨天行命名为 D（与 3.8/3.9 一致）",
        1 if any(i.startswith("D 跨天") for i in dc.index) else 0, 1)
    chk("同口径漂移", "跨天行不再占用缺批次的 C",
        1 if not any(i.startswith("C 跨天") for i in dc.index) else 0, 1)
    chk("同口径漂移", "同日最早vs最晚 中位%", float(s1b["漂移绝对值中位%"]), 5.40, 0.001)
    chk("同口径漂移", "同日近邻两批 中位%", float(s2r["漂移绝对值中位%"]), 4.01, 0.01)
    chk("同口径漂移", "跨天 中位%", float(cr["漂移绝对值中位%"]), 12.46, 0.01)
    chk("同口径漂移", "跨天 中位%", float(cr["漂移中位%"]), -12.46, 0.01)
    chk("同口径漂移", "跨天词数", int(cr["词数"]), 12, 0)
    # 旧口径行必须明确标注「口径不同」
    old_row = dc.loc[[i for i in dc.index if i.startswith("旧口径")][0]]
    chk("同口径漂移", "旧口径行标注口径不同", 1 if "口径不同" in str(old_row["度量口径"]) else 0, 1)
    chk("同口径漂移", "旧口径 中位%", float(old_row["漂移绝对值中位%"]), 10.9, 0.01)

    # ---------------- 四组分离对照（评审 P9） ----------------
    sep = read(os.path.join(tab, "mc_effect_separation.csv")).set_index("对比组")
    for gid in ["A", "B", "C", "D"]:
        chk("分离对照", "存在对比组 %s" % gid, 1 if gid in sep.index else 0, 1)
    a_row = sep.loc["A"]
    d_row = sep.loc["D"]
    chk("分离对照", "A组漂移中位%", float(a_row["逐词价格中位漂移绝对值中位%"]), 4.01, 0.01)
    chk("分离对照", "D组漂移中位%", float(d_row["逐词价格中位漂移绝对值中位%"]), 12.46, 0.01)
    chk("分离对照", "A组可比词数", int(a_row["可比词数"]), 12, 0)
    chk("分离对照", "D组可比词数", int(d_row["可比词数"]), 12, 0)
    chk("分离对照", "A组复现率前侧", float(a_row["复现率（前侧为基数）"]), 91.4, TOL)
    chk("分离对照", "A组复现率后侧", float(a_row["复现率（后侧为基数）"]), 92.7, TOL)
    chk("分离对照", "D组复现率前侧", float(d_row["复现率（前侧为基数）"]), 57.4, TOL)
    chk("分离对照", "D组复现率后侧", float(d_row["复现率（后侧为基数）"]), 60.2, TOL)
    # B/C 在 15:30 批次落地前必须明确写「缺批次，尚未采集」，不许留空
    for gid in ["B", "C"]:
        note = str(sep.loc[gid, "说明"])
        chk("分离对照", "%s 组标注缺批次" % gid, 1 if "缺批次，尚未采集" in note else 0, 1)
        chk("分离对照", "%s 组无数字（不臆造）" % gid,
            1 if pd.isna(sep.loc[gid, "逐词价格中位漂移绝对值中位%"]) else 0, 1)

    # ---------------- 多天固定 12 词面板（7 个采样日，见 3.9） ----------------
    mp = read(os.path.join(tab, "mc_multiday_pairs.csv")).set_index("组别")
    mw = read(os.path.join(tab, "mc_multiday_waves.csv"))
    chk("跨天面板", "两两对照组数", len(mp), 36, 0)
    chk("跨天面板", "淘宝对照组数", int((mp["平台"] == "淘宝").sum()), 21, 0)
    chk("跨天面板", "京东对照组数", int((mp["平台"] == "京东").sum()), 15, 0)
    chk("跨天面板", "面板波次数", len(mw), 13, 0)
    chk("跨天面板", "面板采样日数", int(mw["采样日"].nunique()), 7, 0)
    chk("跨天面板", "淘宝波次数", int((mw["平台"] == "淘宝").sum()), 7, 0)
    chk("跨天面板", "京东波次数", int((mw["平台"] == "京东").sum()), 6, 0)
    for gid in ["A", "D", "E", "F", "G", "H", "JD"]:
        chk("跨天面板", "存在组 %s" % gid, 1 if gid in mp.index else 0, 1)
    for gid in ["A", "D"]:
        chk("跨天面板", "%s 组漂移与分离表一致" % gid,
            1 if abs(float(mp.loc[gid, "逐词价格中位漂移绝对值中位%"]) -
                     float(sep.loc[gid, "逐词价格中位漂移绝对值中位%"])) < 1e-9 else 0, 1)
    for gid, want in [("H", 8.14), ("E", 35.25), ("F", 55.37), ("G", 53.82), ("JD", 12.47)]:
        chk("跨天面板", "%s 组逐词中位漂移绝对值中位%%" % gid,
            float(mp.loc[gid, "逐词价格中位漂移绝对值中位%"]), want, 0.01)
    for gid, v1, v2 in [("E", 28.6, 31.8), ("F", 29.7, 31.5), ("G", 30.4, 31.8),
                        ("JD", 59.2, 58.2)]:
        chk("跨天面板", "%s 组复现率前侧" % gid, float(mp.loc[gid, "复现率（前侧为基数）"]), v1, TOL)
        chk("跨天面板", "%s 组复现率后侧" % gid, float(mp.loc[gid, "复现率（后侧为基数）"]), v2, TOL)
    chk("跨天面板", "F 组词数", int(mp.loc["F", "词数"]), 12, 0)
    chk("跨天面板", "E 组时刻差小时", float(mp.loc["E", "时刻差小时"]), 1.0, 0.05)
    chk("跨天面板", "F 组匹配商品数", int(mp.loc["F", "两批都出现的商品数"]), 103, 0)
    chk("跨天面板", "F 组匹配商品相对变化绝对值中位%",
        float(mp.loc["F", "匹配商品相对变化绝对值中位%"]), 0.0, 0.001)
    chk("跨天面板", "E 组逐词中位漂移中位%",
        float(mp.loc["E", "逐词价格中位漂移中位%"]), 34.55, 0.01)
    chk("跨天面板", "G 组逐词中位漂移中位%",
        float(mp.loc["G", "逐词价格中位漂移中位%"]), 53.82, 0.01)
    chk("跨天面板", "JD 组词数", int(mp.loc["JD", "词数"]), 6, 0)
    chk("跨天面板", "京东组漂移中位%",
        float(mp.loc["JD", "逐词价格中位漂移中位%"]), -12.47, 0.01)
    tw17 = mw[(mw["平台"] == "淘宝") & (mw["标签"] == "12-17 15:31")]
    chk("跨天面板", "12-17 淘宝唯一商品数", int(tw17["唯一商品数"].iloc[0]), 327, 0)
    chk("跨天面板", "12-17 淘宝广告位占比%", float(tw17["广告位占比%"].iloc[0]), 66.9, TOL)
    chk("跨天面板", "12-17 淘宝品类内价格中位", float(tw17["品类内价格中位"].iloc[0]), 20.9, 0.02)
    tw18 = mw[(mw["平台"] == "淘宝") & (mw["标签"] == "12-18 16:08")]
    tw19 = mw[(mw["平台"] == "淘宝") & (mw["标签"] == "12-19 15:39")]
    jd22 = mw[(mw["平台"] == "京东") & (mw["标签"] == "12-22 10:03")]
    chk("跨天面板", "12-18 淘宝唯一商品数", int(tw18["唯一商品数"].iloc[0]), 307, 0)
    chk("跨天面板", "12-18 淘宝广告位占比%", float(tw18["广告位占比%"].iloc[0]), 65.9, TOL)
    chk("跨天面板", "12-18 淘宝品类内价格中位", float(tw18["品类内价格中位"].iloc[0]), 16.33, 0.02)
    chk("跨天面板", "12-19 淘宝唯一商品数", int(tw19["唯一商品数"].iloc[0]), 323, 0)
    chk("跨天面板", "12-19 淘宝广告位占比%", float(tw19["广告位占比%"].iloc[0]), 61.0, TOL)
    chk("跨天面板", "12-19 淘宝品类内价格中位", float(tw19["品类内价格中位"].iloc[0]), 17.74, 0.02)
    chk("跨天面板", "12-22 京东唯一商品数", int(jd22["唯一商品数"].iloc[0]), 116, 0)
    chk("跨天面板", "12-22 京东广告位占比%", float(jd22["广告位占比%"].iloc[0]), 21.9, TOL)
    chk("跨天面板", "12-22 京东品类内价格中位", float(jd22["品类内价格中位"].iloc[0]), 39.0, 0.02)
    tb23 = mw[(mw["平台"] == "淘宝") & (mw["标签"] == "12-23 11:22")]
    jd23 = mw[(mw["平台"] == "京东") & (mw["标签"] == "12-23 11:24")]
    chk("跨天面板", "12-23 淘宝唯一商品数", int(tb23["唯一商品数"].iloc[0]), 352, 0)
    chk("跨天面板", "12-23 淘宝广告位占比%", float(tb23["广告位占比%"].iloc[0]), 64.8, TOL)
    chk("跨天面板", "12-23 淘宝品类内价格中位", float(tb23["品类内价格中位"].iloc[0]), 18.9, 0.02)
    chk("跨天面板", "12-23 京东唯一商品数", int(jd23["唯一商品数"].iloc[0]), 122, 0)
    chk("跨天面板", "12-23 京东广告位占比%", float(jd23["广告位占比%"].iloc[0]), 20.6, TOL)
    chk("跨天面板", "12-23 京东品类内价格中位", float(jd23["品类内价格中位"].iloc[0]), 40.0, 0.02)
    for gid, drift, r1, r2 in [("TB-16", 26.74, 68.2, 72.6), ("TB-17", 24.24, 57.5, 58.2),
                               ("TB-19", 16.02, 65.5, 62.2), ("TB-05", 21.90, 23.1, 26.0),
                               ("TB-04", 17.05, 27.5, 32.6), ("JD-04", 19.10, 61.7, 63.8),
                               ("TB-18", 5.47, 68.5, 63.6), ("JD-15", 6.18, 71.6, 68.0),
                               ("TB-06", 30.50, 27.7, 28.7), ("TB-11", 33.92, 31.1, 30.7),
                               ("TB-15", 32.31, 30.7, 29.8), ("TB-20", 30.21, 72.6, 63.4),
                               ("TB-21", 31.23, 61.3, 56.2), ("JD-05", 25.97, 54.2, 53.3),
                               ("JD-09", 29.14, 54.1, 54.1), ("JD-12", 9.20, 60.7, 60.7),
                               ("JD-14", 14.00, 62.0, 61.5)]:
        chk("跨天面板", "%s 组逐词中位漂移绝对值中位%%" % gid,
            float(mp.loc[gid, "逐词价格中位漂移绝对值中位%"]), drift, 0.01)
        chk("跨天面板", "%s 组复现率前侧" % gid, float(mp.loc[gid, "复现率（前侧为基数）"]), r1, TOL)
        chk("跨天面板", "%s 组复现率后侧" % gid, float(mp.loc[gid, "复现率（后侧为基数）"]), r2, TOL)
    chk("跨天面板", "TB-16 逐词中位漂移中位%",
        float(mp.loc["TB-16", "逐词价格中位漂移中位%"]), -26.74, 0.01)
    chk("跨天面板", "TB-17 逐词中位漂移中位%",
        float(mp.loc["TB-17", "逐词价格中位漂移中位%"]), -24.24, 0.01)
    chk("跨天面板", "TB-16 匹配商品数", int(mp.loc["TB-16", "两批都出现的商品数"]), 223, 0)
    chk("跨天面板", "TB-17 匹配商品数", int(mp.loc["TB-17", "两批都出现的商品数"]), 188, 0)
    chk("跨天面板", "TB-18 匹配商品数", int(mp.loc["TB-18", "两批都出现的商品数"]), 224, 0)
    chk("跨天面板", "TB-06 匹配商品数", int(mp.loc["TB-06", "两批都出现的商品数"]), 101, 0)
    chk("跨天面板", "TB-11 匹配商品数", int(mp.loc["TB-11", "两批都出现的商品数"]), 108, 0)
    chk("跨天面板", "TB-15 匹配商品数", int(mp.loc["TB-15", "两批都出现的商品数"]), 105, 0)
    chk("跨天面板", "TB-20 匹配商品数", int(mp.loc["TB-20", "两批都出现的商品数"]), 223, 0)
    chk("跨天面板", "TB-21 匹配商品数", int(mp.loc["TB-21", "两批都出现的商品数"]), 198, 0)
    chk("跨天面板", "JD-15 匹配商品数", int(mp.loc["JD-15", "两批都出现的商品数"]), 83, 0)
    chk("跨天面板", "JD-13 逐词中位漂移绝对值中位%",
        float(mp.loc["JD-13", "逐词价格中位漂移绝对值中位%"]), 9.49, 0.01)

    # 构成对照（换血 vs 广告位）：F = 12-15→12-17、N = 12-14→12-19、J = 京东 12-15→12-22、
    # T = 淘宝 12-17→12-23、K = 京东 12-22→12-23
    # 数字全部可从原始批次重算
    sup = read(os.path.join(tab, "mc_multiday_shift_support.csv")).set_index(["对照", "指标"])
    for gid, key, want in [("F", "12-17 匹配商品观测行数", 168), ("F", "12-17 匹配商品行价格中位", 12.80),
                           ("F", "12-17 新换入商品数", 224), ("F", "12-17 新换入商品观测行数", 412),
                           ("F", "12-17 新换入商品行价格中位", 25.90), ("F", "12-17 广告位行占比", 66.9),
                           ("F", "12-17 广告位唯一商品占比", 65.1), ("F", "12-15 广告位行占比", 47.3),
                           ("F", "12-17 观测行价格中位", 20.80),
                           ("F", "12-17 重加权后价格加权中位", 18.90),
                           ("F", "12-15 观测行价格中位", 15.80),
                           ("N", "12-19 匹配商品观测行数", 136), ("N", "12-19 匹配商品行价格中位", 13.50),
                           ("N", "12-19 新换入商品数", 239), ("N", "12-19 新换入商品观测行数", 444),
                           ("N", "12-19 新换入商品行价格中位", 19.85), ("N", "12-19 广告位行占比", 61.0),
                           ("N", "12-19 广告位唯一商品占比", 56.3), ("N", "12-14 广告位行占比", 38.9),
                           ("N", "12-19 观测行价格中位", 16.74),
                           ("N", "12-19 重加权后价格加权中位", 15.52),
                           ("N", "12-14 观测行价格中位", 17.60),
                           ("J", "JD 12-22 匹配商品观测行数", 265), ("J", "JD 12-22 匹配商品行价格中位", 37.05),
                           ("J", "JD 12-22 新换入商品数", 42), ("J", "JD 12-22 新换入商品观测行数", 95),
                           ("J", "JD 12-22 新换入商品行价格中位", 54.24), ("J", "JD 12-22 广告位行占比", 21.9),
                           ("J", "JD 12-22 广告位唯一商品占比", 25.9), ("J", "JD 12-15 广告位行占比", 18.6),
                           ("J", "JD 12-22 观测行价格中位", 40.00),
                           ("J", "JD 12-22 重加权后价格加权中位", 39.90),
                           ("J", "JD 12-15 观测行价格中位", 35.90),
                           ("T", "12-23 匹配商品观测行数", 408), ("T", "12-23 匹配商品行价格中位", 19.54),
                           ("T", "12-23 新换入商品数", 128), ("T", "12-23 新换入商品观测行数", 169),
                           ("T", "12-23 新换入商品行价格中位", 17.59), ("T", "12-23 广告位行占比", 64.8),
                           ("T", "12-23 广告位唯一商品占比", 60.8), ("T", "12-17 广告位行占比", 66.9),
                           ("T", "12-23 观测行价格中位", 17.98),
                           ("T", "12-23 重加权后价格加权中位", 18.90),
                           ("T", "12-17 观测行价格中位", 20.80),
                           ("K", "JD 12-23 匹配商品观测行数", 284), ("K", "JD 12-23 匹配商品行价格中位", 40.00),
                           ("K", "JD 12-23 新换入商品数", 39), ("K", "JD 12-23 新换入商品观测行数", 76),
                           ("K", "JD 12-23 新换入商品行价格中位", 55.90), ("K", "JD 12-23 广告位行占比", 20.6),
                           ("K", "JD 12-23 广告位唯一商品占比", 26.2), ("K", "JD 12-22 广告位行占比", 21.9),
                           ("K", "JD 12-23 观测行价格中位", 43.90),
                           ("K", "JD 12-23 重加权后价格加权中位", 43.90),
                           ("K", "JD 12-22 观测行价格中位", 40.00)]:
        chk("构成对照", "%s/%s" % (gid, key), float(sup.loc[(gid, key), "数值"]), want, 0.02)

    # ---------------- 规格归一（评审 P7） ----------------
    sp = read(os.path.join(tab, "mc_crossday_spec_normalized.csv"))
    spec_rows = sp[sp["口径"].astype(str).str.contains("规格归一")]
    chk("规格归一", "有规格归一口径行", len(spec_rows), 1, 0)
    if len(spec_rows):
        base_row = sp[sp["口径"].astype(str).str.contains("全部商品")].iloc[0]
        norm_row = spec_rows.iloc[0]
        chk("规格归一", "D 组共同链接", int(base_row["可比商品数"]), 209, 0)
        chk("规格归一", "整件量与件数一致", int(norm_row["可比商品数"]), 51, 0)
        chk("规格归一", "其中展示价变动", int(norm_row["价格变过的数量"]), 17, 0)
        strict = sp[sp["口径"].str.contains("其中件数明确")].iloc[0]
        chk("规格归一", "其中件数明确", int(strict["可比商品数"]), 22, 0)
        chk("规格归一", "件数明确且展示价变化", int(strict["价格变过的数量"]), 4, 0)

    import verify_evidence
    verify_evidence.check_data(chk, tb, obs, ROOT)
    verify_evidence.check_documents(chk, ROOT, count_list_mismatches)
    for filename, valid in build_readme.check_documents().items():
        chk("文档生成", filename, int(valid), 1, 0)

    failed = [c for c in CHECKS if not c[4]]
    print("=" * 66)
    print("README 数字校验：共 %d 项，不一致 %d 项" % (len(CHECKS), len(failed)))
    print("=" * 66)
    if failed:
        cur = None
        for section, name, got, want, _ in failed:
            if section != cur:
                print("\n[%s]" % section)
                cur = section
            print("  ✗ %s: 实际 %s / 文档写 %s" % (name, got, want))
        print()
        print("请核对原始记录、计算逻辑和发布说明，确认变更原因后再调整快照。")
        return 1
    print("已登记的数据断言、文档生成块和表述约束通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
