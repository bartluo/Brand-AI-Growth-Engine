-- ============================================================
-- P4-M35-02：数据库最小权限角色引导（生产候选，非自动执行）
--
-- 状态：BLOCKED — 需要 OAR Gate 独立授权 + 平台治理批准后方可执行。
-- 原因：创建数据库角色/变更权限属于治理敏感操作，当前负责人未获授权建号；
--       且 RLS（行级安全）启用需逐表策略审计，属 M35-02 安全门禁的独立授权项。
--
-- 本脚本是"候选引导"，提供最小权限角色模型与 GRANT/REVOKE 模板，
-- 供独立审计授权后由 DBA 执行。执行前必须：
--   1) OAR Gate 解除（EV-EXT-* 证据补齐）
--   2) 确认生产 DDL 迁移窗口
--   3) 验证应用账号无 DDL/超级用户权限
--
-- 角色模型（职责分离）：
--   bage_owner     表所有者（仅迁移进程使用，拥有 DDL）
--   bage_migrator  迁移执行者（DDL + 版本表，仅迁移窗口）
--   bage_app       应用运行（DML 读写，无 DDL，无超级用户）
--   bage_ro_audit  只读审计（SELECT 仅审计/安全表，供独立审计者）
--
-- 重要：生产连接必须使用 bage_app（普通读写），禁止 bage 超管运行应用。
-- ============================================================

-- 0) 前置检查：当前连接角色不得是超级用户（应用角色必须最小权限）
--    若当前用户 IS_ROLE 超管，本脚本会提示必须先切换到受限角色。
DO $$
BEGIN
    IF (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) THEN
        RAISE NOTICE '警告：当前连接角色 % 是超级用户。生产应用禁止以超管连接。', current_user;
    END IF;
END $$;

-- 1) 创建职责分离角色（幂等）
--    在 OAR 授权后由 DBA 执行；密码由 Secret 管理器注入，不写死在此文件。
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bage_owner') THEN
        CREATE ROLE bage_owner NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT LOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bage_migrator') THEN
        CREATE ROLE bage_migrator NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT LOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bage_app') THEN
        CREATE ROLE bage_app NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT LOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bage_ro_audit') THEN
        CREATE ROLE bage_ro_audit NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT LOGIN;
    END IF;
END $$;

-- 2) 应用角色：仅 DML，无 DDL（示例 schema；执行时替换为实际 schema 列表）
--    bage_app 可 SELECT/INSERT/UPDATE/DELETE，但绝无 CREATE/ALTER/DROP。
--    具体 GRANT 需在 OAR 授权后按实际表清单执行，此处给出策略模板：
--    GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO bage_app;
--    REVOKE CREATE, ALTER, DROP ON SCHEMA public FROM bage_app;
--    REVOKE CREATE ON DATABASE bage FROM bage_app;
--    REVOKE ALL ON SCHEMA public FROM bage_app;  -- 先撤销再按需授予（最小化）

-- 3) 迁移角色：DDL 权限仅限迁移窗口
--    GRANT CREATE, ALTER ON SCHEMA public TO bage_migrator;
--    GRANT ALL ON ALL TABLES IN SCHEMA public TO bage_migrator;
--    迁移完成后 REVOKE（非迁移窗口零 DDL）。

-- 4) 只读审计角色：仅审计/安全表
--    GRANT SELECT ON audit_logs, revoked_tokens, webhook_nonces,
--          system_identities, system_identity_keys, system_task_executions,
--          ops_alert_events, ops_backup_records TO bage_ro_audit;
--    REVOKE ALL ON ALL TABLES IN SCHEMA public FROM bage_ro_audit;
--    （审计者只读，不可写；职责分离于应用写账号）

-- 5) RLS（行级安全）启用策略模板 —— 当前未启用，属 BLOCKED 项。
--    启用步骤（需 OAR 授权 + 逐表策略审计）：
--    ALTER TABLE <tenant_table> ENABLE ROW LEVEL SECURITY;
--    CREATE POLICY tenant_isolation ON <tenant_table>
--        USING (org_id = current_setting('app.current_org')::uuid);
--    应用连接须设置 app.current_org / app.current_brand，未设置则拒绝访问。

-- 6) 验证（执行后必须全部返回期望值）
--    SELECT rolsuper, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname='bage_app';
--    -- 期望：f | f | f
--    SELECT count(*) FROM pg_policies;  -- 期望：RLS 策略按授权范围存在
--    SELECT version_num FROM alembic_version;  -- 期望：与迁移基线一致

-- 结论：本脚本仅提供候选模型与模板。未经 OAR Gate 授权与治理批准，不得执行。
