"""E2E run manifest：每次 E2E 运行的唯一身份与数据归属台账。

设计目标（对应任务书第六阶段）：
  - run_id = <UTC 时间戳>_<随机 hex>，全局唯一，多 run 互不清理。
  - manifest 与具体 run 绑定，记录该 run 创建的 user/org/team/brand/任务/审计关联标识。
  - 关系被删除后，仍可凭 manifest 中显式记录的 ID 独立定位并清理（不依赖成员关系存活）。
  - 支持中断后扫描残留：list_manifests() + status 字段识别 created 但未 cleaned 的 run。
  - 并发互斥：文件锁保证同一时刻只有一个 run 能进入临界区（同机 PowerShell 进程间生效）。
  - 绝不写入密码 / JWT / Cookie / Authorization 等秘密；写入键集合受白名单约束。

manifest 仅保存在本机 e2e/artifacts/manifests/，该目录不入库（artifacts 为测试产物）。
"""
from __future__ import annotations

import json
import os
import secrets
import tempfile
import time
from dataclasses import asdict, dataclass, field, fields as dc_fields
from datetime import datetime, timezone
from pathlib import Path

# 允许进入 manifest 的顶层键白名单：任何疑似秘密键一律拒绝落盘。
_FORBIDDEN_KEY_PARTS = ("password", "passwd", "secret", "token", "cookie",
                        "authorization", "jwt", "api_key", "apikey", "credential")
_ALLOWED_TOP_KEYS = {
    "run_id", "created_at", "updated_at", "database", "compose_project",
    "test_user", "organization", "team", "brands", "tasks", "audit_refs",
    "status", "cleaned_at", "cleanup_result", "notes",
}


class ManifestError(Exception):
    """manifest 缺失 / run_id 不匹配 / 含秘密 / 并发冲突等情况。"""


def _manifest_keys() -> set:
    return {f.name for f in dc_fields(RunManifest)}


def default_manifest_dir() -> Path:
    return Path(__file__).resolve().parents[1] / "artifacts" / "manifests"


def new_run_id() -> str:
    """E2E_RUN_ID=<timestamp>_<random>；时间戳用 UTC compact 形式，随机 12 hex。"""
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{ts}_{secrets.token_hex(6)}"


def _assert_no_secrets(payload: dict) -> None:
    def walk(obj, path="root"):
        if isinstance(obj, dict):
            for k, v in obj.items():
                lk = str(k).lower()
                if any(bad in lk for bad in _FORBIDDEN_KEY_PARTS):
                    raise ManifestError(f"manifest 禁止写入疑似秘密字段：{path}.{k}")
                walk(v, f"{path}.{k}")
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                walk(v, f"{path}[{i}]")
    walk(payload)


@dataclass
class RunManifest:
    run_id: str
    created_at: str
    database: str
    compose_project: str
    test_user: dict = field(default_factory=dict)        # {user_id, username, email}
    organization: dict = field(default_factory=dict)     # {org_id, name, slug}
    team: dict = field(default_factory=dict)             # {team_id, name}
    brands: list = field(default_factory=list)           # [{brand_id, name, slug}]
    tasks: list = field(default_factory=list)            # 异步/业务任务标识
    audit_refs: list = field(default_factory=list)       # request_id / audit 关联标识
    status: str = "created"                               # created | cleaned | failed
    updated_at: str = ""
    cleaned_at: str | None = None
    cleanup_result: dict = field(default_factory=dict)
    notes: str = ""

    def to_payload(self) -> dict:
        data = asdict(self)
        extra_top = set(data) - _ALLOWED_TOP_KEYS
        if extra_top:
            raise ManifestError(f"manifest 含未在白名单内的顶层键：{sorted(extra_top)}")
        _assert_no_secrets(data)
        return data


