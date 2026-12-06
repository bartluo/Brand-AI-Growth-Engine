"""Stage 17 / T4 / P3 / Phase 3D.2D — 正式入口配置预检的入口级纯内存回归测试。

证明两个 verify 正式入口的 main() 确实执行 E2E_DENY_DB_HOSTS 配置状态预检：
  - verify_e2e_infra.main()
  - verify_database_identity.main()
（database_guard._cli() 的入口级 4 态测试已在 test_database_guard.py 的
 DenyHostsEntryPointTests E1-E5 覆盖，本文件不重复。）

每个入口覆盖 4 态：UNSET / MALFORMED 连接前拒绝（fake connect / fake alembic /
fake verify_live 零调用），EMPTY / CONFIGURED 预检放行并进入下一层 fake 身份门禁。

仅 stdlib unittest + unittest.mock，不新增依赖，不读 .env/.env.e2e，导入期不连库，
os.environ 在 tearDown 完整恢复。
运行：.venv\\Scripts\\python.exe -m unittest e2e.infrastructure.test_entry_guard_regression -v
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import verify_database_identity as vdi  # noqa: E402
import verify_e2e_infra as vei  # noqa: E402

VAR = "E2E_DENY_DB_HOSTS"
_BASE_ENV = {
    "E2E_POSTGRES_USER": "bage_e2e_app",
    "E2E_POSTGRES_PASSWORD": "x" * 16,
    "E2E_POSTGRES_HOST": "127.0.0.1",
    "E2E_POSTGRES_PORT": "5435",
    "E2E_POSTGRES_DB": "bage_e2e",
    "E2E_OWNER_USER": "bage_e2e_owner",
    "E2E_OWNER_PASSWORD": "z" * 16,
    "E2E_APP_USER": "bage_e2e_app",
    "E2E_APP_PASSWORD": "w" * 16,
    "E2E_REDIS_URL": "redis://:rp@127.0.0.1:6381/0",
    "APP_ENV": "dev",
}
_LIVE = {"current_database": "bage_e2e", "current_user": "bage_e2e_owner",
         "server_addr": "127.0.0.1", "server_port": 5432, "is_superuser": False}


class _EnvCase(unittest.TestCase):
    def setUp(self):
        self._saved = {k: os.environ.get(k) for k in list(_BASE_ENV) + [VAR]}
        for k, v in _BASE_ENV.items():
            os.environ[k] = v

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class VerifyE2EInfraEntryTests(_EnvCase):
    """verify_e2e_infra.main() 入口级 4 态。"""

    def test_unset_rejected_before_any_connection(self):
        os.environ.pop(VAR, None)
        with mock.patch.object(vei, "require_e2e_deny_hosts_configured",
                               wraps=vei.require_e2e_deny_hosts_configured) as m_req, \
                mock.patch.object(vei, "verify_live_identity") as m_live, \
                mock.patch.object(vei, "verify_postgres_roles") as m_roles, \
                mock.patch.object(vei, "verify_redis") as m_redis, \
                mock.patch.object(vei, "assert_redis_url") as m_redis_url, \
                mock.patch.object(vei.psycopg2, "connect") as m_connect:
            rc = vei.main()
        self.assertEqual(rc, 3)
        m_req.assert_called_once()
        m_live.assert_not_called()
        m_roles.assert_not_called()
        m_redis.assert_not_called()
        m_redis_url.assert_not_called()
        m_connect.assert_not_called()

    def test_malformed_rejected_before_any_connection(self):
        os.environ[VAR] = "bad host!"
        with mock.patch.object(vei, "verify_live_identity") as m_live, \
                mock.patch.object(vei.psycopg2, "connect") as m_connect:
            rc = vei.main()
        self.assertEqual(rc, 3)
        m_live.assert_not_called()
        m_connect.assert_not_called()

    def test_empty_proceeds_into_identity_guard(self):
        os.environ[VAR] = ""
        with mock.patch.object(vei, "require_e2e_deny_hosts_configured",
                               wraps=vei.require_e2e_deny_hosts_configured) as m_req, \
                mock.patch.object(vei, "verify_live_identity", return_value=_LIVE) as m_live, \
                mock.patch.object(vei, "verify_postgres_roles",
                                  return_value={"roles": {
                                      _BASE_ENV["E2E_APP_USER"]: {"superuser": False,
                                                                  "createdb": False,
                                                                  "createrole": False},
                                      _BASE_ENV["E2E_OWNER_USER"]: {"superuser": False}}}), \
                mock.patch.object(vei, "verify_redis",
                                  return_value={"ping": "PONG", "host_port": 6381}), \
                mock.patch.object(vei, "assert_redis_url", return_value="PASS"), \
                mock.patch.object(vei.psycopg2, "connect") as m_connect:
            rc = vei.main()
        self.assertEqual(rc, 0)
        m_req.assert_called_once()
        m_live.assert_called_once()  # 预检放行后进入既有身份实证
        m_connect.assert_not_called()  # 真实驱动未被调用（连接来自被 mock 的函数）

    def test_configured_proceeds_into_identity_guard(self):
        os.environ[VAR] = "prod-db.internal,10.0.8.11"
        with mock.patch.object(vei, "verify_live_identity", return_value=_LIVE), \
                mock.patch.object(vei, "verify_postgres_roles",
                                  return_value={"roles": {
                                      _BASE_ENV["E2E_APP_USER"]: {"superuser": False,
                                                                  "createdb": False,
                                                                  "createrole": False},
                                      _BASE_ENV["E2E_OWNER_USER"]: {"superuser": False}}}), \
                mock.patch.object(vei, "verify_redis",
                                  return_value={"ping": "PONG", "host_port": 6381}), \
                mock.patch.object(vei, "assert_redis_url", return_value="PASS"), \
                mock.patch.object(vei.psycopg2, "connect"):
            rc = vei.main()
        self.assertEqual(rc, 0)


class VerifyDatabaseIdentityEntryTests(_EnvCase):
    """verify_database_identity.main() 入口级 4 态（默认不带 --run-migration）。"""

    def _version(self):
        return {"alembic_version_rows": ["rev1"], "alembic_heads": ["rev1"],
                "single_head": True, "version_matches_head": True,
                "table_count": 2, "has_audit_logs": True, "has_users": True}

    def _app_priv(self):
        return {"whoami": ("bage_e2e_app", "bage_e2e"), "select_users": True,
                "insert_users": True, "create_schema": False}

    def test_unset_rejected_before_any_connection_or_alembic(self):
        os.environ.pop(VAR, None)
        with mock.patch.object(sys, "argv", ["verify_database_identity.py"]), \
                mock.patch.object(vdi, "require_e2e_deny_hosts_configured",
                               wraps=vdi.require_e2e_deny_hosts_configured) as m_req, \
                mock.patch.object(vdi, "verify_live_identity") as m_live, \
                mock.patch.object(vdi, "read_version_and_heads") as m_ver, \
                mock.patch.object(vdi, "verify_app_privileges") as m_priv, \
                mock.patch.object(vdi, "run_migration") as m_mig, \
                mock.patch.object(vdi.subprocess, "run") as m_sub, \
                mock.patch.object(vdi.psycopg2, "connect") as m_connect:
            rc = vdi.main()
        self.assertEqual(rc, 3)
        m_req.assert_called_once()
        m_live.assert_not_called()
        m_ver.assert_not_called()
        m_priv.assert_not_called()
        m_mig.assert_not_called()
        m_sub.assert_not_called()   # 无 alembic 子进程
        m_connect.assert_not_called()

    def test_malformed_rejected_before_any_connection_or_alembic(self):
        os.environ[VAR] = "bad host!"
        with mock.patch.object(sys, "argv", ["verify_database_identity.py"]), \
                mock.patch.object(vdi, "verify_live_identity") as m_live, \
                mock.patch.object(vdi, "run_migration") as m_mig, \
                mock.patch.object(vdi.subprocess, "run") as m_sub, \
                mock.patch.object(vdi.psycopg2, "connect") as m_connect:
            rc = vdi.main()
        self.assertEqual(rc, 3)
        m_live.assert_not_called()
        m_mig.assert_not_called()
        m_sub.assert_not_called()
        m_connect.assert_not_called()

    def test_empty_proceeds_into_identity_guard(self):
        os.environ[VAR] = ""
        with mock.patch.object(sys, "argv", ["verify_database_identity.py"]), \
                mock.patch.object(vdi, "require_e2e_deny_hosts_configured",
                               wraps=vdi.require_e2e_deny_hosts_configured) as m_req, \
                mock.patch.object(vdi, "verify_live_identity", return_value=_LIVE) as m_live, \
                mock.patch.object(vdi, "read_version_and_heads",
                                  return_value=self._version()) as m_ver, \
                mock.patch.object(vdi, "verify_app_privileges",
                                  return_value=self._app_priv()) as m_priv, \
                mock.patch.object(vdi, "run_migration") as m_mig, \
                mock.patch.object(vdi.subprocess, "run") as m_sub, \
                mock.patch.object(vdi.psycopg2, "connect") as m_connect:
            rc = vdi.main()
        self.assertEqual(rc, 0)
        m_req.assert_called_once()
        m_live.assert_called_once()  # 预检放行后进入既有身份实证
        m_ver.assert_called_once()
        m_priv.assert_called_once()
        m_mig.assert_not_called()    # 默认无迁移
        m_sub.assert_not_called()    # 未触发 alembic 子进程
        m_connect.assert_not_called()

    def test_configured_proceeds_into_identity_guard(self):
        os.environ[VAR] = "prod-db.internal,10.0.8.11"
        with mock.patch.object(sys, "argv", ["verify_database_identity.py"]), \
                mock.patch.object(vdi, "verify_live_identity", return_value=_LIVE), \
                mock.patch.object(vdi, "read_version_and_heads",
                                  return_value=self._version()), \
                mock.patch.object(vdi, "verify_app_privileges",
                                  return_value=self._app_priv()), \
                mock.patch.object(vdi, "run_migration") as m_mig, \
                mock.patch.object(vdi.subprocess, "run") as m_sub, \
                mock.patch.object(vdi.psycopg2, "connect"):
            rc = vdi.main()
        self.assertEqual(rc, 0)
        m_mig.assert_not_called()
        m_sub.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
