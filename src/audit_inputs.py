"""对齐冻结标注和当前基线，阻止错位、重复评分和旧预测复用。"""
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
MANUAL = ROOT / "data" / "manual"


def align(labels, sku):
    """按严格的字符串复合键对齐。原始标题或店铺变化时必须重新核对。"""
    if labels.sample_key.duplicated().any() or labels.sample_key.str.strip().eq("").any():
        raise ValueError("重复或空 sample_key")
    left = labels.astype({"item_id": str})
    right = sku.astype({"item_id": str})
    frame = left.merge(right, how="left", on=["platform", "item_id"], suffixes=("", "_current"),
                       validate="many_to_one", indicator=True)
    bad = frame._merge.ne("both") | frame.title.ne(frame.title_current) | frame.shop.ne(frame.shop_current)
    if bad.any():
        raise ValueError(f"标注与基线不一致，需复核 {frame.loc[bad, 'sample_key'].tolist()[:5]}")
    return frame.drop(columns="_merge")


def load_labels(filename):
    return pd.read_csv(MANUAL / filename, dtype=str, keep_default_na=False)


def check_labels():
    sku = pd.read_csv(ROOT / "data" / "processed" / "mc_sku.csv", dtype=str, keep_default_na=False)
    for file in ["parse_accuracy_gt.csv", "classifier_audit_sample.csv", "scope_boundary_sample.csv"]:
        selected = align(load_labels(file), sku)
        if file == "scope_boundary_sample.csv":
            if not selected.gt_in_scope.isin(["1", "0", "-1"]).all():
                raise ValueError("品类边界存在未标或无效值")
            if not selected.kind.isin(["漏检候选", "品类内随机抽样", "多算候选(定向)"]).all():
                raise ValueError("未知边界抽样类型")
            if not selected.kind.eq("漏检候选").equals(selected.in_scope.eq("0")):
                raise ValueError("边界样本与候选方向不符")
        elif not selected.in_scope.eq("1").all():
            raise ValueError(f"{file} 出现品类外链接")
        if file == "parse_accuracy_gt.csv":
            key = selected.platform + "_" + selected.item_id
            if not key.eq(selected.sample_key).all():
                raise ValueError("解析标注键与商品 ID 不符")
        print(file, len(selected), "条已核对")


if __name__ == "__main__":
    check_labels()
