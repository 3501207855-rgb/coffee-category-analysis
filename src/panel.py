"""跨天面板准入与翻页审计。登记 include=1 只是输入条件。"""
from itertools import product
import re

import pandas as pd

JD_WORDS = ("咖啡液", "冷萃咖啡液", "咖啡液胶囊", "咖啡液商用", "意式咖啡液", "咖啡液 家用")
TB_WORDS = JD_WORDS + ("咖啡液 瓶装", "浓缩咖啡液", "咖啡液 1kg", "加浓美式", "速溶咖啡液", "浓缩液")
DESIGN = {"taobao": set(product(TB_WORDS, ["1"])), "jd": set(product(JD_WORDS, ["1", "2"]))}
NAMES = {"taobao": "淘宝", "jd": "京东"}
CRON = re.compile(r"mc_(taobao|jd)_(\d{8})_cron(\d+)\.csv")


def cells(frame):
    return set(zip(frame.keyword, frame.page.astype(str)))


def cell_text(items):
    return "、".join(f"{k}/p{p}" for k, p in sorted(items))


def inspect_wave(frame):
    """完整覆盖设计的词×页才入面板。覆盖并不能保证翻页真的得到新链接。"""
    name, platform = frame.wave.iloc[0], frame.platform.iloc[0]
    if frame.wave.nunique() != 1 or frame.platform.nunique() != 1:
        raise ValueError("每次只能审计同一平台的一个批次")
    stamp = pd.to_datetime(frame.collected_at)
    pattern = CRON.fullmatch(name)
    design, actual = DESIGN[platform], cells(frame)
    reason = []
    if not pattern:
        reason.append("非定时面板文件")
    else:
        if pattern[1] != platform or not stamp.dt.strftime("%Y%m%d").eq(pattern[2]).all():
            reason.append("文件名与平台或日期不符")
        if design - actual:
            reason.append("缺少词页")
        if actual - design:
            reason.append("额外词页")
    return {
        "批次文件": name, "平台": NAMES[platform], "首条时间": stamp.min().strftime("%Y-%m-%d %H:%M:%S"),
        "末条时间": stamp.max().strftime("%Y-%m-%d %H:%M:%S"),
        "观测行数": len(frame), "词数": frame.keyword.nunique(), "词页数": len(actual),
        "每词页最少行数": frame.groupby(["keyword", "page"]).size().min(),
        "同词跨页重复行数": int(frame.duplicated(["keyword", "item_id"]).sum()),
        "缺失词页": cell_text(design - actual) if pattern else "",
        "额外词页": cell_text(actual - design) if pattern else "",
        "进入面板": "否" if reason else "是", "判定依据": "、".join(reason) or "词页覆盖一致",
    }


def catalog(obs):
    audit = pd.DataFrame([inspect_wave(s) for _, s in obs.groupby("wave")])
    return audit.sort_values(["首条时间", "批次文件"]).reset_index(drop=True)


def eligible(audit, platform):
    accepted = audit.loc[audit["平台"].eq(NAMES[platform]) & audit["进入面板"].eq("是")]
    return [(stamp[5:16], filename) for stamp, filename in
            zip(accepted["首条时间"], accepted["批次文件"])]


def page_audit(obs):
    """按平台、批次和词比较第二页与第一页的去重 ID 集合，不把重复当新增。"""
    rows = []
    for (p, wave, kw), frame in obs.groupby(["platform", "wave", "keyword"]):
        page = frame.page.astype(str)
        if not page.eq("2").any():
            continue
        first = set(frame.loc[page.eq("1"), "item_id"])
        second = set(frame.loc[page.eq("2"), "item_id"])
        common = first & second
        rows.append({"平台": NAMES[p], "批次文件": wave, "关键词": kw,
                     "第一页ID数": len(first), "第二页ID数": len(second),
                     "两页重复ID数": len(common) if first else None,
                     "第二页新增ID数": len(second - first) if first else None,
                     "第二页重复占比%": round(100 * len(common) / len(second), 2) if first else None})
    return pd.DataFrame(rows)
