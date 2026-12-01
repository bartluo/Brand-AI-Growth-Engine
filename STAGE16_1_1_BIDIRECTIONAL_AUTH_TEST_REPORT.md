# 阶段16.1.1 双向授权测试报告（STAGE16_1_1_BIDIRECTIONAL_AUTH_TEST_REPORT）

> 日期：2026-11-29 | 全部 strict 模式 + 真实 HTTP 路径

## 1. 测试体系

新增 `tests/test_stage16_1_1_bidirectional_auth.py`（15 项）：
- 合法访问 8 项：验证"正确允许"
- 非法访问 7 项：验证"正确拒绝"

与既有非法访问测试（隔离 16 场景 + API Key 13 项）互补，构成双向闭环。

## 2. 合法访问测试（8 项，全 PASS）

| 测试 | 覆盖 |
|---|---|
| test_legit_org_detail | org 详情/列表 |
| test_legit_own_brand_and_product | 品牌+产品创建/详情 |
| test_legit_fact_and_question_detail | 事实 PATCH + 问题 PATCH |
| test_legit_api_key_revoke | **API Key 撤销** |
| test_legit_api_key_scoped_brand | 授权品牌 API Key |
| test_legit_organization_all_key | organization_all Key |
| test_legit_team_and_brand_member_management | 团队成员管理 |
| test_legit_own_knowledge_document | 知识文档详情 |

## 3. 非法访问测试（7 项，全 PASS）

| 测试 | 覆盖 |
|---|---|
| test_illegal_cross_org_brand_list | F-03 列表隔离 |
| test_illegal_cross_org_org_detail | F-04 跨组织 org 详情 |
| test_illegal_cross_org_fact_detail | 跨组织资源归属 |
| test_illegal_empty_scope_key_denied | **F-02 空范围拒绝** |
| test_illegal_unauthorized_brand_via_key | API Key 未授权品牌 |
| test_illegal_cross_org_revoke | 跨组织撤销 Key |
| test_illegal_fake_uuid_no_leak | 伪 UUID 不泄露（404） |

## 4. 结果

```text
test_stage16_1_1_bidirectional_auth.py  15 passed
test_stage16_1_api_key_security.py      13 passed
隔离攻击 test_isolation_15.py           16/16 MATCH
```

## 5. 覆盖盲区补齐

| 原盲区 | 本阶段覆盖 |
|---|---|
| strict+JWT 合法访问自身资源 | ✅ 8 项 |
| strict+JWT API Key revoke | ✅ |
| 空 scoped_brand_ids 语义 | ✅ 403 拒绝 |
| brands 列表跨组织 | ✅ total=0 |
| 资源存在性泄露 | ✅ 404 |
