#!/bin/bash
# ============================================================================
# Stage 17 / T4 / P3 / Phase 3D — E2E PostgreSQL 首次初始化（仅空数据卷执行一次）
#
# 由官方 postgres 镜像的 docker-entrypoint-initdb.d 机制在初始化阶段以
# POSTGRES_USER（引导超管）身份执行。职责：
#   1. 创建迁移 owner 角色（LOGIN，拥有 E2E 库内对象，非 superuser）。
#   2. 创建最小权限应用角色（LOGIN，仅 DML，无建表/跨库/superuser 权限）。
#   3. 收回 PUBLIC 对 E2E 库的默认连接/建 schema 权限，再按需显式授予。
#
# 注意：psql 的 :var 变量替换不会在 dollar-quoted 函数体（DO $$ ... $$）内生效，
# 因此这里在 shell 侧用 quote_ident/quote_literal 生成纯 SQL（标识符/字面量安全转义），
# 再经 stdin 传给 psql。所有密码来自容器环境变量，脚本内不出现明文真实值。
# 仅作用于本 E2E 容器内的 bage_e2e 数据库，不接触任何开发/生产实例。
# ============================================================================
set -euo pipefail

: "${E2E_OWNER_USER:?missing E2E_OWNER_USER}"
: "${E2E_OWNER_PASSWORD:?missing E2E_OWNER_PASSWORD}"
: "${E2E_APP_USER:?missing E2E_APP_USER}"
: "${E2E_APP_PASSWORD:?missing E2E_APP_PASSWORD}"
: "${POSTGRES_DB:?missing POSTGRES_DB}"

psql -v ON_ERROR_STOP=1 --username "${POSTGRES_USER}" --dbname "${POSTGRES_DB}" <<SQL
-- 迁移 owner：可登录、可建库内对象，但 NOSUPERUSER / NOCREATEROLE。
DO \$do\$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '${E2E_OWNER_USER}') THEN
    EXECUTE 'CREATE ROLE ' || quote_ident('${E2E_OWNER_USER}')
      || ' LOGIN PASSWORD ' || quote_literal('${E2E_OWNER_PASSWORD}')
      || ' NOSUPERUSER NOCREATEROLE CREATEDB';
  END IF;
END
\$do\$;

-- 最小权限应用账号：NOSUPERUSER / NOCREATEDB / NOCREATEROLE，仅授予 DML。
DO \$do\$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '${E2E_APP_USER}') THEN
    EXECUTE 'CREATE ROLE ' || quote_ident('${E2E_APP_USER}')
      || ' LOGIN PASSWORD ' || quote_literal('${E2E_APP_PASSWORD}')
      || ' NOSUPERUSER NOCREATEDB NOCREATEROLE';
  END IF;
END
\$do\$;

-- 收回 PUBLIC 默认权限，遵循最小权限。
REVOKE ALL ON DATABASE "${POSTGRES_DB}" FROM PUBLIC;
GRANT CONNECT ON DATABASE "${POSTGRES_DB}" TO "${E2E_OWNER_USER}";
GRANT CONNECT ON DATABASE "${POSTGRES_DB}" TO "${E2E_APP_USER}";

-- schema 归属 owner；应用账号仅获 USAGE，表级 DML 由默认权限与迁移后 GRANT 补齐。
ALTER SCHEMA public OWNER TO "${E2E_OWNER_USER}";
GRANT ALL ON SCHEMA public TO "${E2E_OWNER_USER}";
GRANT USAGE ON SCHEMA public TO "${E2E_APP_USER}";

-- 默认权限：owner 未来创建的表/序列自动向应用账号授予 DML（迁移后即时生效）。
ALTER DEFAULT PRIVILEGES FOR ROLE "${E2E_OWNER_USER}" IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO "${E2E_APP_USER}";
ALTER DEFAULT PRIVILEGES FOR ROLE "${E2E_OWNER_USER}" IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO "${E2E_APP_USER}";

-- 预建扩展：vector 为第三方非可信扩展（非 superuser 无法 CREATE EXTENSION），
-- 由引导超管在 bootstrap 阶段预建；这样迁移 0001 中的
-- CREATE EXTENSION IF NOT EXISTS 对 owner 成为幂等空操作，不放宽任何应用账号权限。
-- 扩展对象保持引导超管属主（PG 的 ALTER EXTENSION 无 OWNER 子句），其提供的
-- 类型/函数经 public schema 的默认 USAGE/EXECUTE 对 owner 与 app 可用。
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
SQL

echo "[e2e-init] roles created and privileges configured for db=${POSTGRES_DB}"
