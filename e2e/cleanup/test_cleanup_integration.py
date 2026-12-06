"""Stage 17 / T4 / P3 / Phase 3D — cleanup 真实 bage_e2e 库集成测试。

与 test_database_guard.py（纯函数单测）不同，本文件对运行中的独立 E2E PostgreSQL
做真实读写，验证任务书第十阶段 C 的全部运行时要求：
  C1 正常清理（按真实 FK 顺序，单事务，全实体删除）
  C2 重复清理幂等（第二次不报错且仍零残留）
  C3 零残留断言真实通过（7 张核心表 + audit_logs + growth_tasks）
  C4 中断恢复（残留 run 可被 list_residual_runs 重新发现并清理）
  C5 关系删除后独立发现（先删 UserOrgMember/TeamMember，仍能凭 manifest 定位 Org/Team/Brand）
  C6 双 run 隔离（清理 run A 不触碰 run B 的任何行）
  C7 错误数据库身份被门禁拒绝（库名 bage / host 非回环）
  C8 禁止 SQL 与 manifest 保护（缺失/不匹配/非 E2E 前缀归属拒绝）

安全前提：
  - 启动即断言进程解析的连接身份实证为 bage_e2e，否则整体跳过（fail-closed），
    绝不可能在开发库 bage 或生产库上执行。
  - 所有测试身份带唯一 run 标识，邮箱域 @e2e.test.local，brand slug 前缀 e2e-brand-。
  - 不使用 TRUNCATE / DROP DATABASE / 全表 DELETE；清理只走 cleanup_run 的 id 限定路径。
  - 不打印密码/DSN；manifest 写入独立临时目录，测试结束自动清理。

运行（先注入 .env.e2e）：
  .venv\\Scripts\\python.exe e2e\\cleanup\\test_cleanup_integration.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

import psycopg2

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "infrastructure"))
sys.path.insert(0, str(ROOT))

from database_guard import (  # noqa: E402
    ALLOWED_DB, GuardError, assert_identity, build_identity,
    verify_live_identity,
)
from e2e.cleanup.cleanup_run import (  # noqa: E402
    CleanupProtectionError, assert_no_forbidden_sql, cleanup_run,
)
from e2e.cleanup.manifest import ManifestError, ManifestStore  # noqa: E402
from e2e.cleanup.verify_zero_residual import (  # noqa: E402
    assert_zero_residual, count_residuals,
)


def _owner_identity():
    """迁移 owner 身份（拥有表 DML/DDL），用于造数与清理。"""
    ident = build_identity(
        user=os.environ["E2E_OWNER_USER"],
        password=os.environ["E2E_OWNER_PASSWORD"],
    )
    assert_identity(ident)
    return ident


IDENTITY = None
SKIP_REASON = ""
try:
    IDENTITY = _owner_identity()
    _live = verify_live_identity(IDENTITY)
    if _live["current_database"] != ALLOWED_DB:
        SKIP_REASON = f"实证库名非 {ALLOWED_DB}：{_live['current_database']}"
        IDENTITY = None
except GuardError as exc:
    SKIP_REASON = f"E2E 库不可达/门禁拒绝：{exc}"
    IDENTITY = None
except KeyError as exc:
    SKIP_REASON = f"缺少环境变量 {exc}（须先注入 .env.e2e）"
    IDENTITY = None


@unittest.skipIf(IDENTITY is None, f"跳过真实库集成测试：{SKIP_REASON}")
class CleanupIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.identity = IDENTITY
        cls.tmp = tempfile.TemporaryDirectory(prefix="e2e_manifest_it_")
        cls.store = ManifestStore(base_dir=Path(cls.tmp.name))
        cls.conn = psycopg2.connect(**cls.identity.psycopg2_kwargs())
        cls.conn.autocommit = False

    @classmethod
    def tearDownClass(cls):
        # 兜底：清理本测试可能残留的所有 run（按 manifest 精确清理，非通杀）
        try:
            for m in cls.store.list_manifests():
                if m.status != "cleaned":
                    try:
                        cleanup_run(cls.identity, m.run_id, store=cls.store)
                    except Exception:
                        pass
        finally:
            cls.conn.close()
            cls.tmp.cleanup()

    # ---- 测试数据工厂：直接 INSERT 最小一致行集（不依赖后端服务/HTTP）----
    def _seed_run(self, *, tag: str) -> tuple[str, dict]:
        run_id = f"it{tag}_{uuid.uuid4().hex[:10]}"
        manifest = self.store.create(
            database=ALLOWED_DB, compose_project="bage-e2e", run_id=run_id)
        uid = uuid.uuid4()
        org_id = uuid.uuid4()
        team_id = uuid.uuid4()
        brand_id = uuid.uuid4()
        uname = f"e2e_it_{tag}_{uuid.uuid4().hex[:10]}"
        email = f"{uname}@e2e.test.local"
        slug_org = f"e2e-org-{tag}-{uuid.uuid4().hex[:8]}"
        slug_brand = f"e2e-brand-{tag}-{uuid.uuid4().hex[:8]}"
        with self.conn.cursor() as cur:
            cur.execute(
                "INSERT INTO users(id, username, email, hashed_password, status) "
                "VALUES(%s,%s,%s,%s,'active')",
                (str(uid), uname, email, "it-not-a-real-hash"))
            cur.execute(
                "INSERT INTO organizations(id, name, slug, status) VALUES(%s,%s,%s,'active')",
                (str(org_id), f"E2E Org {tag}", slug_org))
            cur.execute(
                "INSERT INTO teams(id, org_id, name, description) VALUES(%s,%s,%s,'')",
                (str(team_id), str(org_id), f"默认团队 {tag}"))
            cur.execute(
                "INSERT INTO brands(id, name, slug, status, org_id, team_id, "
                "keywords, contact, social_links, config) "
                "VALUES(%s,%s,%s,'active',%s,%s,'{}'::jsonb,'{}'::jsonb,'{}'::jsonb,'{}'::jsonb)",
                (str(brand_id), f"E2E Brand {tag}", slug_brand, str(org_id), str(team_id)))
            cur.execute(
                "INSERT INTO user_org_members(org_id, user_id, role_code) VALUES(%s,%s,'org_admin')",
                (str(org_id), str(uid)))
            cur.execute(
                "INSERT INTO team_members(team_id, user_id, role_code) VALUES(%s,%s,'org_admin')",
                (str(team_id), str(uid)))
            cur.execute(
                "INSERT INTO user_brand_permissions(id, user_id, brand_id, role_code, granted_by) "
                "VALUES(%s,%s,%s,'brand_manager',%s)",
                (str(uuid.uuid4()), str(uid), str(brand_id), str(uid)))
            # 无 FK 的审计行：验证手工按 user/org/brand 关联清理
            cur.execute(
                "INSERT INTO audit_logs(id, method, path, status_code, user_id, org_id, brand_id) "
                "VALUES(%s,'POST','/it/' || %s,201,%s,%s,%s)",
                (str(uuid.uuid4()), tag, str(uid), str(org_id), str(brand_id)))
        self.conn.commit()
        self.store.bind_entities(
            run_id,
            test_user={"user_id": str(uid), "username": uname, "email": email},
            organization={"org_id": str(org_id), "name": f"E2E Org {tag}", "slug": slug_org},
            team={"team_id": str(team_id), "name": f"默认团队 {tag}"},
            brands=[{"brand_id": str(brand_id), "name": f"E2E Brand {tag}", "slug": slug_brand}],
            audit_refs=[],
        )
        ids = {"user_id": str(uid), "org_id": str(org_id),
               "team_id": str(team_id), "brand_id": str(brand_id)}
        return run_id, ids

    def _exists(self, table: str, col: str, value) -> bool:
        with self.conn.cursor() as cur:
            cur.execute(f"SELECT 1 FROM {table} WHERE {col}=%s", (str(value),))
            found = cur.fetchone() is not None
        self.conn.rollback()  # 只读，释放事务
        return found

    # ---- C1 + C3：正常清理 + 零残留 ----
    def test_c1_c3_normal_cleanup_zero_residual(self):
        run_id, ids = self._seed_run(tag="c1")
        # 清理前确认数据确实落库
        self.assertTrue(self._exists("users", "id", ids["user_id"]))
        self.assertTrue(self._exists("brands", "id", ids["brand_id"]))
        result = cleanup_run(self.identity, run_id, store=self.store)
        self.assertTrue(result["committed"])
        self.assertEqual(result["database"], ALLOWED_DB)
        # 关键表均有删除
        self.assertGreaterEqual(result["deleted"]["users"], 1)
        self.assertGreaterEqual(result["deleted"]["organizations"], 1)
        self.assertGreaterEqual(result["deleted"]["brands"], 1)
        self.assertGreaterEqual(result["deleted"]["audit_logs"], 1)
        # C3 零残留断言
        manifest = self.store.load(run_id)
        zr = assert_zero_residual(self.identity, self.store.load(run_id))
        self.assertTrue(zr["zero_residual"])
        self.assertTrue(all(v == 0 for v in zr["counts"].values()))
        # 实体物理不存在
        self.assertFalse(self._exists("users", "id", ids["user_id"]))
        self.assertFalse(self._exists("organizations", "id", ids["org_id"]))
        self.assertFalse(self._exists("teams", "id", ids["team_id"]))
        self.assertFalse(self._exists("brands", "id", ids["brand_id"]))
        # manifest 状态翻转
        self.assertEqual(self.store.load(run_id).status, "cleaned")

    # ---- C2：重复清理幂等 ----
    def test_c2_repeat_cleanup_idempotent(self):
        run_id, ids = self._seed_run(tag="c2")
        first = cleanup_run(self.identity, run_id, store=self.store)
        self.assertTrue(first["committed"])
        # 第二次：实体已不存在，归属校验对缺失行放行，删除计数全 0，不抛异常
        second = cleanup_run(self.identity, run_id, store=self.store)
        self.assertTrue(second["committed"])
        self.assertEqual(sum(second["deleted"].values()), 0)
        zr = assert_zero_residual(self.identity, self.store.load(run_id))
        self.assertTrue(all(v == 0 for v in zr["counts"].values()))

    # ---- C4：中断恢复（manifest 仍为 created，可被重新发现并清理）----
    def test_c4_interrupt_residual_rediscovery(self):
        run_id, ids = self._seed_run(tag="c4")
        # 模拟中断：不调用 cleanup，manifest 保持 created
        residual = [m.run_id for m in self.store.list_residual_runs()]
        self.assertIn(run_id, residual)
        # 重新发现后执行清理成功
        result = cleanup_run(self.identity, run_id, store=self.store)
        self.assertTrue(result["committed"])
        self.assertNotIn(run_id, [m.run_id for m in self.store.list_residual_runs()])
        zr = assert_zero_residual(self.identity, self.store.load(run_id))
        self.assertTrue(all(v == 0 for v in zr["counts"].values()))

    # ---- C5：关系删除后仍能凭 manifest 独立定位 Org/Team/Brand ----
    def test_c5_discover_after_relations_removed(self):
        run_id, ids = self._seed_run(tag="c5")
        # 先手工删除成员关系（模拟关系先行消失），父实体仍在
        with self.conn.cursor() as cur:
            cur.execute("DELETE FROM user_brand_permissions WHERE user_id=%s",
                        (ids["user_id"],))
            cur.execute("DELETE FROM team_members WHERE user_id=%s",
                        (ids["user_id"],))
            cur.execute("DELETE FROM user_org_members WHERE user_id=%s",
                        (ids["user_id"],))
        self.conn.commit()
        # 仍能通过 manifest 计数定位到残留父实体
        counts = count_residuals(self.identity, self.store.load(run_id))
        self.assertEqual(counts["organizations"], 1)
        self.assertEqual(counts["teams"], 1)
        self.assertEqual(counts["brands"], 1)
        # 清理仍成功且零残留
        cleanup_run(self.identity, run_id, store=self.store)
        zr = assert_zero_residual(self.identity, self.store.load(run_id))
        self.assertTrue(all(v == 0 for v in zr["counts"].values()))

    # ---- C6：双 run 隔离，清理 A 不触碰 B ----
    def test_c6_two_runs_isolated(self):
        run_a, ids_a = self._seed_run(tag="c6a")
        run_b, ids_b = self._seed_run(tag="c6b")
        cleanup_run(self.identity, run_a, store=self.store)
        # B 的全部实体原样保留
        self.assertTrue(self._exists("users", "id", ids_b["user_id"]))
        self.assertTrue(self._exists("organizations", "id", ids_b["org_id"]))
        self.assertTrue(self._exists("teams", "id", ids_b["team_id"]))
        self.assertTrue(self._exists("brands", "id", ids_b["brand_id"]))
        with self.conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM user_org_members WHERE user_id=%s",
                        (ids_b["user_id"],))
            self.assertEqual(cur.fetchone()[0], 1)
            cur.execute("SELECT count(*) FROM team_members WHERE user_id=%s",
                        (ids_b["user_id"],))
            self.assertEqual(cur.fetchone()[0], 1)
            cur.execute("SELECT count(*) FROM user_brand_permissions WHERE user_id=%s",
                        (ids_b["user_id"],))
            self.assertEqual(cur.fetchone()[0], 1)
            cur.execute("SELECT count(*) FROM audit_logs WHERE user_id=%s",
                        (str(ids_b["user_id"]),))
            self.assertEqual(cur.fetchone()[0], 1)
        self.conn.rollback()
        # A 已零残留，B 仍能独立清理
        zr_a = assert_zero_residual(self.identity, self.store.load(run_a))
        self.assertTrue(all(v == 0 for v in zr_a["counts"].values()))
        cleanup_run(self.identity, run_b, store=self.store)
        zr_b = assert_zero_residual(self.identity, self.store.load(run_b))
        self.assertTrue(all(v == 0 for v in zr_b["counts"].values()))

    # ---- C7a：错误数据库名（bage）被连接前门禁拒绝 ----
    def test_c7a_wrong_database_rejected(self):
        bad = build_identity(
            user=os.environ["E2E_OWNER_USER"],
            password=os.environ["E2E_OWNER_PASSWORD"],
            db="bage", host="127.0.0.1", port=5435)
        with self.assertRaises(GuardError):
            cleanup_run(bad, "whatever", store=self.store)

    # ---- C7b：错误 host（非回环远端）被门禁拒绝 ----
    def test_c7b_wrong_host_rejected(self):
        bad = build_identity(
            user=os.environ["E2E_OWNER_USER"],
            password=os.environ["E2E_OWNER_PASSWORD"],
            db=ALLOWED_DB, host="10.255.255.1", port=5435)
        with self.assertRaises(GuardError):
            cleanup_run(bad, "whatever", store=self.store)

    # ---- C7c：开发端口 5434 被门禁拒绝 ----
    def test_c7c_dev_port_rejected(self):
        bad = build_identity(
            user=os.environ["E2E_OWNER_USER"],
            password=os.environ["E2E_OWNER_PASSWORD"],
            db=ALLOWED_DB, host="127.0.0.1", port=5434)
        with self.assertRaises(GuardError):
            cleanup_run(bad, "whatever", store=self.store)

    # ---- C8a：manifest 缺失拒绝 ----
    def test_c8a_missing_manifest_rejected(self):
        with self.assertRaises(CleanupProtectionError):
            cleanup_run(self.identity, f"nonexistent_{uuid.uuid4().hex[:8]}",
                        store=self.store)

    # ---- C8b：manifest 登记非 E2E 库拒绝 ----
    def test_c8b_manifest_wrong_db_rejected(self):
        m = self.store.create(database="bage", compose_project="bage-e2e")
        with self.assertRaises(CleanupProtectionError):
            cleanup_run(self.identity, m.run_id, store=self.store)

    # ---- C8c：非 E2E 归属（真实邮箱域/品牌前缀不符）拒绝 ----
    def test_c8c_non_e2e_ownership_rejected(self):
        run_id = f"itc8c_{uuid.uuid4().hex[:10]}"
        self.store.create(database=ALLOWED_DB, compose_project="bage-e2e", run_id=run_id)
        uid = uuid.uuid4()
        with self.conn.cursor() as cur:
            cur.execute(
                "INSERT INTO users(id, username, email, hashed_password, status) "
                "VALUES(%s,%s,%s,%s,'active')",
                (str(uid), f"real_user_{uuid.uuid4().hex[:8]}",
                 f"real_{uuid.uuid4().hex[:6]}@production.example.com", "x"))
        self.conn.commit()
        self.store.bind_entities(
            run_id, test_user={"user_id": str(uid), "username": "x",
                               "email": "real@production.example.com"})
        try:
            with self.assertRaises(CleanupProtectionError):
                cleanup_run(self.identity, run_id, store=self.store)
            # 被拒绝后该行必须仍然存在（未误删）
            self.assertTrue(self._exists("users", "id", str(uid)))
        finally:
            # 手工回收这行（它不满足 E2E 归属，cleanup 会拒绝，故显式按 id 删除）
            with self.conn.cursor() as cur:
                cur.execute("DELETE FROM users WHERE id=%s", (str(uid),))
            self.conn.commit()

    # ---- C8d：禁止 SQL 检测器 ----
    def test_c8d_forbidden_sql_detector(self):
        for bad in ("TRUNCATE users;", "DROP DATABASE bage_e2e;",
                    "DELETE FROM users;", "delete from organizations"):
            with self.assertRaises(CleanupProtectionError):
                assert_no_forbidden_sql(bad)
        # 正常 id 限定语句不被误伤
        assert_no_forbidden_sql("DELETE FROM brands WHERE id = ANY(%s::uuid[])")

    # ---- C8e：manifest 存储层 run_id 穿越/秘密拒绝 ----
    def test_c8e_manifest_store_guards(self):
        with self.assertRaises(ManifestError):
            self.store.load("../../etc/passwd")
        with self.assertRaises(ManifestError):
            self.store.create(database=ALLOWED_DB, compose_project="x",
                              run_id="bad/run")


if __name__ == "__main__":
    unittest.main(verbosity=2)
