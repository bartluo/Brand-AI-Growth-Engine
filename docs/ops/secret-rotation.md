# P4-M35 Secret 轮换手册

本手册描述生产 Secret 的轮换流程。核心原则：**轮换不中断服务、旧凭证立即可撤销、
密钥绝不落库/落 Git**。

## 1. 涉及 Secret

| Secret | 轮换方式 | 吊销机制 |
|--------|----------|----------|
| `JWT_SECRET` | 双 key 切换（新签发+旧验证窗口） | 短窗口后旧 access 过期；`/logout`、`/revoke-all` 即时 |
| `SYSTEM_IDENTITY_PRIVATE_KEY` | 生成新 Ed25519 密钥对 + 新 `kid` | 吊销旧 `SystemIdentityKey`（`/api/v1/ops/system-identities`） |
| `N8N_WEBHOOK_SECRET` | 更新环境变量 | 旧签名回调立即 401（HMAC 比对失败） |
| `REDIS_PASSWORD` | 更新环境变量 + 重启 redis | 旧连接失效 |
| `POSTGRES_PASSWORD` | 更新环境变量 + ALTER ROLE | 旧连接失效 |
| `BACKUP_ENCRYPTION_KEY` | 生成新密钥 → **重做全部备份** | 旧备份无法解密（丢失则已存备份不可恢复） |
| `N8N_ENCRYPTION_KEY` | 生成新密钥 → **重导出全部 n8n 凭证** | 旧凭证无法解密（**丢失则不可恢复，不可逆**） |

## 2. JWT_SECRET 轮换（双 key，无中断）

```bash
# 1) 生成新密钥
openssl rand -base64 48
# 2) 部署机更新 JWT_SECRET（滚动重启 backend，旧 key 验证窗口内保留）
#    若支持旧 key 列表：JWT_SECRET_OLD=<旧值>
# 3) 验证新 token 可签发、旧 token 在窗口内仍可验、窗口后失效
```

> 生产强制 `JWT_REVOCATION_ENABLED=true`：token_version + jti 吊销保证
> 轮换/撤销后旧 access 即时失效（中间件每次请求读 DB 复核）。

## 3. 系统身份私钥轮换（Ed25519，新 kid）

```bash
# 1) 生成新密钥对
python -c "import base64;from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey;from cryptography.hazmat.primitives import serialization;print(base64.b64encode(Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.Raw,serialization.PrivateFormat.Raw,serialization.NoEncryption())).decode())"
# 2) 登记新公钥为新 kid（POST /api/v1/ops/system-identities，或 DBA 插入 system_identity_keys）
# 3) 更新 SYSTEM_IDENTITY_PRIVATE_KEY 并滚动签发方
# 4) 旧凭证过期（≤30 分钟 TTL）后，吊销旧 kid：
POST /api/v1/ops/system-identities/{subject}/revoke
```

旧凭证在轮换窗口内仍有效（≤30 分钟 TTL）；过期后旧 kid 吊销，未过期的旧凭证
由 `verify_credential` 的 `key_id` 存在性 + 状态校验拒绝。

## 4. N8N_WEBHOOK_SECRET 轮换

更新环境变量 → 滚动 n8n 与 backend。旧签名回调因 HMAC 比对失败返回 401
（fail-closed），无需保留旧值。

## 5. 轮换验证清单

- [ ] 新 token 可签发、可验证
- [ ] 旧凭证在吊销后返回 401/403（`/api/v1/ops/status` 反映）
- [ ] 无任何 Secret 明文出现在 Git 历史（`git log -p | grep -i secret` 为空）
- [ ] 系统身份旧 kid 吊销后，旧凭证 `verify_credential` 拒绝
- [ ] `BACKUP_ENCRYPTION_KEY` 轮换后：新备份可解密、旧备份（旧密钥）可恢复或已重做
- [ ] `N8N_ENCRYPTION_KEY` 轮换后：n8n 凭证重导出成功、旧密钥不再需要

> **不可逆密钥**：`BACKUP_ENCRYPTION_KEY` 与 `N8N_ENCRYPTION_KEY` 丢失将导致已存
> 备份/凭证无法恢复。必须外部 Secret 保管 + 定期验证可恢复；轮换前先确认可重做
> （重做备份 / 重导出凭证），否则不得轮换。

## 6. 频率建议

- `JWT_SECRET` / `N8N_WEBHOOK_SECRET`：至少每 90 天
- `SYSTEM_IDENTITY_PRIVATE_KEY`：每 180 天 或 疑似泄露即刻
- 泄露事件：立即轮换 + 安全事件响应（见 `security-incident.md`）
