# 简历项目表述

[项目首页](../README.md) · [半分钟介绍与面试追问](INTERVIEW_QA.md) · [核价样例](../output/tables/mc_price_review.csv)

项目名称可写 **咖啡液竞品核价与价格带分析｜个人项目**。按实际分工选择能现场解释的内容。这个项目使用 AI 辅助开发，未接入商家后台，没有实际投放、上架或成交业绩。

## 店铺、类目与活动运营

- 整理淘宝 48 个搜索词下的 893 个咖啡液相关链接，按品牌、单件容量和件数筛出 15 组、56 个待核价链接，设计默认规格、优惠门槛和结算价复核表。
- 对比首次展示价与链接中位价，追溯 15 个跨档链接。用 Excel 设计核价表，区分件数不符、优惠条件不同和证据不足，另用模拟数据试算活动单笔贡献及库存缺口。

**偏搜索运营时，可用这句替换第二条。** 复检发现 40 个候选的原搜索词未再采集。比较 120 种双词组合，选出在基线第一页合计命中过其中 24 个 ID 的两个词，提出补搜方案。

## 数据与策略运营

- 使用 Python、pandas 清洗淘宝和京东 4,367 条基线展示记录，按平台和商品 ID 聚合，统一价格带、标称规格与展示价口径。
- 对 7 个采样日的 13 个波次构造 36 对同平台比较，分别追踪共同链接与新出现链接，补充广告标记重加权、翻页重复和同标称规格检查。

## 版面只够一行时

基于淘宝 893 个咖啡液相关链接分析价格带，筛出 15 组同标称规格、56 个待核价链接，制作可导出复核记录的交互报告。

## 面试时带哪份证据

| 追问 | 可打开的记录 |
|---|---|
| 做了什么可供运营使用的东西？ | [交互报告](https://github.com/3501207855-rgb/coffee-category-analysis/raw/refs/heads/master/docs/visual_report.html)下载后离线打开，或用 [Excel](https://github.com/3501207855-rgb/coffee-category-analysis/raw/refs/heads/master/outputs/coffee-20261226/coffee-review.xlsx) 演示核价和活动试算 |
| 选词依据是什么？ | [组合结果](../output/tables/mc_review_query_plan.csv)和[历史命中记录](../output/tables/mc_review_trace.csv)。24/40 只描述同一批基线记录，不能写成新增流量或实际找回率 |
| 数字能复核吗？ | [价格带对账](../output/tables/mc_price_threshold.csv)、[跨档 ID](../output/tables/mc_priceband_reconciliation.csv) |
| 搜索页变贵能否证明竞品调价？ | [TB-08 的两种范围](../output/tables/mc_multiday_composition.csv)、[规格核对](../output/tables/mc_multiday_sensitivity.csv) |

“待核价”表示通过标题筛到候选。尚未复核到手价时，不把 56 个链接写成已完成核价的 56 款商品。没有授权后台数据时，不写 GMV、转化率提升或市场份额。
