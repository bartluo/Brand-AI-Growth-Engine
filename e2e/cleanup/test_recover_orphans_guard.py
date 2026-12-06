"""Stage 17 / T4 / P3 / Phase 3D.2D — recover_orphans 入口级配置门禁纯内存测试。

证明 recover_orphans.main() 这个正式 CLI 入口确实执行 E2E_DENY_DB_HOSTS 配置状态
预检，而不是仅凭静态阅读推断。覆盖 4 态：UNSET / MALFORMED 连接前拒绝（connect 零
调用），EMPTY / CONFIGURED 预检放行并进入既有身份门禁（用 fake 隔离，不连真实库）。

不新增依赖（仅 stdlib unittest + unittest.mock），不读取 .env/.env.e2e，导入期不连库，
os.environ 在 tearDown 完整恢复，不污染其它测试。
运行：.venv\\Scripts\\python.exe -m unittest e2e.cleanup.test_recover_orphans_guard -v
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from e2e.cleanup import recover_orphans as ro  # noqa: E402

VAR = "E2E_DENY_DB_HOSTS"
_BASE_ENV = {
    "E2E_OWNER_USER": "bage_e2e_owner",
    "E2E_OWNER_PASSWORD": "x" * 16,
    "E2E_POSTGRES_USER": "bage_e2e_app",
    "E2E_POSTGRES_PASSWORD": "y" * 16,
    "E2E_POSTGRES_HOST": "127.0.0.1",
    "E2E_POSTGRES_PORT": "5435",
    "E2E_POSTGRES_DB": "bage_e2e",
    "APP_ENV": "dev",
}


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

    def _fake_conn(self):
        conn = mock.MagicMock()
        conn.cursor.return_value.__enter__.return_value = mock.MagicMock()
        conn.cursor.return_value.__exit__.return_value = False
        return conn


class RecoverOrphansEntryGuardTests(_EnvCase):
    def test_unset_rejected_before_any_connection(self):
        os.environ.pop(VAR, None)
        with mock.patch.object(sys, "argv", ["recover_orphans.py"]), \
                mock.patch.object(ro, "_connect_guarded") as m_cg, \
                mock.patch.object(ro.psycopg2, "connect") as m_connect:
            rc = ro.main()
        self.assertEqual(rc, 3)
        m_cg.assert_not_called()
        m_connect.assert_not_called()  # 连接前拒绝：零真实连接

    def test_malformed_rejected_before_any_connection(self):
        os.environ[VAR] = "bad host!"
        with mock.patch.object(sys, "argv", ["recover_orphans.py"]), \
                mock.patch.object(ro, "_connect_guarded") as m_cg, \
                mock.patch.object(ro.psycopg2, "connect") as m_connect:
            rc = ro.main()
        self.assertEqual(rc, 3)
        m_cg.assert_not_called()
        m_connect.assert_not_called()

    def test_empty_proceeds_into_identity_guard_dry_run(self):
        # 显式空串：预检放行（带空集合语义），随后进入既有身份门禁与 dry-run，全程 fake。
        os.environ[VAR] = ""
        fake_live = {"current_database": "bage_e2e", "current_user": "bage_e2e_owner",
                     "server_addr": "127.0.0.1"}
        with mock.patch.object(sys, "argv", ["recover_orphans.py"]), \
                mock.patch.object(ro, "require_e2e_deny_hosts_configured",
                                  wraps=ro.require_e2e_deny_hosts_configured) as m_req, \
                mock.patch.object(ro, "_connect_guarded",
                                  return_value=(mock.MagicMock(port=5435), fake_live)) as m_cg, \
                mock.patch.object(ro, "_discover",
                                  return_value={"users": [], "orgs": [], "brands": [],
                                                "teams": []}), \
                mock.patch.object(ro.psycopg2, "connect", return_value=self._fake_conn()) as m_connect:
            rc = ro.main()
        self.assertEqual(rc, 0)  # dry-run 不删除，返回 0
        m_req.assert_called_once()
        m_cg.assert_called_once()  # 证明预检放行后确实进入既有身份门禁
        self.assertEqual(m_connect.call_count, 1)  # dry-run 仍建连，但来自 fake 非真实驱动

    def test_configured_proceeds_into_identity_guard_dry_run(self):
        os.environ[VAR] = "prod-db.internal,10.0.8.11"
        fake_live = {"current_database": "bage_e2e", "current_user": "bage_e2e_owner",
                     "server_addr": "127.0.0.1"}
        with mock.patch.object(sys, "argv", ["recover_orphans.py"]), \
                mock.patch.object(ro, "_connect_guarded",
                                  return_value=(mock.MagicMock(port=5435), fake_live)), \
                mock.patch.object(ro, "_discover",
                                  return_value={"users": [], "orgs": [], "brands": [],
                                                "teams": []}), \
                mock.patch.object(ro.psycopg2, "connect", return_value=self._fake_conn()):
            rc = ro.main()
        self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
