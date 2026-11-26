# 子 Skill：ai-recommendation-test（AI 推荐测试）

## 适用场景
针对推荐类/对比类问题做对照实验与复测，验证增长动作是否改善推荐等级。

## 输入
- brand_id、platform_code、question_limit；推荐类问题集

## 输出
推荐率、平均 L 等级、竞品共现，及与历史运行的趋势对比。

## 执行步骤
选取推荐/对比类问题 → 运行测试 → 提取 recommends_brand 与等级 → 写入趋势。

## 调用工具
`ai_test_run`、`growth_report`。

## 异常处理
同 ai-visibility；等级为内部分析标准，禁止表述为平台官方评级。

## 验收标准
可输出复测前后等级变化；所有结论标注样本量与测试条件。
