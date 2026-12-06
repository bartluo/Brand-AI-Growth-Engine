# E2E 隔离基础设施（Stage 17 / T4 / P3 / Phase 3D）

本目录是**独立 E2E 测试基础设施**，与开发环境（`docker-compose.yml`，项目
`brandaigrowthengine`）和生产环境完全隔离。本阶段只建设基础设施与隔离门禁，
**不运行真实浏览器 E2E、不启动 worker、不修改任何业务/生产配置**。

## 资源边界

| 资源 | 开发环境（禁止触碰） | E2E 专用（本设施） |
|---|---|---|
| Compose project | brandaigrowthengine | `bage-e2e` |
| PG 容器 | bage-postgres | `bage-e2e-postgres` |
| PG 主机端口 | 127.0.0.1:5434 | 127.0.0.1:**5435** |
| 数据库名 | bage | **bage_e2e**（白名单唯一值） |
| PG 数据卷 | bage_pg_data | `bage_e2e_pg_data` |
| Redis 容器 | bage-redis | `bage-e2e-redis` |
| Redis 主机端口 | 127.0.0.1:6380 | 127.0.0.1:**6381** |
| Redis 卷 | bage_redis_data | `bage_e2e_redis_data` |
| 网络 | 默认 bridge | `bage-e2e_net` |
| 预留应用端口 | 8000 / 3000 | 8010 / 3001（本阶段不启动） |

## 三角色分离（最小权限）

- `E2E_POSTGRES_USER`（如 bage_e2e_admin）：容器引导超管，仅初始化用，应用/迁移不使用。
- `E2E_OWNER_USER`（bage_e2e_owner）：迁移 owner，非 superuser，拥有表对象，执行 alembic。
- `E2E_APP_USER`（bage_e2e_app）：应用账号，NOSUPERUSER/NOCREATEDB/NOCREATEROLE，仅 DML。

角色由 `postgres-init/01_create_roles.sh` 在数据卷首次初始化时创建，密码全部经
环境变量注入，脚本与仓库中不含真实凭据。

## 使用顺序（凭据仅存在于当前 PowerShell 进程）

```powershell
# 0. 一次性准备本机 .env.e2e（已被 .gitignore 忽略，勿提交）
Copy-Item .env.e2e.example .env.e2e
#   编辑 .env.e2e，把所有 REPLACE_ME 换成本机强随机值

# 1. 启动（内含必填校验 + database_guard 静态门禁 + 端口占用检查 + 健康等待）
.\e2e\infrastructure\start_e2e_infra.ps1

# 2. 基础设施隔离自检（连接实证、角色权限、Redis 独立实例）
.venv\Scripts\python.exe e2e\infrastructure\verify_e2e_infra.py

# 3. 显式迁移 bage_e2e（迁移前再次门禁，迁移后校验唯一 head 与 app 权限）
.venv\Scripts\python.exe e2e\infrastructure\verify_database_identity.py --run-migration

# 4. 停止（默认保留卷）；确认销毁卷需 -RemoveVolumes（二次归属核验 + YES 确认）
.\e2e\infrastructure\stop_e2e_infra.ps1
```

## 安全门禁

- `database_guard.py`：唯一允许库名 `bage_e2e`；拒绝 `bage`/`bage_ci`/空/未知库、
  开发端口 5434/5432、非 E2E 用户、非回环 host、生产 APP_ENV、空密码、开发 Redis。
  连接前纯函数校验 + 连接后 `current_database()/current_user/inet_server_*` 实证。
- 负向测试：`test_database_guard.py`（16 用例，含任务书 4.3 的 10 个拒绝场景）。
- cleanup 双重限定：库身份必须实证为 bage_e2e，且 run_id 与 manifest 匹配；
  前缀仅辅助发现，禁止跨 run 通杀，禁止 TRUNCATE/DROP DATABASE/全表 DELETE。

## 模块

- `cleanup/manifest.py`：run manifest（run 绑定、原子写、文件锁、中断残留识别、零秘密）。
- `cleanup/cleanup_run.py`：单 run 按外键顺序的单事务删除。
- `cleanup/verify_zero_residual.py`：本 run 零残留断言（含 audit_logs 保留策略开关）。
