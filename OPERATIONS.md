# 运维手册（OPERATIONS）

## 1. 服务与健康检查

| 检查 | 命令/地址 |
|---|---|
| 进程存活 | `GET /health` |
| 依赖连通 | `GET /ready`（返回 postgres/redis 状态） |
| 容器状态 | `docker compose ps` |
| 队列积压 | `redis-cli keys "arq:*"` |

所有 `/api/v1/**` 在 `REQUIRE_API_KEY=true` 时需带 `X-API-Key`。

## 2. 日常操作

```bash
# 查看后端日志
docker compose -f docker-compose.prod.yml logs -f backend
# 查看 Worker 日志
docker compose -f docker-compose.prod.yml logs -f worker
# 重启单个服务
docker compose -f docker-compose.prod.yml restart worker
# 执行迁移
bash deployment/migrate.sh
# 手动备份
bash deployment/backup.sh
```

## 3. 异步任务运维

- 任务状态：queued / running / succeeded / failed；
- 单题或单页失败不阻断整轮，失败原因落库；
- 增长任务支持取消（cancel）、重试（retry），外部动作必须审批；
- 模型超时 90s、自动重试 2 次（指数退避）；
- 若队列积压，优先检查 Worker 进程与 Redis 连接，再按 `arq:queue` 排查。

## 4. 数据治理

- 软删除：问题、产品、信源等保留历史关联，不物理删除；
- 原始 AI 回答存于 `storage/ai_responses`，上传文件存 `storage/uploads`，均在 `app_storage` 卷；
- 多品牌隔离：所有业务表带 `brand_id`，应用层按品牌过滤；RLS 为后续增强项。

## 5. 密钥轮换

1. 生成新 Key 并追加到 `API_KEYS`（逗号分隔，支持新旧并存）；
2. 灰度更新调用方；
3. 确认无旧 Key 流量后移除旧值并重启 backend/worker；
4. 模型密钥轮换同理，更新 `.env` 后滚动重启。

## 6. 容量与性能基线（本机实测）

详见 `storage/performance_result.json`：业务接口 p50 均低于 60ms，
向量检索 p50 约 8ms，20 并发零错误。生产应持续采集 P95/P99 并设置告警。

## 7. 合规红线

- 不采集登录/付费/非公开内容；无官方 API 的平台仅人工录入；
- 不承诺控制第三方 AI 收录或推荐；
- 外部影响动作（发布、官网修改、批量任务）必须经审批；
- 客户案例/数据/媒体报道无来源时进入未核实项，不得发布。
