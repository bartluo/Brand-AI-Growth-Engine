"""Stage 17 / T4 / P3 / Phase 3D — E2E run 级 manifest 与安全 cleanup 设施。

本包是独立测试设施，不被任何后端业务代码 import：
  - manifest.py：run manifest 落盘、run 绑定、中断残留识别、并发互斥（不含任何秘密）。
  - cleanup_run.py：双重限定（库身份=bage_e2e 且 run_id 匹配 manifest）的按序删除。
  - verify_zero_residual.py：本 run 零残留断言与审计关联验证。

红线：禁止 TRUNCATE/DROP DATABASE/全表 DELETE；删除严格按 run_id 与 manifest 归属限定。
"""
