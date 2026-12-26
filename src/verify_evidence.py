"""发布范围内的跨表契约。对照原始结果与等式，避免仅检查数字是否在某处出现。"""
from itertools import combinations
from pathlib import Path
import re

import numpy as np
import pandas as pd


def check_data(chk, tb, obs, root):
    tables = Path(root) / "output" / "tables"

    def read(stem):
        return pd.read_csv(tables / (stem + ".csv"), encoding="utf-8-sig")

    def exact(group, metric, actual, expected):
        chk(group, metric, actual, expected, 0)

    # 独立于 analyze.price_band，用左闭右开分箱复算。
    bounds = [0, 10, 20, 30, 50, 100, np.inf]
    labels = ["0-10元", "10-20元", "20-30元", "30-50元", "50-100元", "100元以上"]
    bands = pd.cut(tb.price, bounds, right=False, labels=labels)
    expected = obs.loc[obs.platform.eq("taobao")].groupby("item_id").price.median()
    exact("价格对账", "展示价与原始行中位不符", int((tb.price - tb.item_id.map(expected)).abs().gt(1e-9).sum()), 0)
    exact("价格对账", "链接价格带不符", int(bands.ne(tb.price_band).sum()), 0)
    shifts = read("mc_priceband_reconciliation")
    old = pd.cut(tb.first_price, bounds, right=False, labels=labels)
    exact("价格对账", "跨档 ID", sorted(shifts.item_id), sorted(tb.loc[bands.ne(old), "item_id"]))
    for name, n in [("未跨20元", 6), ("移入20元以下", 7), ("移出20元以下", 2)]:
        exact("价格对账", name, shifts.cross_20.eq(name).sum(), n)
    exact("价格对账", "跨档涉及展示行", shifts.observations.sum(), 211)
    scenarios = read("mc_price_threshold").set_index("口径")
    for key, size, count in [("首次展示价", 893, 443), ("链接中位价", 893, 448),
                             ("剔除任一质量标记", 815, 396), ("再剔除临期及首次为广告位", 611, 304),
                             ("仅首次为非广告位", 668, 339)]:
        row = scenarios.loc[key]
        exact("价格对账", key + "分母", row["链接数"], size)
        exact("价格对账", key + "分子", row["低于20元"], count)
        exact("价格对账", key + "占比", row["低于20元占比%"], round(100 * count / size, 2))
    exposure = read("mc_price_bounds").set_index("阈值元")
    exact("选价范围", "低于 20 元", exposure.loc[20, ["每次均低于", "两侧都出现", "没有低于",
          "至少一次低于", "首次与中位分处两侧"]].astype(int).tolist(), [426, 27, 440, 453, 9])
    varying = read("mc_price_variation")
    exact("选价范围", "出现多个展示价", len(varying), 50)
    exact("选价范围", "中位展示价未出现过", varying["中位数曾展示"].eq(0).sum(), 6)
    band_table = read("mc_priceband_supply_vs_demand").set_index("价格带")
    for band in labels:
        group = tb[bands == band]
        r = band_table.loc[band]
        exact("权重对账", band + "链接数", r["商品数"], len(group))
        exact("权重对账", band + "有文案", r["有付款文案商品数"], group.pay_min.notna().sum())
        exact("权重对账", band + "正权重", r["正权重链接数"], group.pay_min.gt(0).sum())
        exact("权重对账", band + "N", r["N合计"], group.pay_min.sum())
        chk("权重对账", band + "P×N", r["P×N合计"], (group.price * group.pay_min).sum(), 0.0051)
    weights = read("mc_demand_weighted").set_index("口径")
    for definition in ["正权重等权", "按 N 加权", "按 P×N 加权"]:
        exact("权重对账", definition + "分母", weights.loc[definition, "商品数"], int(tb.pay_min.gt(0).sum()))
    exact("权重对账", "0 人付款", tb.pay_min.eq(0).sum(), 13)
    exact("权重对账", "看过文案", tb.view_min.notna().sum(), 94)
    exact("权重对账", "裸计数当作人数", obs.loc[obs.sales_kind.ne("付款"), "pay_min"].notna().sum(), 0)
    queue = read("mc_price_review")
    exact("核价清单", "链接数", queue.item_id.nunique(), 56)
    exact("核价清单", "候选组", queue.groupby(["brand", "spec_value", "spec_unit", "unit_count", "total_ml", "boxes"]).ngroups, 15)
    case = queue[queue.brand.eq("瑞幸") & queue.spec_value.eq(18) & queue.unit_count.eq(32)]
    exact("核价清单", "案例五价", sorted(case.price), [7.48, 7.48, 8.5, 52.8, 54.22])
    exact("核价清单", "标称毫升量", set(case.total_ml.astype(int)), {576})
    exact("核价清单", "未填真实核价结果", queue.review_status.str.startswith("待核").sum(), len(queue))

    exact("核价清单", "筛选过程", read("mc_review_filter")["保留链接数"].tolist(), [893, 609, 87, 56])
    packs = read("mc_pack_audit").set_index("item_id")
    exact("核价清单", "双盒件数", packs.loc[1073901645166, "unit_count"], 60)
    exact("核价清单", "双盒毫升", packs.loc[1073901645166, "total_ml"], 1080)
    exact("核价清单", "同店低价标题", len(case.loc[case.price.eq(7.48), ["shop_clean", "title"]].drop_duplicates()), 1)
    follow = read("mc_review_followup").set_index("item_id")
    visits = read("mc_review_waves")
    history = read("mc_review_trace")
    exact("候选复检", "链接集合", sorted(follow.index), sorted(queue.item_id))
    exact("候选复检", "后续波次", visits["批次文件"].nunique(), 6)
    exact("候选复检", "后续采样日", visits["波次开始"].str[:10].nunique(), 5)
    exact("候选复检", "链接与波次组合", len(visits.drop_duplicates(["item_id", "批次文件"])), 336)
    covered = set(follow.index[follow["复采原词数"].gt(0)])
    target = set(follow.index) - covered
    exact("候选复检", "复采过原词的链接", len(covered), 16)
    exact("候选复检", "低价两条均缺原词", len(set(case.loc[case.price.eq(7.48), "item_id"]) & target), 2)
    old = history.loc[history["阶段"].eq("基线")]
    later = history.loc[history["阶段"].eq("复检")]
    exact("候选复检", "基线记录", len(old), 210)
    exact("候选复检", "后续记录", len(later), 43)
    same = set(zip(old.item_id, old.keyword)) & set(zip(later.item_id, later.keyword))
    recaptured, repeated = set(later.item_id), {i for i, _ in same}
    exact("候选复检", "原词再见", len(repeated), 7)
    exact("候选复检", "仅其他词且原词有复采", len((recaptured - repeated) & covered), 3)
    exact("候选复检", "未命中但复采过原词", len(covered - recaptured), 6)
    exact("候选复检", "原词未采而仅其他词命中", len(recaptured & target), 0)
    p = old[old.item_id.isin(target) & old.page.eq(1)]
    words = {word: set(g.item_id) for word, g in p.groupby("keyword")}
    a, b = "咖啡液 18ml", "咖啡液 200ml"
    exact("补搜", "逐词与重复", [len(words[a]), len(words[b]), len(words[a] & words[b])], [12, 13, 1])
    exact("补搜", "来自同一批", sorted(p.loc[p.keyword.isin([a, b]), "source_file"].unique().tolist()),
          ["mc_taobao_s2_b03.csv"])
    for n, expected_count, best, ties in [(1, 16, 13, 1), (2, 120, 24, 1), (3, 560, 29, 2)]:
        sizes = [len(set().union(*(words[k] for k in keys))) for keys in combinations(words, n)]
        exact("补搜", f"{n} 词组合数与并列解", [len(sizes), max(sizes), sizes.count(max(sizes))],
              [expected_count, best, ties])

    def unique_count(ids):
        rows = queue[queue.item_id.isin(ids)]
        return len(rows.dropna(subset=["shop_clean"]).drop_duplicates(["shop_clean", "title"])) + int(
            rows.shop_clean.isna().sum())

    exact("补搜", "同店同标题合并", [unique_count(words[a] | words[b]), unique_count(target)], [22, 38])
    double = later[later.item_id.eq(983368036129) & later.source_file.eq("mc_taobao_20261218_cron01.csv")]
    exact("复检多价", "记录号", double.csv_record.tolist(), [268, 379])
    exact("复检多价", "两次搜索", double.keyword.tolist(), ["咖啡液 家用", "浓缩咖啡液"])
    exact("复检多价", "秒差", pd.to_datetime(double.collected_at).diff().iloc[1].total_seconds(), 19)
    exact("复检多价", "逐次报价", double.price.tolist(), [47.8, 8.5])
    chk("复检多价", "中位数", double.price.median(), 28.15, 1e-8)
    exact("复检多价", "未出现的中位数", double.price.eq(28.15).sum(), 0)

    replay = read("mc_review_replay")
    top = replay[replay["基线并列最优"].eq("是")]
    exact("固定词回放", "完整的组合与波次", len(replay.drop_duplicates(["批次文件", "搜索词甲", "搜索词乙"])), 462)
    exact("固定词回放", "并列最优两组", len(top.drop_duplicates(["搜索词甲", "搜索词乙"])), 2)
    exact("固定词回放", "全词序列", top.drop_duplicates("批次文件")["全部词命中"].tolist(), [14, 9, 10, 2, 1, 1, 0])
    exact("固定词回放", "两词逐波次", top["两词命中"].tolist(), [12, 12, 6, 6, 7, 7, 0, 0, 0, 1, 1, 0, 0, 0])
    exact("固定词回放", "两词逐波次再见", top["其中基线两词也命中"].tolist(),
          [12, 12, 4, 5, 5, 5, 0, 0, 0, 1, 1, 0, 0, 0])

    pairs = read("mc_multiday_pairs")
    waves = read("mc_multiday_waves")
    linked = read("mc_multiday_composition")
    diag = read("mc_multiday_sensitivity").set_index("对照号")
    catalog = read("mc_multiday_eligibility")
    exact("波次准入", "完整通过的波次", sorted(catalog.loc[catalog["进入面板"].eq("是"), "批次文件"]),
          sorted(waves["批次文件"]))
    expected_pairs = [pair for _, g in waves.groupby("平台") for pair in combinations(
        g.sort_values("首条时间")["批次文件"], 2)]
    exact("波次准入", "按文件名完整配对", sorted(zip(pairs["前侧批次"], pairs["后侧批次"])), sorted(expected_pairs))
    exact("构成对账", "每对两个范围", len(linked), 2 * len(pairs))
    exact("构成对账", "诊断对应全部对照", sorted(diag.index), sorted(pairs["对照号"]))
    for _, pair in pairs.iterrows():
        pid = pair["对照号"]
        rows = linked[linked["对照号"].eq(pid)]
        exact("构成对账", pid + "范围", sorted(rows["范围"]), sorted(["完整结果页", "标题含咖啡液"]))
        r = rows.loc[rows["范围"].eq("完整结果页")].iloc[0]
        for source, target in [("共同ID数", "两批都出现的商品数"), ("前侧ID数", "前侧唯一商品数"),
                               ("后侧ID数", "后侧唯一商品数"), ("展示价变动ID数", "匹配展示价变化ID数"),
                               ("绝对变化超30%ID数", "匹配商品变化>30%的数量")]:
            exact("构成对账", pid + source, r[source], pair[target])
        exact("构成对账", pid + "逐词漂移", diag.loc[pid, "逐词绝对漂移中位%"], pair["逐词价格中位漂移绝对值中位%"])
        for _, row in rows.iterrows():
            label = pid + " " + row["范围"]
            for side in ["前侧", "后侧"]:
                exact("构成对账", label + side, row["共同ID数"] + row["仅" + side + "ID数"], row[side + "ID数"])
            exact("构成对账", label + "涨跌", row["展示价上升ID数"] + row["展示价下降ID数"], row["展示价变动ID数"])
            if row["共同ID数"]:
                chk("构成对账", label + "三段合计", row["全前到共同前"] + row["共同前到共同后"] + row["共同后到全后"],
                    row["全后中位"] - row["全前中位"], 1e-8)
            exact("构成对账", label + "逐项差中位", row["共同ID逐项差中位"], 0)
    pages = read("mc_page_overlap")
    jd = pages[pages["批次文件"].isin(waves["批次文件"])]
    for col, n in [("第二页ID数", 1080), ("两页重复ID数", 1046), ("第二页新增ID数", 34)]:
        exact("翻页核查", col, jd[col].sum(), n)
    exact("翻页核查", "无新增的词与波次组合", jd["第二页新增ID数"].eq(0).sum(), 17)
    exact("规格核查", "D 可比较整件量", diag.loc["TB-01", "标称规格一致ID数"], 51)
    exact("规格核查", "D 有明确件数", diag.loc["TB-01", "其中件数明确ID数"], 22)
    family = read("mc_segment_tests")
    exact("检验", "假设族", family["假设"].tolist(), [f"H{i}" for i in range(1, 8)])
    exact("检验", "H3 和文案对照同样本", family.set_index("假设").loc["H3", "样本量"], 718)
    exact("检验", "完整精度判定", family["FDR_q值"].lt(0.05).equals(family["判定"].eq("通过FDR")), True)
    exact("检验", "极小 q 不提前舍零", family["FDR_q值"].gt(0).all(), True)
    parse = read("parse_accuracy_report").set_index("字段")
    exact("解析", "件数正确数", parse.loc["件数", "正确数"], 126)
    exact("解析", "件数 Wilson 下界", parse.loc["件数", "CI95下"], 94.48)
    exact("解析", "件数 Wilson 上界", parse.loc["件数", "CI95上"], 99.57)


