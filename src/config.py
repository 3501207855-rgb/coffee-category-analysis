"""固定基线的行级时间上限。定时面板另按词表和页码筛选。"""
import pandas as pd

DATA_CUTOFF = "2026-12-14 16:35:14"
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def observation_times(values):
    """拒绝缺失、非法日期和非标准格式，避免字符串比较静默漏行。"""
    ts = pd.to_datetime(values, format=TIME_FORMAT, errors="coerce")
    invalid = ts.isna() | ts.dt.strftime(TIME_FORMAT).ne(values.astype(str))
    if invalid.any():
        raise ValueError(f"无效 collected_at：{values[invalid].head(3).tolist()}")
    return ts


def slice_by_cutoff(df, col="collected_at"):
    """闭区间。一个批次跨越截止时间时也只纳入截止前及当秒的行。"""
    return df.loc[observation_times(df[col]) <= pd.Timestamp(DATA_CUTOFF)].copy()
