"""P4-M24 治理预警自动巡检与通知闭环（服务层）。

模块：
- `schedules`：巡检计划、执行记录、调度生成、租约领取；
- `changes`：风险变化识别（new / escalated / persistent / resolved / reopened / scan_failed）；
- `notifications`：站内通知、投递、用户动作、订阅；
- `sla`：治理问题 SLA 与超期升级提醒；
- `worker`：ARQ Worker 执行入口；
- `queries`：只读查询。
"""