TEXT_RULES = {
    "README.md": [
        ("## 7.48 元", "先不跟价", "核价清单", "结算价"),
        ("## 只能再搜", "120 种", "24/40", "22/38", "同一批次", "无法预测", "66 种组合", "4 个、5 个", "不含上面建议补搜"),
        ("## 为什么不能", "983368036129", "19 秒", "47.80", "8.50", "28.15", "不能填进到手价栏"),
        ("## 20 元", "47.70%", "50.73%", "426 个", "27 个", "440 个", "7 个移入", "2 个移出", "6 个在其他档位间变化"),
        ("## 数据边界", "4,367 条展示", "1,340 个链接", "淘宝 893 个、京东 21 个",
         "统计周期未知", "718 个为正", "19.90 元", "16.80 元", "7 个采样日、13 个波次、36 对",
         "1,046 条", "无法分开日期和时刻", "37/50", "27/50", "36/70", "仅一列标注"),
        ("## 复现", "python run_pipeline.py --check"),
    ],
    "SUMMARY.md": [
        ("## 先查", "7.48 元到 54.22 元", "待核"),
        ("## 复检没找到", "40 个", "24 个 ID", "同一批次"),
        ("## 读数边界", "淘宝 893", "京东仅 21", "103 个共同链接中有 30 个",
         "只有 28 个", "周期未知"),
    ],
    "docs/INTERVIEW_QA.md": [
        ("### 4.", "609 个", "87 个", "60 颗", "56 个"),
        ("### 8.", "虚构示例", "49.48 元", "90 组"),
        ("### 9.", "120 种", "24/40", "同一批"),
        ("### 11.", "19 秒", "28.15 元"),
        ("### 5.", "448/893", "396/815"),
        ("### 14.", "718", "16.80", "37.38", "敏感性"),
        ("### 22.", "51 个", "22 个", "4 个"),
        ("### 26.", "12 个", "4 个", "不把这条写进选品建议"),
    ],
    "docs/RESUME_BULLETS.md": [
        ("## 店铺", "15 组、56 个待核价链接", "15 个跨档链接", "模拟数据", "120 种双词组合", "24 个 ID"),
        ("## 数据", "4,367", "7 个采样日", "13 个波次", "36 对"),
    ],
    "docs/METHODS.md": [
        ("### 2.6", "126/128", "94.48%–99.57%", "单列标注"),
        ("### 2.7", "26/40", "无法推回全体召回率"),
        ("### 3.6", "探索数据后确定", "0.0109", "−0.3308 至 0.6362", "12 折", "4 折"),
        ("### 3.7", "41 个相邻对", "19 对", "8 个不同词"),
        ("### 3.8", "51 个", "158 个"),
        ("### 3.10", "210 行", "43 行", "24/40", "22/38", "29/40", "同一批次"),
        ("### 3.11", "虚构示例", "49.48", "4.99", "10 组"),
        ("### 3.9", "−2.28、−1.59、+6.97", "未固定相同广告位"),
    ],
}
STALE = ("付款件数下界", "金额加权中位", "最接近钱花在哪", "商品上线至今累计",
         "只需跟价", "主要来自换血", "全部规格一致", "规格归一后过滤掉的商品数：0",
         "近似纯天效应", "纯时刻效应", "同日噪声下限", "12-17 是一次性异常",
         "真实调价率为", "人际一致性达", "分两次独立判读", "只采一个时点就能分离")


