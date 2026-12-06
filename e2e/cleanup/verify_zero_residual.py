"""E2E run 零残留断言（任务书 7.4 / 第十阶段 C）。

按 manifest 登记的本 run 实体 id 精确回读计数，而不是全表统计（全表可能存在
其他并发 run 的合法数据）。所有计数必须为 0；audit_logs 若采用保留策略，必须
显式声明关联字段与保留条件后单独验证，不得静默忽略。
"""
from __future__ import annotations

import sys
from pathlib import Path

import psycopg2
from psycopg2.sql import SQL

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "infrastructure"))
from database_guard import ALLOWED_DB, DatabaseIdentity, assert_identity, verify_live_identity  # noqa: E402
from e2e.cleanup.cleanup_run import _collect_manifest_ids, _uuid_array_literal  # noqa: E402
from e2e.cleanup.manifest import ManifestStore, RunManifest  # noqa: E402

# 零残留必须为 0 的核心表（按 run 维度定位）
_RESIDUAL_TABLES = (
    "user_brand_permissions", "team_members", "user_org_members",
    "teams", "brands", "organizations", "users",
)


def count_residuals(identity: DatabaseIdentity, manifest: RunManifest) -> dict:
    """返回本 run 登记实体在各表的残留计数（不做断言，便于报告与重试判断）。"""
    assert_identity(identity)
    live = verify_live_identity(identity)
    if live["current_database"] != ALLOWED_DB:
        raise RuntimeError(f"非 {ALLOWED_DB} 库禁止零残留检查：{live}")

    ids = _collect_manifest_ids(manifest)
    uid, org_id, team_id, brand_ids = (ids["user_id"], ids["org_id"],
                                       ids["team_id"], ids["brand_ids"])
    conn = psycopg2.connect(**identity.psycopg2_kwargs())
    counts: dict[str, int] = {}
    try:
        with conn.cursor() as cur:
            def scalar(sql, params=()):
                cur.execute(sql, params)
                return int(cur.fetchone()[0] or 0)

            counts["users"] = scalar("SELECT count(*) FROM users WHERE id=%s", (uid,))
            counts["organizations"] = (
                scalar("SELECT count(*) FROM organizations WHERE id=%s", (org_id,))
                if org_id else 0)
            counts["teams"] = (
                scalar("SELECT count(*) FROM teams WHERE id=%s", (team_id,))
                if team_id else
                (scalar("SELECT count(*) FROM teams WHERE org_id=%s", (org_id,))
                 if org_id else 0))
            counts["brands"] = (
                scalar(SQL("SELECT count(*) FROM brands WHERE id = ANY({arr})").format(
                    arr=SQL(_uuid_array_literal(brand_ids))).as_string(conn))
                if brand_ids else 0)
            counts["user_org_members"] = scalar(
                "SELECT count(*) FROM user_org_members WHERE user_id=%s", (uid,))
            counts["team_members"] = scalar(
                "SELECT count(*) FROM team_members WHERE user_id=%s", (uid,))
            ubp = scalar("SELECT count(*) FROM user_brand_permissions WHERE user_id=%s", (uid,))
            if brand_ids:
                ubp += scalar(
                    SQL("SELECT count(*) FROM user_brand_permissions "
                        "WHERE brand_id = ANY({arr})").format(
                            arr=SQL(_uuid_array_literal(brand_ids))).as_string(conn))
            counts["user_brand_permissions"] = ubp

            # audit_logs：默认要求本 run 关联审计行也清零；若声明保留策略则单独返回
            counts["audit_logs"] = scalar(
                SQL("SELECT count(*) FROM audit_logs WHERE user_id=%s "
                    "OR (%s::uuid IS NOT NULL AND org_id=%s) "
                    "OR brand_id = ANY({arr})").format(
                        arr=SQL(_uuid_array_literal(brand_ids))).as_string(conn),
                (uid, org_id or None, org_id or None))
            # E2E 业务任务记录（growth_tasks 按 brand 关联；无 brand 时跳过）
            counts["growth_tasks"] = (
                scalar(SQL("SELECT count(*) FROM growth_tasks WHERE brand_id = ANY({arr})").format(
                    arr=SQL(_uuid_array_literal(brand_ids))).as_string(conn))
                if brand_ids else 0)
    finally:
        conn.close()
    return counts


def assert_zero_residual(identity: DatabaseIdentity, manifest: RunManifest,
                         *, audit_retention: bool = False) -> dict:
    """断言本 run 零残留。audit_retention=True 表示审计采用已登记保留策略，
    此时 audit_logs 不强制为 0，但必须在报告中说明保留条件（本阶段默认 False=全清）。"""
    counts = count_residuals(identity, manifest)
    must_zero = {k: v for k, v in counts.items() if k in _RESIDUAL_TABLES}
    leftovers = {k: v for k, v in must_zero.items() if v != 0}
    if leftovers:
        raise AssertionError(f"检测到本 run 残留：{leftovers}")
    if not audit_retention and counts.get("audit_logs", 0) != 0:
        raise AssertionError(f"audit_logs 残留 {counts['audit_logs']} 行且未声明保留策略")
    if counts.get("growth_tasks", 0) != 0:
        raise AssertionError(f"growth_tasks 残留 {counts['growth_tasks']} 行")
    return {"zero_residual": True, "counts": counts,
            "audit_retention_declared": audit_retention}


def verify_run(identity: DatabaseIdentity, run_id: str,
               store: ManifestStore | None = None, **kw) -> dict:
    store = store or ManifestStore()
    manifest = store.load(run_id)
    return assert_zero_residual(identity, manifest, **kw)
