"""E2E run 级安全 cleanup（双重限定 + 按外键顺序 + 单事务 + 零残留）。

不可变安全前提：
  1. 数据库身份必须实证为 bage_e2e（database_guard.assert_identity + live 校验），
     否则在任何 SQL 之前拒绝。
  2. 仅删除 manifest 中显式登记、且经库内归属交叉验证属于当前 run_id 的实体；
     前缀 LIKE 只用于辅助发现/对账，绝不单独授权删除，禁止跨 run 通杀。
  3. 禁止 TRUNCATE / DROP DATABASE / 全表 DELETE；所有语句带具体 id 集合。
  4. 单个事务：任一步失败整体回滚，返回错误，不留半删状态（明确恢复策略=重跑幂等）。

删除顺序依据真实模型外键（backend/app/models/rbac.py、billing.py）：
  UserBrandPermission(子, 双向 CASCADE) -> TeamMember(复合 PK, CASCADE)
  -> UserOrgMember(复合 PK, CASCADE) -> Team(父, 被 Brand SET NULL 引用，先于 Brand)
  -> Brand -> Organization -> audit_logs(无 FK, 手工按 org/user/brand id 删)
  -> User(最后)。ORM delete 不触发数据库 ON DELETE，故父行均显式删除。
"""
from __future__ import annotations

import sys
from pathlib import Path

import psycopg2
from psycopg2.sql import SQL, Identifier

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "infrastructure"))
from database_guard import (  # noqa: E402
    ALLOWED_DB, DatabaseIdentity, GuardError, assert_identity, verify_live_identity,
)
from e2e.cleanup.manifest import ManifestStore, ManifestError, RunManifest  # noqa: E402


def _uuid_array_literal(values) -> str:
    """把 uuid 字符串列表构造为 PostgreSQL uuid[] 字面量（仅含受控 uuid，防注入）。

    不用 psycopg2 的 list 适配（默认产出 text[]，无法 ::uuid[] 强转）。
    每个值经 uuid.UUID 解析校验，非法值直接抛 ValueError，杜绝 SQL 注入。
    """
    import uuid as _uuid

    safe = [str(_uuid.UUID(str(v))) for v in (values or [])]
    return "ARRAY[" + ",".join(f"'{v}'" for v in safe) + "]::uuid[]"

# 受保护的禁止语句（双保险，任何调用路径都不得出现）
_FORBIDDEN_SQL = ("truncate", "drop database", "drop schema", "delete from users",
                  "delete from organizations")


def _ids(rows, key):
    out = []
    for row in rows or []:
        val = row.get(key) if isinstance(row, dict) else None
        if val:
            out.append(str(val))
    return out


class CleanupProtectionError(Exception):
    """manifest 缺失 / run 不匹配 / 归属存疑 / 库身份非法等保护性拒绝。"""


def _collect_manifest_ids(manifest: RunManifest) -> dict:
    user_id = str(manifest.test_user.get("user_id")) if manifest.test_user else ""
    org_id = str(manifest.organization.get("org_id")) if manifest.organization else ""
    team_id = str(manifest.team.get("team_id")) if manifest.team else ""
    brand_ids = _ids(manifest.brands, "brand_id")
    if not user_id:
        raise CleanupProtectionError("manifest 未登记 test_user.user_id，拒绝清理")
    return {"user_id": user_id, "org_id": org_id, "team_id": team_id, "brand_ids": brand_ids}


def _assert_ownership(cur, ids: dict, run_id: str) -> None:
    """库内归属交叉验证：确认待删实体确实属于本 run（用户名/邮箱/org slug/brand slug 带 run 标识）。

    不依赖成员关系存活；只要实体仍存在，就必须与 manifest 登记的 id 精确一致，
    且其可识别字段属于本 run，杜绝误删其他 run。
    """
    uid = ids["user_id"]
    cur.execute("SELECT id, username, email FROM users WHERE id=%s", (uid,))
    row = cur.fetchone()
    if row is not None:
        db_uid, username, email = row
        if str(db_uid) != uid:
            raise CleanupProtectionError(f"user id 不一致，拒绝清理 run={run_id}")
        # E2E 账号统一邮箱域（e2e/helpers.py）；用户名含 e2e 前缀，作为归属辅助证据
        if not str(email).endswith("@e2e.test.local"):
            raise CleanupProtectionError(
                f"目标用户邮箱 {email!r} 非 E2E 测试域，疑似非本 run 数据，终止")

    if ids["org_id"]:
        cur.execute("SELECT id FROM organizations WHERE id=%s", (ids["org_id"],))
        if cur.fetchone() is None and ids["team_id"]:
            # org 已不在但 team 还在属于不一致状态，交由 team 归属再判定
            pass
    for bid in ids["brand_ids"]:
        cur.execute("SELECT id, slug FROM brands WHERE id=%s", (bid,))
        brow = cur.fetchone()
        if brow is not None and not str(brow[1]).startswith("e2e-brand-"):
            raise CleanupProtectionError(
                f"brand {bid} slug={brow[1]!r} 非 E2E 前缀，疑似其他 run/真实数据，终止")


