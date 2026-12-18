# -*- coding: utf-8 -*-
"""全局口径常量：数据截止时间（唯一事实来源）。

为什么要有这个文件
------------------
跨天采集还在进行中（定时任务每天 15:00 采一次；延长窗口 2026-12-19 至 2027-01-08），新数据会持续进入
data/raw_mc/。但 README 与校验脚本里的数字对应的是一个确定的分析窗口：
DATA_CUTOFF 之前的数据。

之前只有校验脚本切片、分析脚本不切，结果是：跨天数据一落地，
mc_obs.csv / mc_sku.csv / mc_inscope.csv 与所有结果表都会变，
校验会直接失败，与定时任务的承诺矛盾。

所以：分析脚本、校验脚本一律用这一个常量；
DATA_CUTOFF 的定义是「**纳入统计的最后一条观测时间**」，
采集窗口关闭并人工确认后，改这一个数、重新基线全部数字。

注意：校验脚本也必须 import 这个模块，不得再出现第二个硬编码时间戳
——两个常量各自改动，186 项校验依赖的「二者一致」会悄悄失效。
"""

# 数据截止时间 = 纳入统计的最后一条观测时间
DATA_CUTOFF = "2026-12-14 16:35:14"


def slice_by_cutoff(df, col="collected_at"):
    """按 DATA_CUTOFF 切片；没有 collected_at 列时原样返回。"""
    if df is None or col not in getattr(df, "columns", []):
        return df
    return df[df[col] <= DATA_CUTOFF].copy()
