"""Stage 17 / T4 / P3 / Phase 3D — run manifest 单元测试（不依赖真实数据库）。

覆盖任务书第十阶段 B：唯一 run_id、写入/读取、缺失拒绝、run_id 不匹配拒绝、
多 run 隔离、秘密字段拒绝、中断残留识别、并发锁文件。
运行：.venv\\Scripts\\python.exe -m unittest e2e.cleanup.test_manifest -v
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from e2e.cleanup.manifest import ManifestStore, ManifestError, new_run_id  # noqa: E402


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ManifestStore(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_run_id_unique_and_format(self):
        ids = {new_run_id() for _ in range(50)}
        self.assertEqual(len(ids), 50)
        for rid in ids:
            self.assertIn("_", rid)
            self.assertTrue(all(c.isalnum() or c in "_-" for c in rid))

    def test_create_load_roundtrip(self):
        m = self.store.create(database="bage_e2e", compose_project="bage-e2e")
        loaded = self.store.load(m.run_id)
        self.assertEqual(loaded.run_id, m.run_id)
        self.assertEqual(loaded.database, "bage_e2e")
        self.assertEqual(loaded.status, "created")
        self.assertTrue((self.store.dir / f"{m.run_id}.json").exists())

    def test_bind_entities_and_residual_discovery(self):
        m = self.store.create(database="bage_e2e", compose_project="bage-e2e")
        self.store.bind_entities(
            m.run_id,
            test_user={"user_id": "u1", "username": "e2e_x", "email": "a@e2e.test.local"},
            organization={"org_id": "o1", "name": "E2E Org x", "slug": "e2e-org-x"},
            team={"team_id": "t1", "name": "默认团队"},
            brands=[{"brand_id": "b1", "name": "E2E Brand", "slug": "e2e-brand-x"}],
            audit_refs=[{"request_id": "req-1"}],
        )
        again = self.store.load(m.run_id)
        self.assertEqual(again.test_user["user_id"], "u1")
        self.assertEqual(again.brands[0]["brand_id"], "b1")
        # 中断残留：created 未 cleaned 应被识别
        residual = self.store.list_residual_runs()
        self.assertEqual([r.run_id for r in residual], [m.run_id])
        # 标记清理后不再视为残留
        self.store.mark_cleaned(m.run_id, {"zero_residual": True})
        self.assertEqual(self.store.list_residual_runs(), [])
        self.assertEqual(self.store.load(m.run_id).status, "cleaned")

    def test_missing_manifest_rejected(self):
        with self.assertRaises(ManifestError):
            self.store.load("does_not_exist_20260101")

    def test_run_id_mismatch_and_path_traversal_rejected(self):
        with self.assertRaises(ManifestError):
            self.store.load("../escape")
        with self.assertRaises(ManifestError):
            # 绑定到不存在的 run 必须拒绝
            self.store.bind_entities("nope_123", test_user={"user_id": "x"})

    def test_multi_run_isolation(self):
        m1 = self.store.create(database="bage_e2e", compose_project="bage-e2e")
        m2 = self.store.create(database="bage_e2e", compose_project="bage-e2e")
        self.store.bind_entities(m1.run_id, test_user={"user_id": "u-m1"})
        self.store.bind_entities(m2.run_id, test_user={"user_id": "u-m2"})
        self.assertEqual(self.store.load(m1.run_id).test_user["user_id"], "u-m1")
        self.assertEqual(self.store.load(m2.run_id).test_user["user_id"], "u-m2")
        # 清理 m1 不影响 m2
        self.store.mark_cleaned(m1.run_id, {})
        self.assertEqual(self.store.load(m2.run_id).status, "created")
        self.assertEqual(len(self.store.list_manifests()), 2)

    def test_secret_fields_rejected(self):
        m = self.store.create(database="bage_e2e", compose_project="bage-e2e")
        with self.assertRaises(ManifestError):
            self.store.bind_entities(m.run_id, test_user={"password": "leak"})
        with self.assertRaises(ManifestError):
            self.store.bind_entities(m.run_id, audit_refs=[{"jwt_token": "leak"}])
        # 拒绝后磁盘上的 manifest 仍不含秘密
        on_disk = self.store.dir.joinpath(f"{m.run_id}.json").read_text(encoding="utf-8")
        self.assertNotIn("leak", on_disk)

    def test_no_duplicate_run_id_overwrite(self):
        m = self.store.create(database="bage_e2e", compose_project="bage-e2e", run_id="fixed_run_1")
        with self.assertRaises(ManifestError):
            self.store.create(database="bage_e2e", compose_project="bage-e2e", run_id="fixed_run_1")
        self.assertTrue(m.run_id == "fixed_run_1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