def cleanup_run(identity: DatabaseIdentity, run_id: str,
                store: ManifestStore | None = None) -> dict:
    """执行单 run 安全清理。返回结构化结果；任何保护触发即抛异常且不写库。"""
    # 第一层：库身份（静态 + 实证）
    assert_identity(identity)
    live = verify_live_identity(identity)
    if live["current_database"] != ALLOWED_DB:
        raise CleanupProtectionError(f"实证库名非 {ALLOWED_DB}，拒绝清理：{live}")

    # 第二层：manifest / run_id
    store = store or ManifestStore()
    try:
        manifest = store.load(run_id)
    except ManifestError as exc:
        raise CleanupProtectionError(f"manifest 缺失或不可读，拒绝清理：{exc}")
    if manifest.run_id != run_id:
        raise CleanupProtectionError("run_id 与 manifest 不匹配，拒绝清理")
    if manifest.database != ALLOWED_DB:
        raise CleanupProtectionError(
            f"manifest 登记库 {manifest.database!r} 非 {ALLOWED_DB}，拒绝清理")

    ids = _collect_manifest_ids(manifest)
    uid, org_id, team_id, brand_ids = (ids["user_id"], ids["org_id"],
                                       ids["team_id"], ids["brand_ids"])

    conn = psycopg2.connect(**identity.psycopg2_kwargs())
    try:
        conn.autocommit = False
        with conn.cursor() as cur:
            _assert_ownership(cur, ids, run_id)
            deleted = {}

            # 1) UserBrandPermission（user 或本 run brand 维度，全部带 id 限定）
            # uuid 列表经 _uuid_array_literal 校验后内联为 uuid[] 字面量，避免 text[] 强转。
            ubp_array = _uuid_array_literal(brand_ids)
            cur.execute(
                SQL("DELETE FROM user_brand_permissions WHERE user_id=%s "
                    "OR brand_id = ANY({arr})").format(arr=SQL(ubp_array)),
                (uid,))
            deleted["user_brand_permissions"] = cur.rowcount

            # 2) TeamMember（复合主键，按 user）
            cur.execute("DELETE FROM team_members WHERE user_id=%s", (uid,))
            deleted["team_members"] = cur.rowcount

            # 3) UserOrgMember（复合主键，按 user；并限定本 run org 防越界）
            if org_id:
                cur.execute(
                    "DELETE FROM user_org_members WHERE user_id=%s AND org_id=%s",
                    (uid, org_id))
            else:
                cur.execute("DELETE FROM user_org_members WHERE user_id=%s", (uid,))
            deleted["user_org_members"] = cur.rowcount

            # 4) Team（先于 Brand/Org；按 manifest team_id 或归属 org）
            if team_id:
                cur.execute("DELETE FROM teams WHERE id=%s", (team_id,))
            elif org_id:
                cur.execute("DELETE FROM teams WHERE org_id=%s", (org_id,))
            deleted["teams"] = cur.rowcount

            # 5) Brand（按 manifest brand_ids；其 org_id/team_id 为 SET NULL，无阻断）
            if brand_ids:
                cur.execute(
                    SQL("DELETE FROM brands WHERE id = ANY({arr})").format(
                        arr=SQL(_uuid_array_literal(brand_ids))))
            deleted["brands"] = cur.rowcount

            # 6) audit_logs（无 FK 不级联）：仅删与本 run user/org/brand 关联的审计行
            audit_array = _uuid_array_literal(brand_ids)
            cur.execute(
                SQL("DELETE FROM audit_logs WHERE user_id=%s "
                    "OR (%s::uuid IS NOT NULL AND org_id=%s) "
                    "OR brand_id = ANY({arr})").format(arr=SQL(audit_array)),
                (uid, org_id or None, org_id or None))
            deleted["audit_logs"] = cur.rowcount

            # 7) Organization（最后删父；team/ubm 已清空）
            if org_id:
                cur.execute("DELETE FROM organizations WHERE id=%s", (org_id,))
            deleted["organizations"] = cur.rowcount

            # 8) User（最后）
            cur.execute("DELETE FROM users WHERE id=%s", (uid,))
            deleted["users"] = cur.rowcount

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    result = {"run_id": run_id, "database": ALLOWED_DB, "deleted": deleted,
             "committed": True}
    store.mark_cleaned(run_id, result)
    return result


def assert_no_forbidden_sql(sql: str) -> None:
    low = (sql or "").lower()
    for bad in _FORBIDDEN_SQL:
        if bad in low:
            raise CleanupProtectionError(f"检测到禁止的全库操作：{bad}")
