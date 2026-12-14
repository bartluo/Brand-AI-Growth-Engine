# P4-M07-WP1-H1 WordPress 发布连接器定点安全修复

## 1. 基线与修复前问题

远程 `master` 与本地基线均为 `25a5093b8c3e34d4e0d722f27694c2b73667a1d0`，没有新增提交需合并。本轮不改 P1-10E-R1 身份、Claim、Lease 或业务状态机。

- H1-01：旧 `v1` 凭证密文使用自研 HMAC 计数器密钥流和 XOR；不适合作为生产凭证加密方案。
- H1-02：手动跟随 HTTP 重定向时，带 Basic Auth 的客户端可能向其他 origin 发送凭证。
- H1-03：原先 DNS 校验和 HTTPX 实际建连是两次独立解析；收到响应后检查 peer 太晚，不能阻止内网请求。

## 2. 修复机制与密码学版本

`credential_crypto.py` 改为 `cryptography` AES-256-GCM，32 字节 base64url 密钥取自 `PUBLISHING_CREDENTIAL_ENCRYPTION_KEY`；每次调用产生 12 字节安全随机 nonce；密文格式为 `aes256gcm.k1.<nonce>.<ciphertext+tag>`，AAD 绑定算法标识及密钥版本 `k1`，完整性验证失败 fail-closed。生产环境拒绝空值、默认值、无效格式和非 32 字节密钥；生产也禁止 `PUBLISHING_ALLOW_PRIVATE=true`。日志和 API 不输出密钥、明文或完整密文。依赖固定 `cryptography==46.0.3`。

旧 `v1` 密文**不做自动兼容解密**。本地开发库发现 **127** 条旧格式密文（只统计前缀，不读取到报告），未执行迁移或清理。保留原密钥与数据库备份，在停写维护窗口以 `backend/scripts/migrate_publishing_credentials.py` 默认 dry-run 查看数量；设置 `PUBLISHING_CREDENTIAL_LEGACY_KEY` 和新的 `PUBLISHING_CREDENTIAL_ENCRYPTION_KEY` 后显式加 `--apply`，单事务逐条验证并转换，任一步失败回滚，确认旧格式为 0 后切换应用与 Worker 到新密钥。未知旧密钥的环境必须重新配置站点应用密码，不能静默丢弃凭证。`k1` 为未来密钥轮换留出标识；当前不提供自动多密钥回退。

## 3. 请求前 DNS 防护及重定向认证隔离

`wordpress.py` 将 HTTPX 连接池的 httpcore network backend 换为受控连接器。每次 TCP 建连时重新解析原域名、逐一校验所有 A/AAAA 结果，若含内网/回环/链路本地/保留/云元数据地址便在发起 TCP 前拒绝；底层仅向已验证的字面 IP 建连，再核对实际 peer IP 与目标一致。httpcore 保留原 URL origin，因此 HTTP Host、HTTPS SNI 和证书主机名验证继续使用原域名；未关闭 TLS 验证。禁用环境代理及 keepalive，每次请求创建受控传输，避免池复用、重定向或重试绕过地址验证；校验失败不产生对目标的连接。

重定向 301/302/303/307/308 均将目标规范化并复核 SSRF，严格比较起始 scheme、hostname、有效端口；跨源请求在下一次 `_send` 前以稳定 `ssrf_blocked` 拒绝。相对路径的同源跳转可继续，最多两跳；认证头只在同源请求出现。MockTransport 测试记录每次请求目标与 Authorization，跨主机/端口/协议及内网/元数据重定向时都只有第一条带认证的请求，没有向第二目标发包。

## 4. 变更文件

- `backend/app/security/credential_crypto.py`、`backend/app/adapters/publishing/wordpress.py`
- `backend/app/core/config.py`、`backend/requirements.txt`、`.env.example`
- `backend/scripts/migrate_publishing_credentials.py`
- `backend/tests/test_p4_m07_h1_crypto.py`、`backend/tests/test_p4_m07_h1_network.py`、`backend/tests/test_stage16_1_startup_policy.py`
- 本报告。无数据库结构变更，Alembic 单头仍为 `0014`。

## 5. 验证结果

- H1 加密与网络专项、WP1 专项及生产启动策略：已执行并通过；DNS 固定、peer 不符、混合 IPv4/IPv6、重绑定、凭证篡改/错密钥/旧格式、跨源认证隔离均有针对性断言。
- P1-10E-R1 关键回归：`test_p1_10e_r1_tool_execution_context.py` 与 `test_p1_10e_r1_h6_worker_run_lifecycle.py` 串行执行，exit 0。曾与全量回归并行执行导致数据库写入计数用例互相干扰，终止并发后独立重跑通过，未弱化任何测试。
- 全量后端：`pytest tests -q --disable-warnings --junitxml=...`，**677 tests，674 passed、3 skipped、0 failed、0 errors**，exit 0（232.083s）。3 项 skipped 为未配置真实站点凭证的集成测试。
- 前端：TypeScript `tsc --noEmit` 通过；Vitest **359 passed / 12 files**；Next.js production build 通过，包含 `/publishing`。
- 迁移：`alembic heads` 与 `alembic upgrade head`、`alembic current` 均为 `0014 (head)`；本轮无新迁移。
- 本地旧密文迁移脚本 dry-run：127 条 v1；未执行 `--apply`。

## 6. CI 与提交

- 功能修复提交：`c39e081e67f44492f8f6aee8c4d11ce5bfdd1a61`（`fix(publishing): harden WordPress credentials and outbound requests`）。
- 对应 CI Run ID：`49219662030`，结论 **success**，对应功能提交 `c39e081`。
- 三个 Job：`Backend Tests (pytest)` **success**、`Database Migrations (Alembic + pgvector)` **success**、`Frontend Checks (tsc + Next build)` **success**。
- 本报告的 CI 结果回填作为独立 docs-only 提交；最终 HEAD 以该提交为准，其 CI 也须通过后才完成交付。

## 7. 尚未验证与上线前动作

- **真实 WordPress 站点发布：NOT_VERIFIED**。本轮测试使用 MockTransport/受控模拟连接层，不能宣称真实 WordPress 发布成功；有测试站点时配置 `WP_TEST_*` 显式运行集成测试。
- 生产数据库旧格式密文数量未查询。本地开发库 127 条；各环境必须先备份、核对旧格式数量、保存旧密钥并离线迁移或逐站点重新配置，不能直接更换密钥后认为历史站点可用。
- 建议上线环境验证受控连接器与实际 DNS、TLS、证书链及 IPv6 的端到端行为；本轮未以真实 WordPress 站点执行这项验证。