class ManifestStore:
    """文件系统 manifest 存储，带跨进程文件锁与原子写。"""

    def __init__(self, base_dir: Path | None = None):
        self.dir = Path(base_dir) if base_dir else default_manifest_dir()
        self.dir.mkdir(parents=True, exist_ok=True)
        self._lock_path = self.dir / ".manifest.lock"

    def _path(self, run_id: str) -> Path:
        # 防路径穿越：run_id 只允许安全字符
        if not re_fullmatch(run_id):
            raise ManifestError(f"非法 run_id（仅允许字母数字 _ -）：{run_id!r}")
        return self.dir / f"{run_id}.json"

    # ---- 并发互斥 ----
    def _lock(self):
        # 同机目录锁：O_CREAT|O_EXCL 原子抢锁，崩溃后由 stale 超时释放。
        deadline = time.time() + 30
        while True:
            try:
                fd = os.open(str(self._lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                return fd
            except FileExistsError:
                # stale 锁（>10 分钟）视为崩溃残留，接管
                if time.time() - self._lock_path.stat().st_mtime > 600:
                    self._lock_path.unlink(missing_ok=True)
                    continue
                if time.time() > deadline:
                    raise ManifestError("manifest 锁等待超时，可能有并发 run 未退出")
                time.sleep(0.2)

    def _unlock(self, fd) -> None:
        os.close(fd)
        self._lock_path.unlink(missing_ok=True)

    def create(self, *, database: str, compose_project: str,
               run_id: str | None = None, notes: str = "") -> RunManifest:
        rid = run_id or new_run_id()
        if self._path(rid).exists():
            raise ManifestError(f"run_id 已存在，拒绝覆盖：{rid}")
        manifest = RunManifest(
            run_id=rid,
            created_at=datetime.now(timezone.utc).isoformat(),
            updated_at=datetime.now(timezone.utc).isoformat(),
            database=database,
            compose_project=compose_project,
            notes=notes,
        )
        fd = self._lock()
        try:
            self._atomic_write(manifest)
        finally:
            self._unlock(fd)
        return manifest

    def _atomic_write(self, manifest: RunManifest) -> None:
        payload = manifest.to_payload()
        fd, tmp = tempfile.mkstemp(dir=str(self.dir), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, self._path(manifest.run_id))
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def load(self, run_id: str) -> RunManifest:
        path = self._path(run_id)
        if not path.exists():
            raise ManifestError(f"manifest 缺失：{run_id}")
        data = json.loads(path.read_text(encoding="utf-8"))
        return RunManifest(**{k: data[k] for k in data if k in _manifest_keys()})

    def save(self, manifest: RunManifest) -> None:
        if not self._path(manifest.run_id).exists():
            raise ManifestError(f"save 目标 manifest 不存在，禁止隐式新建：{manifest.run_id}")
        manifest.updated_at = datetime.now(timezone.utc).isoformat()
        fd = self._lock()
        try:
            self._atomic_write(manifest)
        finally:
            self._unlock(fd)

    def bind_entities(self, run_id: str, **entities) -> RunManifest:
        """把本 run 创建的实体 ID 登记进 manifest（user/org/team/brands/tasks/audit_refs）。"""
        manifest = self.load(run_id)
        for key, value in entities.items():
            if not hasattr(manifest, key):
                raise ManifestError(f"未知 manifest 实体键：{key}")
            setattr(manifest, key, value)
        self.save(manifest)
        return manifest

    def mark_cleaned(self, run_id: str, result: dict) -> RunManifest:
        manifest = self.load(run_id)
        manifest.status = "cleaned"
        manifest.cleaned_at = datetime.now(timezone.utc).isoformat()
        manifest.cleanup_result = result
        self.save(manifest)
        return manifest

    def list_manifests(self) -> list[RunManifest]:
        out = []
        for p in sorted(self.dir.glob("*.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                out.append(RunManifest(**{k: data[k] for k in data
                                          if k in _manifest_keys()}))
            except Exception:
                continue
        return out

    def list_residual_runs(self) -> list[RunManifest]:
        """中断恢复：返回已创建但未成功清理的 run（含 failed / 仍为 created）。"""
        return [m for m in self.list_manifests() if m.status != "cleaned"]


def re_fullmatch(run_id: str) -> bool:
    import re
    return re.fullmatch(r"[A-Za-z0-9_-]+", run_id or "") is not None