def text_errors(filename, text):
    """限定词和数据必须同处对应章节，其他段落碰巧出现相同数字不算。"""
    issues = []
    for heading, *required in TEXT_RULES[filename]:
        depth = len(heading.split(" ", 1)[0])
        boundaries = list(re.finditer(r"^#{1," + str(depth) + r"} .*$", text, re.M))
        selected = [i for i, m in enumerate(boundaries) if m.group().startswith(heading)]
        if len(selected) != 1:
            issues.append(heading + " 标题缺失或重复")
            continue
        i = selected[0]
        section = text[boundaries[i].end():boundaries[i+1].start() if i + 1 < len(boundaries) else len(text)]
        for phrase in required:
            if phrase not in section:
                issues.append(heading + " 缺少 " + phrase)
    if filename == "docs/INTERVIEW_QA.md":
        if re.findall(r"^### (\d+)\.", text, re.M) != [str(i) for i in range(1, 28)]:
            issues.append("问题编号不连续")
    if filename in {"SUMMARY.md", "docs/RESUME_BULLETS.md"} and re.search(r"\bH7\b", text):
        issues.append("H7 不应进入简报或简历")
    return issues + [f"陈旧说法 {s}" for s in STALE if s in text]


def check_documents(chk, root, list_mismatches):
    for name in TEXT_RULES:
        text = (Path(root) / name).read_text(encoding="utf-8")
        problems = text_errors(name, text)
        chk("文档限定语", name, problems, [])
        chk("数量词", name, list_mismatches(text.splitlines()), [])
