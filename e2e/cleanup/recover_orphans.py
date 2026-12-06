"""E2E 孤儿测试数据安全回收（仅用于中断/失败测试遗留，非通用清理路径）。

背景：集成测试在 cleanup 模块修复前的失败运行中，_seed_run 已 COMMIT 而清理因
uuid 适配缺陷失败，且测试使用临时 manifest 目录（进程结束即销毁），导致这些行
失去 manifest 无法走标准 cleanup_run。本工具在**不放宽任何安全前提**下回收：

不可变安全前提（任一不满足立即拒绝，先于任何 DELETE）：
  1. 连接身份实证 current_database()=bage_e2e（连接前白名单 + 连接后 live 回读）。
  2. host 回环、端口为 E2E 专用 5435、用户为 E2E 专用账号。
  3. 只回收带 E2E 标识的行：users.email 域 @e2e.test.local、
     organizations.slug LIKE e2e-org-%、brands.slug LIKE e2e-brand-%。
     绝不按 e2e_% 前缀跨 run 通杀，绝不 DELETE 全表。
  4 默认 dry-run 只统计不删除；必须显式 --execute 且二次确认才真正删除。
  5. 单事务，按 cleanup_run 同一外键顺序删除；禁 TRUNCATE/DROP DATABASE/全表 DELETE。

这是 manifest 丢失场景的兜底设施，标准 run 清理仍必须走 cleanup_run（双重限定）。
"""
from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

import psycopg2

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "infrastructure"))
sys.path.insert(0, str(ROOT))
from database_guard import (  # noqa: E402
    ALLOWED_DB, GuardError, assert_identity, build_identity,
    require_e2e_deny_hosts_configured, verify_live_identity,
)
from e2e.cleanup.cleanup_run import assert_no_forbidden_sql, _uuid_array_literal  # noqa: E402
from psycopg2.sql import SQL  # noqa: E402


def _any(col: str, values) -> tuple[object, tuple]:
    """生成 col = ANY(uuid[]) 子句（值经 UUID 校验内联），返回 (sql, 空参数)。"""
    return SQL("{col} = ANY({arr})").format(
        col=SQL(col), arr=SQL(_uuid_array_literal(values))), ()

# 仅匹配本设施测试身份（保守、显式，不做泛化前缀通杀）
ORPHAN_EMAIL_DOMAIN = "@e2e.test.local"
ORPHAN_ORG_PREFIX = "e2e-org-%"
ORPHAN_BRAND_PREFIX = "e2e-brand-%"


def _connect_guarded():
    import os
    identity = build_identity(
        user=os.environ["E2E_OWNER_USER"],
        password=os.environ["E2E_OWNER_PASSWORD"],
    )
    assert_identity(identity)  # 连接前白名单（库/host/端口/用户/生产阻断）
    live = verify_live_identity(identity)  # 连接后实证
    if live["current_database"] != ALLOWED_DB:
        raise GuardError(f"拒绝在非 {ALLOWED_DB} 库执行孤儿回收：{live}")
    return identity, live


def _discover(cur) -> dict:
    """显式枚举所有符合 E2E 身份的孤儿 id（不依赖任何成员关系存活）。"""
    cur.execute("SELECT id FROM users WHERE email LIKE %s",
                (f"%{ORPHAN_EMAIL_DOMAIN}",))
    user_ids = [r[0] for r in cur.fetchall()]
    cur.execute("SELECT id FROM organizations WHERE slug LIKE %s", (ORPHAN_ORG_PREFIX,))
    org_ids = [r[0] for r in cur.fetchall()]
    cur.execute("SELECT id FROM brands WHERE slug LIKE %s", (ORPHAN_BRAND_PREFIX,))
    brand_ids = [r[0] for r in cur.fetchall()]
    if org_ids:
        cur.execute(SQL("SELECT id FROM teams WHERE org_id = ANY({arr})").format(
            arr=SQL(_uuid_array_literal(org_ids))))
        team_ids = [r[0] for r in cur.fetchall()]
    else:
        team_ids = []
    return {"users": user_ids, "orgs": org_ids, "brands": brand_ids, "teams": team_ids}


