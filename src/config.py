# -*- coding: utf-8 -*-
"""全局口径常量：数据截止时间。

为什么要有这个文件
------------------
跨天采集还在进行中（定时任务每天 08:30 / 15:30 采一次），新数据会持续进入
data/raw_mc/。但 README 与校验脚本里的数字对应的是一个确定的分析窗口：
DATA_CUTOFF 之前的数据。定时任务的承诺是「新增数据不会让校验失败」——
只有当所有分析脚本都按同一个截止时间切片时才成立。

之前只有校验脚本切片、分析脚本不切，结果是：跨天数据一落地，
mc_inscope.csv 和所有结果表都会变，校验会直接失败，与承诺矛盾。

所以：分析脚本一律用 slice_by_cutoff() 取数，校验脚本用同一个常量；
采集窗口关闭并人工确认后，再改这一个常量、重新基线全部数字。

当前截止时间：2026-12-14 16:36（首日 14 个批次的最后一条观测）。
"""

DATA_CUTOFF = "2026-12-14 16:36"


def slice_by_cutoff(df, col="collected_at"):
    """按 DATA_CUTOFF 切片；没有 collected_at 列时原样返回。"""
    if df is None or col not in getattr(df, "columns", []):
        return df
    return df[df[col] <= DATA_CUTOFF].copy()
