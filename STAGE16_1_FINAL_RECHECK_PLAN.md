# 阶段16.1 最终独立复核计划（STAGE16_1_FINAL_RECHECK_PLAN）

> 复核日期：2026-11-29 | 复核人：独立验收 Agent
> 性质：只读独立审计，不修改任何源码/配置/测试

## 1. 目标

核实阶段16.1声称修复的 L1–L6 六项遗留问题，是否在当前工作区代码、配置与可复现测试证据中全部真实解决。不以实施报告结论为准，一切以本次独立实测为准。

## 2. 检查范围

| 项 | 范围 |
|---|---|
| L1 | config.py / .env.example / docker-compose.prod.yml / validate_production 行为 |
| L2 | 全量路由权限守卫扫描 + 逐端点权限码/资源归属人工核对 + 特殊场景实测 |
| L3 | api_key_service / api_keys 路由 / 空 scoped_brand_ids 语义 / 旧 API_KEYS 兼容 |
| L4 | audit.py / 中间件身份传递 / 实测审计记录 |
| L5 | security.py 删除确认 / 残留引用 / JWT与API Key 归一 |
| L6 | BrandOut schema / 实测响应字段 |
| 测试真实性 | pytest 169 / 隔离16 / 前端 tsc+build 全量重跑 |
| 迁移 | alembic 0012 revision/down_revision / head 状态 |
| 生产安全 | 密钥/严格模式/CORS/日志脱敏 |

## 3. 检查方法

- 源码阅读：config、middleware、api_key_service、audit、resolver、全部 routers、schemas
- 运行时扫描：`scan_endpoint_permissions_0012.py` 全量守卫扫描
- 独立实测脚本（strict 模式，本地 dev DB，TestClient）：
  - `_final_check_brand_uuid.py` —— 非品牌 UUID 误判实测
  - `_final_check_scope_enum.py` —— 空品牌范围权限扩大 + 跨组织枚举实测
- 全量重跑：pytest、隔离攻击脚本、tsc、next build

## 4. 执行情况（全部完成）

| 步骤 | 结果 |
|---|---|
| git status 核验 | 135 项变更，新增 0012/6测试/auth模块，security.py 已删除 |
| L1 源码+配置 | 完成，见 L1 审计 |
| L2 扫描+核对 | 134/134 守卫，发现 brands 列表跨组织枚举 |
| L3 实测 | 完成，发现空品牌范围权限扩大 |
| L4 实测+重跑 | 4 项专项通过 |
| L5 源码+残留扫描 | 无残留引用 |
| L6 源码+重跑 | 2 项专项通过 |
| pytest 全量 | 169 passed 复现 |
| 隔离攻击 | 16/16 MATCH 复现 |
| 前端 | tsc 0 错误 + build 成功 |
| 迁移 | head=0012，链正确 |

## 5. 关键结论（详见各分册）

- 发现 **1 个 P0/P1**：BrandAccessMiddleware 误把非品牌 UUID 当品牌键拦截（org/key/fact 详情 403，API Key revoke 不可用）
- 发现 **1 个 P1**：空 scoped_brand_ids 自动扩大为组织内全部品牌（违反最小权限）
- 发现 **1 个 P2**：GET /brands 列表跨组织枚举
- 其余 L1/L4/L5/L6 与测试真实性核验通过