def main() -> int:
    ap = argparse.ArgumentParser(description="E2E 孤儿测试数据安全回收")
    ap.add_argument("--execute", action="store_true",
                    help="真正执行删除（默认 dry-run 仅统计）")
    ap.add_argument("--yes", action="store_true", help="跳过交互确认（脚本化场景）")
    args = ap.parse_args()

    # Phase 3D.2D：在任何连接/删除副作用之前先显式确认 E2E_DENY_DB_HOSTS 配置状态。
    # 仅对正式 CLI main() 强制；库函数 _connect_guarded() 与纯内存测试调用行为不变，
    # 原有 assert_identity()/verify_live_identity() 单点门禁原样保留。
    try:
        require_e2e_deny_hosts_configured()
    except GuardError as exc:
        print(f"[GUARD BLOCKED] {exc}", flush=True)
        return 3

    identity, live = _connect_guarded()
    print(f"[guard] live identity = "
          f"db={live['current_database']} user={live['current_user']} "
          f"host={live['server_addr']} connect_port={identity.port}")

    conn = psycopg2.connect(**identity.psycopg2_kwargs())
    conn.autocommit = False
    try:
        with conn.cursor() as cur:
            found = _discover(cur)
            print("[discover] orphan counts = "
                  f"users={len(found['users'])} orgs={len(found['orgs'])} "
                  f"teams={len(found['teams'])} brands={len(found['brands'])}")
            if not args.execute:
                print("[dry-run] 未删除任何行。确认无误后追加 --execute 执行。")
                conn.rollback()
                return 0

            if not args.yes:
                ans = input("将删除上述 E2E 孤儿行，输入 YES 确认：").strip()
                if ans != "YES":
                    print("[abort] 用户未确认，回滚。")
                    conn.rollback()
                    return 2

            # 单事务、按真实 FK 顺序、id 显式限定（uuid[] 字面量经 UUID 校验）
            if found["users"]:
                assert_no_forbidden_sql("delete ubp by user")
                cur.execute(SQL("DELETE FROM user_brand_permissions WHERE user_id = ANY({a})").format(
                    a=SQL(_uuid_array_literal(found["users"]))))
                cur.execute(SQL("DELETE FROM team_members WHERE user_id = ANY({a})").format(
                    a=SQL(_uuid_array_literal(found["users"]))))
                cur.execute(SQL("DELETE FROM user_org_members WHERE user_id = ANY({a})").format(
                    a=SQL(_uuid_array_literal(found["users"]))))
            if found["teams"]:
                cur.execute(SQL("DELETE FROM teams WHERE id = ANY({a})").format(
                    a=SQL(_uuid_array_literal(found["teams"]))))
            if found["brands"]:
                cur.execute(SQL("DELETE FROM brands WHERE id = ANY({a})").format(
                    a=SQL(_uuid_array_literal(found["brands"]))))
                cur.execute(SQL("DELETE FROM audit_logs WHERE brand_id = ANY({a})").format(
                    a=SQL(_uuid_array_literal(found["brands"]))))
            if found["users"]:
                # audit_logs.user_id 为 varchar(100)，使用 text[] 而非 uuid[]
                user_strs = [str(u) for u in found["users"]]
                text_lit = "ARRAY[" + ",".join(
                    f"'{u}'" for u in user_strs) + "]::text[]"
                cur.execute(SQL("DELETE FROM audit_logs WHERE user_id = ANY({a})").format(
                    a=SQL(text_lit)))
            if found["orgs"]:
                cur.execute(SQL("DELETE FROM audit_logs WHERE org_id = ANY({a})").format(
                    a=SQL(_uuid_array_literal(found["orgs"]))))
                cur.execute(SQL("DELETE FROM organizations WHERE id = ANY({a})").format(
                    a=SQL(_uuid_array_literal(found["orgs"]))))
            if found["users"]:
                cur.execute(SQL("DELETE FROM users WHERE id = ANY({a})").format(
                    a=SQL(_uuid_array_literal(found["users"]))))
        conn.commit()
        print("[execute] 孤儿回收已提交。")

        # 回收后零残留复核
        with conn.cursor() as cur:
            again = _discover(cur)
        leftover = sum(len(v) for v in again.values())
        print(f"[verify] post-cleanup orphan total = {leftover}")
        return 0 if leftover == 0 else 3
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
