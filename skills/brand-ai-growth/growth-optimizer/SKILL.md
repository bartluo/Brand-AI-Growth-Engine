# 子 Skill：growth-optimizer（增长优化与任务调度）

## 适用场景
把官网/AI/内容/竞品信号转成带优先级的增长任务并跟踪执行，对应 GROWTH 模式。

## 输入
- brand_id；执行任务时 task_id、approved 标记

## 输出
增长任务列表（P0–P3）、执行状态、任务日志、跨模块增长报告。

## 执行步骤
读取各模块最新信号 → 按 Priority=Impact×Confidence×Urgency/Effort 打分 → 建任务 →
审批检查 → 经统一工具执行 → 写 task_logs → 汇总报告。

## 调用工具
`growth_plan`、`task_execute`、`growth_report`。

## 异常处理
外部动作未审批置 blocked；工具失败置 failed 可重试；人工动作置 waiting_human，不伪造完成。

## 验收标准
每个任务保存四维评分依据；全链路有真实任务记录与执行日志。
