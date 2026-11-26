# 故障排查（TROUBLESHOOTING）

| 现象 | 可能原因 | 处理 |
|---|---|---|
| 接口全部 401 | 未带 `X-API-Key` 或密钥错误 | 检查 `.env` 的 `API_KEYS` 与请求头；`/ready` 不受影响 |
| `/ready` 报 redis/postgres 异常 | 容器未启动或端口冲突 | `docker compose ps`；确认主机端口 5434/6380 未被占用 |
| AI 测试任务一直 running | 模型 API 超时或限流 | 查看 Worker 日志；超时 90s 自动重试 2 次，单题失败会落 failed |
| 平台显示“未配置” | LLM 端点与平台 code 不匹配或密钥缺失 | 核对 `LLM_BASE_URL` 主机与平台 code（ark/openrouter） |
| 文档上传 422 | 文件类型不在白名单 | 仅 PDF/DOCX/MD/TXT/HTML，单文件 ≤25MB |
| 向量检索无结果 | 文档未 ready 或无切块 | 查 `knowledge_documents.status`，失败看 `error_detail` |
| 官网审计被拒（VALIDATION_ERROR） | 触发 SSRF 防护 | 内网/环回/链路本地地址生产禁止；本地测试设 `AUDIT_ALLOW_PRIVATE=true` |
| 增长任务 blocked | 外部动作未审批 | 在审批中心通过 `approval_requests` 后带 `approved=true` 执行 |
| 内容信息准确性 0 分 | 存在未核实数字/案例/报道 | 在事实核验报告处理 `unverifiable_items`，补来源或删除表述 |
| 前端页面空白/请求失败 | API 地址或密钥未注入 | 检查 `frontend/.env.local` 的 `NEXT_PUBLIC_API_BASE/KEY` |
| 迁移失败 | 数据库版本落后或连接失败 | 确认容器健康后执行 `bash deployment/migrate.sh` |
| 队列任务不消费 | Worker 未运行或 arq 函数名不匹配 | `docker compose logs worker`；确认 enqueue 名与注册函数一致 |
| 磁盘增长 | 原始回答/上传文件累积 | 归档 `storage/`，按备份保留策略清理历史卷 |

## 通用排查顺序

1. `GET /ready` 确认基础依赖；
2. `docker compose logs backend worker` 看堆栈；
3. 查业务表状态字段与 `task_logs` / `error_detail`；
4. 复现单接口请求（带 API Key），对照 `API_DOCUMENTATION.md`；
5. 数据层问题用 `psql` 核对记录，不要直接手改生产数据。
