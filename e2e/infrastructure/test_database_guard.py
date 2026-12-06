"""Stage 17 / T4 / P3 / Phase 3D — database_guard 负向/正向单元测试。

纯 stdlib unittest + 注入 env dict，不依赖真实数据库、不读取根 .env，
覆盖任务书 4.3 节全部 10 个必须被拒绝的场景，并验证正向通过与脱敏。
运行：.venv\\Scripts\\python.exe -m unittest e2e.infrastructure.test_database_guard -v
（或在 e2e/infrastructure 目录直接 python test_database_guard.py）
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import database_guard as dg  # noqa: E402


def _env(**overrides) -> dict:
    base = {
        "E2E_POSTGRES_USER": "bage_e2e_app",
        "E2E_POSTGRES_PASSWORD": "x" * 16,
        "E2E_POSTGRES_HOST": "127.0.0.1",
        "E2E_POSTGRES_PORT": "5435",
        "E2E_POSTGRES_DB": "bage_e2e",
        "APP_ENV": "dev",
    }
    base.update(overrides)
    return base


class GuardRejectionTests(unittest.TestCase):
    """任务书 4.3：10 个场景必须全部被拒绝。"""

    def _assert_rejected(self, **overrides):
        ident = dg.build_identity(env=_env(**overrides))
        with self.assertRaises(dg.GuardError):
            dg.assert_identity(ident)

    def test_01_reject_db_bage(self):
        self._assert_rejected(E2E_POSTGRES_DB="bage")

    def test_02_reject_db_bage_ci(self):
        self._assert_rejected(E2E_POSTGRES_DB="bage_ci")

    def test_03_reject_empty_db(self):
        self._assert_rejected(E2E_POSTGRES_DB="")

    def test_04_reject_unknown_db(self):
        self._assert_rejected(E2E_POSTGRES_DB="some_other_db")

    def test_05_reject_dev_host_port(self):
        # 指向开发环境：开发库端口 5434
        self._assert_rejected(E2E_POSTGRES_PORT="5434")
        # 默认 5432 同样阻断
        self._assert_rejected(E2E_POSTGRES_PORT="5432")

    def test_06_reject_non_e2e_user(self):
        self._assert_rejected(E2E_POSTGRES_USER="bage")

    def test_07_reject_production_app_env(self):
        self._assert_rejected(APP_ENV="production")
        self._assert_rejected(APP_ENV="prod")

    def test_08_reject_unparseable_connection(self):
        # 端口无法解析
        with self.assertRaises(dg.GuardError):
            dg.build_identity(env=_env(E2E_POSTGRES_PORT="not-a-port"))
        # DSN 缺少 host
        with self.assertRaises(dg.GuardError):
            dg.build_identity_from_dsn("postgresql://user:pw@/bage_e2e")
        # 空 DSN
        with self.assertRaises(dg.GuardError):
            dg.build_identity_from_dsn("")

    def test_09_reject_missing_password(self):
        self._assert_rejected(E2E_POSTGRES_PASSWORD="")

    def test_10_reject_dev_redis_url(self):
        # Redis 门禁在独立函数；开发实例 6380 与默认 6379 必须被拒，仅放行 6381 回环
        with self.assertRaises(dg.GuardError):
            dg.assert_redis_url("redis://:pw@127.0.0.1:6380/0")
        with self.assertRaises(dg.GuardError):
            dg.assert_redis_url("redis://:pw@127.0.0.1:6379/0")

    def test_reject_non_loopback_host(self):
        self._assert_rejected(E2E_POSTGRES_HOST="10.0.0.5")

    def test_reject_empty_user(self):
        self._assert_rejected(E2E_POSTGRES_USER="")


class GuardPassTests(unittest.TestCase):
    def test_valid_identity_passes(self):
        ident = dg.build_identity(env=_env())
        # 不抛异常即通过
        out = dg.guard_or_raise(ident, live=False)
        self.assertEqual(out["identity"]["db"], "bage_e2e")
        self.assertEqual(out["identity"]["port"], 5435)
        self.assertEqual(out["static_guard"], "PASS")
        # 脱敏：密码不得出现
        self.assertNotIn("x" * 16, str(out))

    def test_localhost_alias_passes(self):
        ident = dg.build_identity(env=_env(E2E_POSTGRES_HOST="localhost"))
        dg.assert_identity(ident)

    def test_dsn_roundtrip(self):
        dsn = "postgresql://bage_e2e_app:secretpw@127.0.0.1:5435/bage_e2e"
        ident = dg.build_identity_from_dsn(dsn, app_env="dev")
        dg.assert_identity(ident)
        self.assertEqual(ident.db, "bage_e2e")

    def test_redact_dsn_hides_password(self):
        dsn = "postgresql://u:supersecret@127.0.0.1:5435/bage_e2e"
        redacted = dg.redact_dsn(dsn)
        self.assertNotIn("supersecret", redacted)
        self.assertIn("REDACTED", redacted)
        kw = dg.redact_dsn("user=u password=kwsecret host=127.0.0.1 port=5435 dbname=bage_e2e")
        self.assertNotIn("kwsecret", kw)


class DenyHostsGuardTests(unittest.TestCase):
    """Phase 3D.2A：E2E_DENY_DB_HOSTS 显式拒绝 H1–H14。

    纯内存注入（显式 deny_hosts 或 env dict），不连接任何真实数据库/生产库/开发库。
    核心不变式：黑名单只能增加拒绝；空清单绝不削弱既有 fail-closed；
    命中时在 psycopg2.connect 之前拒绝（由 H14 验证）。
    """

    # ---- 解析器归一化（去空格/忽略空项/小写/空值返回空集合）----
    def test_parse_normalization(self):
        self.assertEqual(dg.parse_deny_db_hosts(None), set())
        self.assertEqual(dg.parse_deny_db_hosts(""), set())
        self.assertEqual(dg.parse_deny_db_hosts(" ,  , "), set())
        self.assertEqual(
            dg.parse_deny_db_hosts(" Prod-DB.Internal , ,10.0.8.11 "),
            {"prod-db.internal", "10.0.8.11"},
        )

    def _ident(self, **overrides):
        return dg.build_identity(env=_env(**overrides))

    # H1：环境变量未配置 -> 原有门禁行为不变（合法通过、负向仍拒绝）
    def test_H1_unset_env_keeps_baseline(self):
        env = _env()  # 不含 E2E_DENY_DB_HOSTS
        self.assertNotIn(dg.DENY_DB_HOSTS_ENV_VAR, env)
        dg.assert_identity(dg.build_identity(env=env), env=env)  # 合法身份通过
        with self.assertRaises(dg.GuardError):  # bage 仍被拒
            dg.assert_identity(dg.build_identity(env=_env(E2E_POSTGRES_DB="bage")), env=env)

    # H2：环境变量为空字符串 -> 原有门禁行为不变
    def test_H2_empty_string_keeps_baseline(self):
        env = _env(**{dg.DENY_DB_HOSTS_ENV_VAR: ""})
        self.assertEqual(dg.parse_deny_db_hosts(env[dg.DENY_DB_HOSTS_ENV_VAR]), set())
        dg.assert_identity(dg.build_identity(env=env), env=env)  # 合法身份通过
        with self.assertRaises(dg.GuardError):  # 非法端口仍被拒
            dg.assert_identity(
                dg.build_identity(env=_env(E2E_POSTGRES_PORT="5434")), env=env)

    # H3：host 命中黑名单 -> GuardError
    def test_H3_host_in_deny_list_rejected(self):
        ident = self._ident(E2E_POSTGRES_HOST="10.0.8.11")
        with self.assertRaises(dg.GuardError) as ctx:
            dg.assert_identity(ident, deny_hosts={"10.0.8.11"})
        self.assertIn("显式拒绝清单", str(ctx.exception))

    # H4：回环 host 命中黑名单 -> 即使在白名单内也必须拒绝（DENY 优先于 ALLOW）
    def test_H4_loopback_in_deny_list_still_rejected(self):
        self.assertIn("127.0.0.1", dg.ALLOWED_HOSTS)  # 前提：它本会被白名单放行
        ident = self._ident(E2E_POSTGRES_HOST="127.0.0.1")
        with self.assertRaises(dg.GuardError) as ctx:
            dg.assert_identity(ident, deny_hosts={"127.0.0.1"})
        self.assertIn("显式拒绝清单", str(ctx.exception))

    # H5：host 大小写不同 -> 归一化后正确拒绝
    def test_H5_case_insensitive_rejected(self):
        ident = self._ident(E2E_POSTGRES_HOST="127.0.0.1")
        with self.assertRaises(dg.GuardError):
            dg.assert_identity(ident, deny_hosts={"127.0.0.1"})  # 清单大写、身份小写
        ident2 = self._ident(E2E_POSTGRES_HOST="LocalHost")
        with self.assertRaises(dg.GuardError):
            dg.assert_identity(ident2, deny_hosts={"localhost"})  # 身份大写、清单小写

    # H6：host 前后有空格 -> 归一化后正确拒绝
    def test_H6_whitespace_trimmed_rejected(self):
        self.assertEqual(dg.parse_deny_db_hosts("  127.0.0.1  "), {"127.0.0.1"})
        ident = self._ident(E2E_POSTGRES_HOST="127.0.0.1")
        with self.assertRaises(dg.GuardError):
            dg.assert_identity(ident, deny_hosts=dg.parse_deny_db_hosts(" , 127.0.0.1 , "))

    # H7：黑名单含多个 host -> 每个命中项均拒绝
    def test_H7_multiple_hosts_each_rejected(self):
        deny = {"prod-db.internal", "pg-prod.example.local", "10.0.8.11"}
        for host in deny:
            with self.subTest(host=host):
                with self.assertRaises(dg.GuardError):
                    dg.assert_identity(self._ident(E2E_POSTGRES_HOST=host), deny_hosts=deny)

    # H8：host 不在黑名单但不属白名单 -> 仍按既有规则拒绝
    def test_H8_not_denied_but_not_allowed_rejected(self):
        ident = self._ident(E2E_POSTGRES_HOST="172.16.9.9")
        with self.assertRaises(dg.GuardError):  # 非回环，既有白名单拒绝
            dg.assert_identity(ident, deny_hosts={"10.0.8.11"})

    # H9：合法 E2E host 未命中黑名单 -> 现有规则允许通过
    def test_H9_valid_host_not_denied_passes(self):
        ident = self._ident()  # 默认 127.0.0.1:5435/bage_e2e
        dg.assert_identity(ident, deny_hosts={"prod-db.internal", "10.0.8.11"})

    # H10：黑名单为空且数据库为 bage -> 仍然拒绝（空清单不放宽）
    def test_H10_empty_deny_db_bage_rejected(self):
        with self.assertRaises(dg.GuardError):
            dg.assert_identity(self._ident(E2E_POSTGRES_DB="bage"), deny_hosts=set())

    # H11：黑名单为空且数据库为 bage_ci -> 仍然拒绝
    def test_H11_empty_deny_db_bage_ci_rejected(self):
        with self.assertRaises(dg.GuardError):
            dg.assert_identity(self._ident(E2E_POSTGRES_DB="bage_ci"), deny_hosts=set())

    # H12：黑名单为空且端口不合法 -> 仍然拒绝
    def test_H12_empty_deny_bad_port_rejected(self):
        with self.assertRaises(dg.GuardError):
            dg.assert_identity(self._ident(E2E_POSTGRES_PORT="5434"), deny_hosts=set())

    # H13：黑名单为空且用户前缀不合法 -> 仍然拒绝
    def test_H13_empty_deny_bad_user_rejected(self):
        with self.assertRaises(dg.GuardError):
            dg.assert_identity(self._ident(E2E_POSTGRES_USER="bage"), deny_hosts=set())

    # H14：黑名单命中时确认在连接建立之前拒绝（不只是错误文本匹配）
    def test_H14_rejected_before_any_connection(self):
        import sys as _sys
        import types

        sentinel = object()

        def _forbidden_connect(*a, **k):
            raise AssertionError("psycopg2.connect 不应被调用：拒绝必须发生在连接建立之前")

        fake_module = types.ModuleType("psycopg2")
        fake_module.connect = _forbidden_connect
        original = _sys.modules.get("psycopg2", sentinel)
        _sys.modules["psycopg2"] = fake_module
        try:
            # 经环境变量走真实生产路径（build_identity 不读该变量，assert 才读）
            os.environ[dg.DENY_DB_HOSTS_ENV_VAR] = "127.0.0.1"
            try:
                ident = dg.build_identity(env=_env(E2E_POSTGRES_HOST="127.0.0.1"))
                with self.assertRaises(dg.GuardError):
                    dg.verify_live_identity(ident)  # 内部先 assert_identity，再 import/connect
            finally:
                os.environ.pop(dg.DENY_DB_HOSTS_ENV_VAR, None)
        finally:
            if original is sentinel:
                _sys.modules.pop("psycopg2", None)
            else:
                _sys.modules["psycopg2"] = original


class DenyHostsConfigStatusTests(unittest.TestCase):
    """Phase 3D.2C：E2E_DENY_DB_HOSTS 配置状态 5 态分类与正式入口预检门禁。

    全部纯内存：classifier 走纯函数，require 走显式注入 env dict，不读取真实
    .env.e2e、不连接任何数据库；os.environ 变更均在 finally 中恢复。
    """
    VAR = dg.DENY_DB_HOSTS_ENV_VAR

    # ---- C1：5 态分类 ----
    def test_S1_unset_classified_and_required_rejects(self):
        env = _env()  # 不含 E2E_DENY_DB_HOSTS
        self.assertNotIn(self.VAR, env)
        info = dg.classify_deny_db_hosts_config(env.get(self.VAR), present=False)
        self.assertEqual(info["status"], dg.DENY_CONFIG_UNSET)
        self.assertEqual(info["hosts"], set())
        with self.assertRaises(dg.GuardError) as ctx:
            dg.require_e2e_deny_hosts_configured(env)
        self.assertIn("未设置", str(ctx.exception))

    def test_S2_explicit_empty_kept_distinct_from_unset(self):
        env = _env(**{self.VAR: ""})
        info = dg.require_e2e_deny_hosts_configured(env)  # 不抛异常
        self.assertEqual(info["status"], dg.DENY_CONFIG_EMPTY)
        self.assertEqual(info["hosts"], set())
        self.assertTrue(info["empty_list_note"])  # 必须提示空集合 != 生产清单完整

    def test_S3_blank_only_commas_or_spaces(self):
        for raw in (",", ", ,", "   ", " ,  , "):
            with self.subTest(raw=raw):
                info = dg.classify_deny_db_hosts_config(raw, present=True)
                self.assertEqual(info["status"], dg.DENY_CONFIG_BLANK)
                self.assertEqual(info["hosts"], set())
        # BLANK 经 require 放行但带空集合提示（保留既有解析语义）
        info = dg.require_e2e_deny_hosts_configured(_env(**{self.VAR: " , "}))
        self.assertEqual(info["status"], dg.DENY_CONFIG_BLANK)
        self.assertTrue(info["empty_list_note"])

    def test_S4_single_host_configured(self):
        info = dg.classify_deny_db_hosts_config("10.0.8.11", present=True)
        self.assertEqual(info["status"], dg.DENY_CONFIG_CONFIGURED)
        self.assertEqual(info["hosts"], {"10.0.8.11"})

    def test_S5_multi_host_case_and_whitespace_normalized(self):
        info = dg.require_e2e_deny_hosts_configured(
            _env(**{self.VAR: " Prod-DB.Internal , ,10.0.8.11 , localhost "}))
        self.assertEqual(info["status"], dg.DENY_CONFIG_CONFIGURED)
        self.assertEqual(info["hosts"],
                         {"prod-db.internal", "10.0.8.11", "localhost"})
        self.assertEqual(info["empty_list_note"], "")

    def test_S6_malformed_rejected_fail_closed(self):
        for raw in ("bad host!", "bad_host", "http://foo", "10.0.8.11, bad host"):
            with self.subTest(raw=raw):
                self.assertEqual(
                    dg.classify_deny_db_hosts_config(raw, present=True)["status"],
                    dg.DENY_CONFIG_MALFORMED)
                with self.assertRaises(dg.GuardError):
                    dg.require_e2e_deny_hosts_configured(_env(**{self.VAR: raw}))

    def test_S7_valid_token_forms_accepted(self):
        for raw in ("prod-db.internal", "10.0.8.11", "::1", "localhost",
                    "pg-prod.example.local"):
            with self.subTest(raw=raw):
                self.assertEqual(
                    dg.classify_deny_db_hosts_config(raw, present=True)["status"],
                    dg.DENY_CONFIG_CONFIGURED)

    # ---- C1：显式注入 env 与 os.environ 隔离 / 优先级 ----
    def test_S8_injected_env_does_not_touch_process_environ(self):
        saved = os.environ.pop(self.VAR, None)
        try:
            # 进程环境无该变量，但显式注入 env 仍可独立工作
            dg.require_e2e_deny_hosts_configured(_env(**{self.VAR: "10.0.8.11"}))
            self.assertNotIn(self.VAR, os.environ)  # 证明未泄漏到进程环境
            # 注入 env 缺键 -> 即使进程环境也没有，仍然拒绝
            with self.assertRaises(dg.GuardError):
                dg.require_e2e_deny_hosts_configured(_env())
        finally:
            if saved is not None:
                os.environ[self.VAR] = saved

    def test_S9_explicit_deny_hosts_takes_priority_over_env(self):
        # env 清单拒绝 localhost；显式注入集合拒绝 127.0.0.1
        env = _env(**{self.VAR: "localhost"})
        # 显式集合优先：127.0.0.1 命中显式集合 -> 拒绝（忽略 env 的 localhost）
        with self.assertRaises(dg.GuardError):
            dg.assert_identity(
                dg.build_identity(env=_env(E2E_POSTGRES_HOST="127.0.0.1")),
                deny_hosts={"127.0.0.1"}, env=env)
        # env 里的 localhost 被忽略：localhost 身份不在显式集合中 -> 通过
        dg.assert_identity(
            dg.build_identity(env=_env(E2E_POSTGRES_HOST="localhost")),
            deny_hosts={"127.0.0.1"}, env=env)

    def test_S10_assert_identity_itself_unchanged_without_deny_var(self):
        # 普通开发/库内调用路径：assert_identity 不内置强制配置门禁，
        # 仅靠显式 env 注入即可工作（H1 基线行为保持，未被全局强制改变）。
        env = _env()  # 无 deny 变量
        dg.assert_identity(dg.build_identity(env=env), env=env)


class DenyHostsEntryPointTests(unittest.TestCase):
    """Phase 3D.2C / C2-C3：正式 E2E 入口（guard CLI）配置门禁行为，纯内存。"""
    VAR = dg.DENY_DB_HOSTS_ENV_VAR

    def setUp(self):
        self._saved = {k: os.environ.get(k) for k in list(_env().keys()) + [self.VAR]}

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _load_full_env(self, **overrides):
        for k, v in _env(**overrides).items():
            os.environ[k] = v

    def test_E1_cli_rejects_when_var_unset_before_identity_build(self):
        # 即使连 E2E_POSTGRES_* 都没配，UNSET 也必须最先被拦截（退出码 3），不进入连接
        for k in list(_env().keys()) + [self.VAR]:
            os.environ.pop(k, None)
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = dg._cli([])
        self.assertEqual(rc, 3)
        self.assertIn("未设置", buf.getvalue())

    def test_E2_cli_explicit_empty_proceeds_with_note(self):
        self._load_full_env(**{self.VAR: ""})
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = dg._cli([])  # 静态门禁，不连接
        self.assertEqual(rc, 0)
        self.assertIn('"status": "empty"', buf.getvalue())

    def test_E3_cli_configured_host_enters_identity_guard(self):
        self._load_full_env(**{self.VAR: "prod-db.internal,10.0.8.11"})
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = dg._cli([])
        self.assertEqual(rc, 0)
        self.assertIn('"status": "configured"', buf.getvalue())
        self.assertIn('"host_count": 2', buf.getvalue())

    def test_E4_cli_malformed_var_blocked(self):
        self._load_full_env(**{self.VAR: "bad host!"})
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = dg._cli([])
        self.assertEqual(rc, 3)
        self.assertIn("格式异常", buf.getvalue())

    def test_E5_cli_deny_hit_blocks_before_any_live_connection(self):
        import sys as _sys
        import types
        import io
        import contextlib

        def _forbidden_connect(*a, **k):
            raise AssertionError("psycopg2.connect 不应被调用：拒绝必须发生在连接建立之前")

        fake_module = types.ModuleType("psycopg2")
        fake_module.connect = _forbidden_connect
        sentinel = object()
        original = _sys.modules.get("psycopg2", sentinel)
        _sys.modules["psycopg2"] = fake_module
        try:
            # 回环身份同时命中显式拒绝清单；--live 也必须在 connect 之前被拦下
            self._load_full_env(**{self.VAR: "127.0.0.1"})
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = dg._cli(["--live"])
            self.assertEqual(rc, 3)
            self.assertIn("显式拒绝清单", buf.getvalue())
        finally:
            if original is sentinel:
                _sys.modules.pop("psycopg2", None)
            else:
                _sys.modules["psycopg2"] = original


if __name__ == "__main__":
    unittest.main(verbosity=2)
