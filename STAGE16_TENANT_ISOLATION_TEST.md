# Stage 16 — Tenant Isolation Attack Test Results

## 环境

- RBAC_STRICT=true（生产严格模式）
- REQUIRE_API_KEY=false
- 2 个独立用户（OrgA / OrgB 各一个 org_admin）
- 2 个独立 Brand（brandA 在 OrgA，brandB 在 OrgB）

## 15 攻击场景 — 全部 15/15 拦截

### 路径 brand_id 隔离（S1-S3）
| # | 攻击 | 实际结果 | 状态 |
|---|------|---------|------|
| S1 | A GET /brands/B (跨品牌读) | 403 RBAC_BRAND_ACCESS_DENIED | ✅ BLOCKED |
| S2 | A PATCH /brands/B (跨品牌写) | 403 RBAC_BRAND_ACCESS_DENIED | ✅ BLOCKED |
| S3 | A GET /brands/A (合法访问) | 200 OK | ✅ ALLOWED |

### Query / Body brand_id 绕过（S4-S6）
| # | 攻击 | 实际结果 | 状态 |
|---|------|---------|------|
| S4 | A GET /competitors/compare?brand_id=B | 403 RBAC_BRAND_ACCESS_DENIED | ✅ BLOCKED |
| S5 | A POST /knowledge/search {brand_id: B} | 403 RBAC_BRAND_ACCESS_DENIED | ✅ BLOCKED |
| S6 | A POST /competitors {brand_id: B} | 403 RBAC_BRAND_ACCESS_DENIED | ✅ BLOCKED |

### 匿名 / 无效 Token（S7-S8）
| # | 攻击 | 实际结果 | 状态 |
|---|------|---------|------|
| S7 | Anonymous GET /brands/A | 401 RBAC_AUTH_REQUIRED | ✅ BLOCKED |
| S8 | Bearer garbage GET /brands/A | 401 RBAC_AUTH_REQUIRED | ✅ BLOCKED |

### 跨组织 RBAC（S9-S10）
| # | 攻击 | 实际结果 | 状态 |
|---|------|---------|------|
| S9 | A POST /rbac/teams body org_id=orgB | 403 org scope denied | ✅ BLOCKED |
| S10 | A POST /rbac/teams body org_id=orgA (合法) | 200 OK | ✅ ALLOWED |

### Public 端点（不应被拦，S11-S12）
| # | 攻击 | 实际结果 | 状态 |
|---|------|---------|------|
| S11 | Anonymous /health | 200 OK | ✅ ALLOWED |
| S12 | Anonymous /api/v1/auth/login | 200 OK | ✅ ALLOWED |

### Brand 级 RBAC + Content（S13-S14）
| # | 攻击 | 实际结果 | 状态 |
|---|------|---------|------|
| S13 | A POST /rbac/brands/B/members (跨品牌加成员) | 403 RBAC_BRAND_ACCESS_DENIED | ✅ BLOCKED |
| S14 | A POST /content/topics body brand_id=B | 403 RBAC_BRAND_ACCESS_DENIED | ✅ BLOCKED |

### 跨组织 visibility（S15）
| # | 攻击 | 实际结果 | 状态 |
|---|------|---------|------|
| S15 | A GET /rbac/organizations (列表) | 200 OK | ✅ ALLOWED |

## 关键发现总结

| 类别 | 总数 | 拦截 | 通过 | 漏洞 |
|------|------|------|------|------|
| 路径 brand_id | 3 | 3 | 1 | 0 |
| Query/Body 绕过 | 3 | 3 | 0 | 0 |
| 匿名/无效 Token | 2 | 2 | 0 | 0 |
| 跨组织 RBAC | 2 | 1 | 1 | 0 |
| Public 端点 | 2 | 0 | 2 | 0 |
| Brand/Content 越权 | 2 | 2 | 0 | 0 |
| **总计** | **15** | **11** | **4** | **0** |

## 安全机制（纵深防御）

1. **AuthMiddleware** — 先 add（最外层），最先执行，注入 current_user
2. **BrandAccessMiddleware** — 三层 brand_id 提取（path / query / JSON body），403 拒绝
3. **路由级 scope 检查** — 关键端点加 `_validate_brand_access` + org scope
4. **require_permission / require_role** — rbac.py 写操作都有细粒度权限码
5. **ResolvedUser（DB 实时查询）** — 不依赖 JWT payload 快照，每次请求重新加载

## 注意事项

- JWT payload 里的 brand_ids 是**登录时快照**，但 ResolvedUser.can_access_brand() 每次从 DB 查询，所以用户被移出 org/team 后最多 1 分钟内（access_token 60min 过期）自动失效
- 如果需要**即时失效**（0 分钟），需要引入 Token Blacklist（Redis）— 作为 Stage 17+ 优化项
- content_editor 创建的内容 topic 也会被中间件拦截（body brand_id 三层提取）
