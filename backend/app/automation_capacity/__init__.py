"""P4-M27 容量治理服务层。

模块职责：
- policies: 策略 CRUD、版本历史、合法性校验、审计、历史恢复
- metrics: 队列/品牌/Worker/重试的真实统计与压力状态机
- scheduler: 品牌公平调度、入队容量门控、调度决策持久化
- protection: 过载保护事件与恢复条件

所有决策基于持久化真实数据；策略变更采用追加版本，不修改历史。
"""

from __future__ import annotations
