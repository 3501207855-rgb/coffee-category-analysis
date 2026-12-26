"""跨波次逐链接比较，以及按展示行做的广告标记敏感性。"""
import numpy as np
import pandas as pd

from analyze_demand import weighted_median
from analyze_crossday import stable_signature


def reweight_ads(a, b):
    """把后侧广告行占比调到前侧。缺目标分层时不外推，返回空值。"""
    pre = pd.to_numeric(a.is_ad)
    post = pd.to_numeric(b.is_ad)
    if not pre.isin([0, 1]).all() or not post.isin([0, 1]).all():
        raise ValueError("广告标记只能取 0 或 1")
    if not len(pre) or not len(post) or not set(pre).issubset(set(post)):
        return np.nan
    target = pre.value_counts(normalize=True)
    observed = post.value_counts(normalize=True)
    weights = post.map(target).fillna(0) / post.map(observed)
    return weighted_median(b.price.to_numpy(), weights.to_numpy())


def per_link(frame, scoped=False):
    """按波次内最早标题判品类，价格取该链接在本波次所有展示的中位数。"""
    price = frame.groupby("item_id").price.median()
    if not scoped:
        return price
    first = frame.sort_values(["collected_at", "keyword", "page"]).drop_duplicates("item_id")
    return price.loc[first.loc[first.in_scope.eq(1), "item_id"]]


def median(series):
    return round(float(series.median()), 4) if len(series) else np.nan


def link_comparison(a, b, scoped=False):
    """中位数差沿全前→共同前→共同后→全后拆成三段，纯代数对账。"""
    pre, post = per_link(a, scoped), per_link(b, scoped)
    common = pre.index.intersection(post.index)
    left, right = pre.loc[common], post.loc[common]
    exits = pre.loc[pre.index.difference(common)]
    entries = post.loc[post.index.difference(common)]
    change = (right - left).round(6)
    before, after = median(pre), median(post)
    m1, m2 = median(left), median(right)
    return {
        "范围": "标题含咖啡液" if scoped else "完整结果页",
        "前侧ID数": len(pre), "后侧ID数": len(post), "共同ID数": len(common),
        "仅前侧ID数": len(exits), "仅后侧ID数": len(entries),
        "全前中位": before, "共同前中位": m1, "共同后中位": m2, "全后中位": after,
        "仅前侧中位": median(exits), "仅后侧中位": median(entries),
        "全前到共同前": round(m1 - before, 4), "共同前到共同后": round(m2 - m1, 4),
        "共同后到全后": round(after - m2, 4), "总中位差": round(after - before, 4),
        "共同ID逐项差中位": median(change), "展示价变动ID数": int(change.ne(0).sum()),
        "展示价上升ID数": int(change.gt(0).sum()), "展示价下降ID数": int(change.lt(0).sum()),
        "绝对变化超30%ID数": int(change.abs().gt((left * 0.3).round(6)).sum()),
    }


def word_drift(a, b, deduplicate=False):
    """词内用展示行或去重 ID 求中位，再对各词等权。"""
    def medians(frame):
        if deduplicate:
            return frame.groupby(["keyword", "item_id"]).price.median().groupby(level=0).median()
        return frame.groupby("keyword").price.median()
    pre, post = medians(a), medians(b)
    if pre.empty or not pre.index.equals(post.index) or not pre.gt(0).all():
        raise ValueError("不可比较的关键词或价格")
    return round(float(((post - pre).abs() / pre).median() * 100), 2)


def support_metrics(a, b):
    """每个对照都提供行级、词内 ID 与第一页的诊断，口径不与链接层混算。"""
    pre = a.loc[a.page.astype(str).eq("1")]
    post = b.loc[b.page.astype(str).eq("1")]
    if set(pre.keyword) != set(a.keyword) or set(post.keyword) != set(b.keyword):
        raise ValueError("缺少某个词的第一页")
    base = weighted_median(b.price.to_numpy(), np.ones(len(b)))
    after = reweight_ads(a, b)
    return {
        "前侧展示行数": len(a), "后侧展示行数": len(b),
        "前侧广告行%": round(100 * pd.to_numeric(a.is_ad).mean(), 2),
        "后侧广告行%": round(100 * pd.to_numeric(b.is_ad).mean(), 2),
        "后侧行等权下中位": base, "按前侧广告占比重加权下中位": after,
        "重加权差额": round(after - base, 4),
        "逐词绝对漂移中位%": word_drift(a, b),
        "词内ID去重后绝对漂移中位%": word_drift(a, b, True),
        "仅第一页绝对漂移中位%": word_drift(pre, post),
        "仅第一页前侧ID数": pre.item_id.nunique(), "仅第一页后侧ID数": post.item_id.nunique(),
        "仅第一页共同ID数": len(set(pre.item_id) & set(post.item_id)),
    }


def all_comparisons(obs, pairs):
    frames = {wave: group for wave, group in obs.groupby("wave")}
    codes = {wave: stable_signature(frame).droplevel("platform") for wave, frame in frames.items()}
    explicit = {wave: stable_signature(frame, True).droplevel("platform") for wave, frame in frames.items()}
    links, diagnostics = [], []
    for _, pair in pairs.iterrows():
        a, b = frames[pair["前侧批次"]], frames[pair["后侧批次"]]
        label = {key: pair[key] for key in ["对照号", "组别", "平台", "前侧", "后侧"]}
        for scoped in (False, True):
            links.append({**label, **link_comparison(a, b, scoped)})
        joint = per_link(a).index.intersection(per_link(b).index)
        stats = {}
        for name, lookup in [("标称规格一致", codes), ("其中件数明确", explicit)]:
            c1, c2 = (lookup[pair[key]].reindex(joint) for key in ["前侧批次", "后侧批次"])
            ok = joint[c1.ne("") & c1.eq(c2)]
            stats[name + "ID数"] = len(ok)
            stats[name + "且展示价变化ID数"] = int(per_link(a)[ok].ne(per_link(b)[ok]).sum())
        diagnostics.append({**label, **support_metrics(a, b), **stats})
    return pd.DataFrame(links), pd.DataFrame(diagnostics)
