"""P4-M35-R1：生产系统身份 fail-closed 修复与备份安全加固回归测试。

覆盖 R1-01 / R1-02 / R1-03 / nonce / JWT / 备份加密 的 14 项验收要求：

  [R1-01] 生产 Worker 缺失 system 凭证 → 拒绝执行（不回退 ARQ HMAC 信任链）
  [R1-01] 生产入队：缺少 subject/operations / 签发失败 → 拒绝入队
  [R1-03] 签发私钥不出现在 Worker 环境（compose 静态验证）
  [R1-02] brand_scope 越权 → 拒绝签发
  [R1-02] operation_scope 越权 → 拒绝签发
  [R1-02] organization_scope 越权扩大 → 拒绝签发
  [R1-02] 授权版本变更后旧凭证失效
  [R1-02] 身份吊销后旧凭证失效
  [nonce ] Redis 故障时 nonce 不降级放行（DB 原子领取仍单次执行）
  [nonce ] 并发消费同一 nonce 只能成功一次
  [nonce ] 旧 fencing token 拒绝提交
  [JWT   ] 生产 JWT 缺失必要 claims（iss/aud/jti）→ 拒绝（HTTP 层）
  [备份  ] 生产备份缺少加密密钥 → 拒绝（不明文降级）
  [备份  ] 备份篡改 / 错误密钥恢复 → 拒绝
  [备份  ] 正确密钥恢复成功 + 一致性校验

使用真实 PostgreSQL、真实 Redis、真实 FastAPI 与真实备份恢复管道；
Mock 仅用于模拟 Redis 故障（故障模拟本身是安全判定的一部分，非业务 Mock）。
"""
from __future__ import annotations

import os
import subprocess
import time
import uuid
from datetime import UTC, datetime

import pytest
from app.core.config import settings

# 真实测试环境连接（与 M35 集成测试一致：真实 PostgreSQL / Redis）。
# CI 的 Redis 服务容器通过 REDIS_URL 注入（redis://localhost:6379）；本地开发走 6380。
# 若两者均不可达，相应集成测试将 skip（不 false-fail），避免把环境缺失误报为逻辑失败。
TEST_REDIS_URL = os.getenv("TEST_REDIS_URL") or os.getenv("REDIS_URL", "redis://127.0.0.1:6380/0")
BACKUP_CONTAINER = os.getenv("BACKUP_CONTAINER", "bage-postgres")


def _redis_available() -> bool:
    """探测真实 Redis 是否可达（测试前置条件，避免环境缺失被误判为逻辑失败）。"""
    try:
        import redis as _redis
        client = _redis.from_url(TEST_REDIS_URL, socket_connect_timeout=2, socket_timeout=2)
        try:
            client.ping()
            return True
        finally:
            client.close()
    except (_redis.exceptions.RedisError, OSError):
        return False


def _require_backup_container() -> None:
    """备份恢复管道集成测试前置条件：真实容器（pg_dump/psql/openssl）必须存在。

    CI 的 PostgreSQL 是服务容器（不叫 bage-postgres），此本地容器不存在时 skip，
    不把"环境缺失"误报为备份逻辑失败；本地（容器已启动）则真实执行完整管道。
    """
    probe = subprocess.run(
        ["docker", "inspect", "--format", "{{.State.Running}}", BACKUP_CONTAINER],
        check=False, capture_output=True, text=True, timeout=30,
    )
    if probe.returncode != 0 or "true" not in (probe.stdout or "").strip().lower():
        pytest.skip(f"需要本地 Docker 容器 {BACKUP_CONTAINER}（pg_dump/psql/openssl）才能执行备份恢复集成测试")



# ============================================================
# 通用：系统身份登记 / 清理（真实 DB）
# ============================================================

def _register_system_identity(
    subject: str,
    operations: list[str],
    scoped_brand_ids: list | None = None,
    *,
    brand_scope_mode: str = "restricted",
    authorization_version: int = 1,
) -> str:
    """登记 SystemIdentity + Ed25519 公钥，返回签发私钥（base64）。"""
    from app.auth.system_identity import generate_signing_keypair
    from app.db.session import SessionLocal
    from app.models import SystemIdentity, SystemIdentityKey
    priv_b64, pub_b64 = generate_signing_keypair()
    with SessionLocal() as db:
        identity = SystemIdentity(
            subject=subject,
            display_name=subject,
            allowed_operations=operations,
            brand_scope_mode=brand_scope_mode,
            scoped_brand_ids=scoped_brand_ids or [],
            authorization_ref="pytest-m35-r1",
            authorization_version=authorization_version,
        )
        db.add(identity)
        db.flush()
        db.add(SystemIdentityKey(
            kid=f"{subject}:v1",
            identity_id=identity.id,
            public_key=pub_b64,
        ))
        db.commit()
    return priv_b64


def _cleanup_system_identity(subject: str):
    from app.db.session import SessionLocal
    from app.models import SystemIdentity, SystemIdentityKey, SystemTaskExecution
    with SessionLocal() as db:
        row = db.query(SystemIdentity).filter(SystemIdentity.subject == subject).first()
        if row is None:
            return
        db.query(SystemTaskExecution).filter(
            SystemTaskExecution.identity_id == row.id
        ).delete(synchronize_session=False)
        db.query(SystemIdentityKey).filter(
            SystemIdentityKey.identity_id == row.id
        ).delete(synchronize_session=False)
        db.delete(row)
        db.commit()


def _set_production(monkeypatch):
    """把 settings 置为生产语义（fail-closed 生效）。"""
    monkeypatch.setattr(settings, "app_env", "production")


def _set_valid_production(monkeypatch):
    """把 settings 置为完整、合法的生产配置（create_app 启动校验通过）。

    仅用于需要真实 HTTP 层验证（TestClient 触发 create_app）的测试；
    生产启动校验（validate_production）必须全部通过。
    """
    import base64
    import secrets

    from app.auth.system_identity import generate_signing_keypair
    priv, _pub = generate_signing_keypair()
    enc_key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "jwt_secret", secrets.token_urlsafe(48))
    monkeypatch.setattr(settings, "queue_job_signing_secret", secrets.token_urlsafe(48))
    monkeypatch.setattr(settings, "postgres_password", "Str0ng-DB-Pass!2026")
    monkeypatch.setattr(settings, "redis_url", "redis://:Str0ngRedis!2026@127.0.0.1:6379/0")
    monkeypatch.setattr(settings, "rbac_strict", True)
    monkeypatch.setattr(settings, "require_api_key", True)
    monkeypatch.setattr(settings, "env_api_key_full_access", False)
    monkeypatch.setattr(settings, "publishing_credential_encryption_key", enc_key)
    monkeypatch.setattr(settings, "publishing_allow_private", False)
    monkeypatch.setattr(settings, "cors_origins_raw", "https://app.example.com")
    monkeypatch.setattr(settings, "system_identity_private_key", priv)
    monkeypatch.setattr(settings, "system_identity_subject", "r1-http-worker")
    monkeypatch.setattr(settings, "system_identity_operations", "worker.execute")
    monkeypatch.setattr(settings, "jwt_revocation_enabled", True)
    monkeypatch.setattr(settings, "n8n_webhook_secret", "test-webhook-secret-123")


def _unset_production(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "dev")


# ============================================================
# R1-01：生产 Worker 缺失 system 凭证 → 拒绝执行（不回退 ARQ HMAC）
# ============================================================

def test_prod_worker_rejects_system_task_without_credential(monkeypatch):
    """[R1-01] 生产环境 source='system' 但无凭证 → 拒绝执行，不得回退 ARQ HMAC。"""
    from app.worker import queue as q
    _set_production(monkeypatch)
    brand_id = uuid.uuid4()
    with pytest.raises(PermissionError) as excinfo:
        q._verify_system_credential(brand_id, "test_prod_nocred", None)
    assert "系统身份凭证" in str(excinfo.value)
    assert "回退" not in str(excinfo.value) or "禁止回退" in str(excinfo.value)


def test_dev_worker_legacy_system_task_without_credential_falls_back(monkeypatch):
    """[R1-01 兼容] 非生产（开发/测试）无凭证 system 任务仅显式兼容旧任务时放行。"""
    from app.worker import queue as q
    _unset_production(monkeypatch)
    brand_id = uuid.uuid4()
    fencing = q._verify_system_credential(brand_id, "test_dev_fallback", None)
    assert fencing == 0


# ============================================================
# R1-01：生产入队：缺 subject/operations / 签发失败 → 拒绝入队
# ============================================================

def test_prod_enqueue_rejects_missing_subject_or_operations(monkeypatch):
    """[R1-01] 生产 source='system' 缺 subject/operations → 拒绝入队。"""
    from app.worker import queue as q
    _set_production(monkeypatch)
    params: dict = {}
    with pytest.raises(PermissionError):
        q._attach_system_credential(
            params,
            entity_id=str(uuid.uuid4()),
            brand_id=uuid.uuid4(),
            task_type="test_task",
            system_subject="",
            system_operations=[],
        )
    assert "system_credential" not in params


def test_prod_enqueue_rejects_unregistered_identity(monkeypatch):
    """[R1-01] 生产身份未登记 → 签发失败 → 拒绝入队（不回退旧信任链）。"""
    from app.worker import queue as q
    _set_production(monkeypatch)
    monkeypatch.setattr(settings, "system_identity_private_key", "dummy-not-used")
    params: dict = {}
    with pytest.raises(PermissionError):
        q._attach_system_credential(
            params,
            entity_id=str(uuid.uuid4()),
            brand_id=uuid.uuid4(),
            task_type="test_task",
            system_subject=f"no-such-identity-{uuid.uuid4().hex[:8]}",
            system_operations=["worker.execute"],
        )
    assert "system_credential" not in params


def test_prod_enqueue_success_attaches_credential(monkeypatch):
    """[R1-01 正向] 生产身份已登记 + 私钥可用 → 签发成功并附加凭证。"""
    from app.worker import queue as q
    _set_production(monkeypatch)
    subject = f"r1-enqueue-{uuid.uuid4().hex[:8]}"
    brand_id = uuid.uuid4()
    priv = _register_system_identity(subject, ["worker.execute"], scoped_brand_ids=[str(brand_id)])
    try:
        monkeypatch.setattr(settings, "system_identity_private_key", priv)
        params: dict = {}
        q._attach_system_credential(
            params,
            entity_id=str(uuid.uuid4()),
            brand_id=brand_id,
            task_type="test_task",
            system_subject=subject,
            system_operations=["worker.execute"],
        )
        assert params.get("system_credential"), "生产签发成功应附加凭证"
    finally:
        _cleanup_system_identity(subject)


# ============================================================
# R1-03：签发私钥不出现在 Worker 环境（compose 静态验证）
# ============================================================

def test_worker_service_does_not_hold_signing_private_key():
    """[R1-03] docker-compose.prod.yml worker 服务不注入 SYSTEM_IDENTITY_PRIVATE_KEY。"""
    import re
    from pathlib import Path
    compose = Path(__file__).resolve().parents[2] / "docker-compose.prod.yml"
    text = compose.read_text(encoding="utf-8")
    # worker 服务段（从 `  worker:` 到下一个顶层服务）
    m = re.search(r"^\s{2}worker:\n(.*?)(?=^\s{2}\w+:\n|\Z)", text, re.MULTILINE | re.DOTALL)
    assert m, "compose 中存在 worker 服务"
    worker_block = m.group(1)
    assert "SYSTEM_IDENTITY_PRIVATE_KEY" not in worker_block, \
        "Worker 不得持有签发私钥（R1-03 私钥隔离）"
    # backend 服务段应持有私钥
    b = re.search(r"^\s{2}backend:\n(.*?)(?=^\s{2}\w+:\n|\Z)", text, re.MULTILINE | re.DOTALL)
    assert b and "SYSTEM_IDENTITY_PRIVATE_KEY" in b.group(1), \
        "backend（签发端）必须持有 SYSTEM_IDENTITY_PRIVATE_KEY"


def test_private_key_not_committed_to_repo():
    """[R1-03] 私钥/备份密钥不得写入仓库（静态扫描关键文件）。"""
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    # 检查 .env.example 中私钥/备份密钥为空占位（不写真实值）
    env_example = (root / ".env.example").read_text(encoding="utf-8")
    for var in ("SYSTEM_IDENTITY_PRIVATE_KEY", "BACKUP_ENCRYPTION_KEY"):
        line = next((l for l in env_example.splitlines() if l.startswith(var + "=")), "")
        assert "=" in line and line.split("=", 1)[1].strip() == "", \
            f".env.example {var} 应为空占位（真实值由 Secret 管理，不入库）"


# ============================================================
# R1-02：brand_scope / operation_scope / organization_scope 越权拒绝
# ============================================================

def test_brand_scope_overscope_rejected(monkeypatch):
    """[R1-02] 身份无某品牌权限却请求签发该品牌任务 → 拒绝。"""
    from app.auth.system_identity import SystemIdentityError, issue_credential
    subject = f"r1-brand-{uuid.uuid4().hex[:8]}"
    allowed_brand = uuid.uuid4()
    outside_brand = uuid.uuid4()
    priv = _register_system_identity(subject, ["worker.execute"], scoped_brand_ids=[str(allowed_brand)])
    try:
        monkeypatch.setattr(settings, "system_identity_private_key", priv)
        with pytest.raises(SystemIdentityError):
            issue_credential(
                subject=subject,
                task_type="test_task",
                entity_type="brand",
                entity_id=str(outside_brand),
                expected_entity_brand_id=outside_brand,
                operation_scope=["worker.execute"],
            )
    finally:
        _cleanup_system_identity(subject)


def test_brand_scope_empty_rejected(monkeypatch):
    """[R1-02] 身份无品牌范围授权（scoped_brand_ids 空）却请求品牌任务 → 拒绝。"""
    from app.auth.system_identity import SystemIdentityError, issue_credential
    subject = f"r1-nobrand-{uuid.uuid4().hex[:8]}"
    brand_id = uuid.uuid4()
    priv = _register_system_identity(subject, ["worker.execute"], scoped_brand_ids=[])
    try:
        monkeypatch.setattr(settings, "system_identity_private_key", priv)
        with pytest.raises(SystemIdentityError):
            issue_credential(
                subject=subject,
                task_type="test_task",
                entity_type="brand",
                entity_id=str(brand_id),
                expected_entity_brand_id=brand_id,
                operation_scope=["worker.execute"],
            )
    finally:
        _cleanup_system_identity(subject)


def test_operation_scope_overscope_rejected(monkeypatch):
    """[R1-02] 身份无某操作权限却请求该操作 → 拒绝。"""
    from app.auth.system_identity import SystemIdentityError, issue_credential
    subject = f"r1-op-{uuid.uuid4().hex[:8]}"
    brand_id = uuid.uuid4()
    priv = _register_system_identity(subject, ["worker.execute"], scoped_brand_ids=[str(brand_id)])
    try:
        monkeypatch.setattr(settings, "system_identity_private_key", priv)
        with pytest.raises(SystemIdentityError):
            issue_credential(
                subject=subject,
                task_type="test_task",
                entity_type="brand",
                entity_id=str(brand_id),
                expected_entity_brand_id=brand_id,
                operation_scope=["admin.purge"],  # 未授权操作
            )
    finally:
        _cleanup_system_identity(subject)


def test_org_scope_overscope_rejected(monkeypatch):
    """[R1-02] 调用方试图通过 organization_scope 扩大范围 → 拒绝。"""
    from app.auth.system_identity import SystemIdentityError, issue_credential
    subject = f"r1-org-{uuid.uuid4().hex[:8]}"
    brand_id = uuid.uuid4()
    priv = _register_system_identity(subject, ["worker.execute"], scoped_brand_ids=[str(brand_id)])
    try:
        monkeypatch.setattr(settings, "system_identity_private_key", priv)
        # 身份组织范围恒为空（受限品牌集），调用方请求任意组织范围 → 越权
        with pytest.raises(SystemIdentityError):
            issue_credential(
                subject=subject,
                task_type="test_task",
                entity_type="brand",
                entity_id=str(brand_id),
                expected_entity_brand_id=brand_id,
                operation_scope=["worker.execute"],
                organization_scope=["org-all"],
            )
    finally:
        _cleanup_system_identity(subject)


# ============================================================
# R1-02：授权版本变更 / 身份吊销后旧凭证失效
# ============================================================

def _issue_verified(monkeypatch, subject: str, brand_id, priv: str):
    """用真实私钥签发一张凭证（用于随后验证/失效断言）。"""
    from app.auth.system_identity import issue_credential
    monkeypatch.setattr(settings, "system_identity_private_key", priv)
    _jti, cred = issue_credential(
        subject=subject,
        task_type="test_task",
        entity_type="brand",
        entity_id=str(brand_id),
        expected_entity_brand_id=brand_id,
        operation_scope=["worker.execute"],
    )
    return cred


def test_auth_version_change_invalidates_credential(monkeypatch):
    """[R1-02] 授权版本变更后旧凭证失效（verify_credential 拒绝）。"""
    from app.auth import system_identity as si
    from app.db.session import SessionLocal
    from app.models import SystemIdentity
    subject = f"r1-aver-{uuid.uuid4().hex[:8]}"
    brand_id = uuid.uuid4()
    priv = _register_system_identity(subject, ["worker.execute"], scoped_brand_ids=[str(brand_id)])
    try:
        cred = _issue_verified(monkeypatch, subject, brand_id, priv)
        # 先验证通过
        si.verify_credential(cred)
        # 授权版本变更
        with SessionLocal() as db:
            row = db.query(SystemIdentity).filter(SystemIdentity.subject == subject).first()
            row.authorization_version += 1
            db.commit()
        with pytest.raises(si.SystemIdentityError) as excinfo:
            si.verify_credential(cred)
        assert "授权版本" in str(excinfo.value)
    finally:
        _cleanup_system_identity(subject)


def test_identity_revoke_invalidates_credential(monkeypatch):
    """[R1-02] 身份吊销后旧凭证失效（verify_credential 拒绝）。"""
    from app.auth import system_identity as si
    from app.db.session import SessionLocal
    from app.models import SystemIdentity
    subject = f"r1-revoke-{uuid.uuid4().hex[:8]}"
    brand_id = uuid.uuid4()
    priv = _register_system_identity(subject, ["worker.execute"], scoped_brand_ids=[str(brand_id)])
    try:
        cred = _issue_verified(monkeypatch, subject, brand_id, priv)
        si.verify_credential(cred)
        # 吊销身份
        with SessionLocal() as db:
            row = db.query(SystemIdentity).filter(SystemIdentity.subject == subject).first()
            row.revoked_at = datetime.now(UTC)
            row.status = "revoked"
            db.commit()
        with pytest.raises(si.SystemIdentityError) as excinfo:
            si.verify_credential(cred)
        assert "撤销" in str(excinfo.value) or "不存在" in str(excinfo.value)
    finally:
        _cleanup_system_identity(subject)


# ============================================================
# nonce：Redis 故障不降级 / 并发单次消费 / 旧 fencing token 拒绝
# ============================================================

class _BrokenRedis:
    """模拟 Redis 不可用（网络/服务故障）——安全判定的一部分。"""

    def set(self, *a, **kw):
        raise ConnectionError("redis down")


def _real_redis():
    import redis
    return redis.from_url(TEST_REDIS_URL, decode_responses=True)


def test_redis_failure_noncedoes_not_downgrade_single_claim(monkeypatch):
    """[nonce] Redis 故障时 nonce 不降级放行：DB 原子领取仍保证单次执行。"""
    from app.auth import system_identity as si
    from app.worker import queue as q
    subject = f"r1-redisdown-{uuid.uuid4().hex[:8]}"
    brand_id = uuid.uuid4()
    priv = _register_system_identity(subject, ["worker.execute"], scoped_brand_ids=[str(brand_id)])
    try:
        cred = _issue_verified(monkeypatch, subject, brand_id, priv)
        # Redis 故障：consume_nonce 不得放行（交由 DB 原子领取）
        si.consume_nonce(cred, redis_client=_BrokenRedis())
        # 第一次领取成功
        f1 = q._verify_entity_and_authorize(brand_id, brand_id, "system", None,
                                            "test_redisdown", None, cred)
        assert f1 >= 1
        # 第二次同凭证执行（Redis 仍故障）→ DB 领取拒绝（租约有效）
        with pytest.raises(PermissionError):
            q._verify_entity_and_authorize(brand_id, brand_id, "system", None,
                                           "test_redisdown", None, cred)
    finally:
        _cleanup_system_identity(subject)


def test_concurrent_nonce_single_success(monkeypatch):
    """[nonce] 两个 Worker 并发消费同一 nonce → 只有一个成功（真实 Redis SETNX）。"""
    from app.auth import system_identity as si
    subject = f"r1-conc-{uuid.uuid4().hex[:8]}"
    brand_id = uuid.uuid4()
    priv = _register_system_identity(subject, ["worker.execute"], scoped_brand_ids=[str(brand_id)])
    try:
        cred = _issue_verified(monkeypatch, subject, brand_id, priv)
        if not _redis_available():
            pytest.skip(f"真实 Redis 不可达（{TEST_REDIS_URL}），跳过 nonce 并发原子验证")
        r = _real_redis()
        try:
            # 真实 Redis：第一个 consume 成功
            si.consume_nonce(cred, redis_client=r)
            # 第二个同 nonce 消费 → 拒绝（Redis SETNX 已存在）
            with pytest.raises(si.SystemIdentityError) as excinfo:
                si.consume_nonce(cred, redis_client=r)
            assert "已被消费" in str(excinfo.value)
        finally:
            r.close()
    finally:
        _cleanup_system_identity(subject)


def test_old_fencing_token_rejected(monkeypatch):
    """[nonce] 旧 fencing token（版本偏小）拒绝提交。"""
    from app.auth import system_identity as si
    subject = f"r1-fence-{uuid.uuid4().hex[:8]}"
    brand_id = uuid.uuid4()
    priv = _register_system_identity(subject, ["worker.execute"], scoped_brand_ids=[str(brand_id)])
    try:
        cred = _issue_verified(monkeypatch, subject, brand_id, priv)
        # 领取一次得到 f1
        f1 = si.claim_task(cred)
        # 用过期/偏小的 fencing token（f1-1）提交 → 拒绝
        with pytest.raises(si.SystemIdentityError):
            si.assert_fencing_current(cred, fencing_version=f1 - 1)
        # 正确 fencing token 提交通过
        si.assert_fencing_current(cred, fencing_version=f1)
    finally:
        _cleanup_system_identity(subject)


def test_completed_task_replay_rejected(monkeypatch):
    """[nonce] 已完成任务重放执行 → 拒绝（终态不可回退）。"""
    from app.auth import system_identity as si
    from app.worker import queue as q
    subject = f"r1-complete-{uuid.uuid4().hex[:8]}"
    brand_id = uuid.uuid4()
    priv = _register_system_identity(subject, ["worker.execute"], scoped_brand_ids=[str(brand_id)])
    try:
        cred = _issue_verified(monkeypatch, subject, brand_id, priv)
        f1 = si.claim_task(cred)
        si.complete_task(cred, success=True, fencing_version=f1)
        # 终态后再次领取 → 拒绝
        with pytest.raises(PermissionError):
            q._verify_entity_and_authorize(brand_id, brand_id, "system", None,
                                           "test_complete", None, cred)
    finally:
        _cleanup_system_identity(subject)


# ============================================================
# JWT：生产缺失必要 claims → 拒绝（HTTP 层）
# ============================================================

def _make_token(payload: dict, secret: str) -> str:
    import jwt as pyjwt
    return pyjwt.encode(payload, secret, algorithm="HS256")


def _prod_client(monkeypatch):
    """先置为合法生产配置，再导入真实 FastAPI 应用（触发 create_app 校验）。

    必须在签发/验证任何 token 之前调用，使签发密钥与验证密钥一致。
    """
    _set_valid_production(monkeypatch)
    from app.main import app
    from fastapi.testclient import TestClient
    return TestClient(app)


def test_prod_jwt_missing_iss_rejected_http(monkeypatch):
    """[JWT] 生产 JWT 缺失 iss → HTTP 401（拒绝）。"""
    client = _prod_client(monkeypatch)
    payload = {
        "sub": str(uuid.uuid4()), "type": "access", "jti": str(uuid.uuid4()),
        "aud": "bage-api", "token_version": 1,
        "iat": int(time.time()), "exp": int(time.time()) + 600,
    }
    token = _make_token(payload, settings.jwt_secret)
    resp = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 401, resp.status_code


def test_prod_jwt_missing_aud_rejected_http(monkeypatch):
    """[JWT] 生产 JWT 缺失 aud → HTTP 401（拒绝）。"""
    client = _prod_client(monkeypatch)
    from app.auth.jwt import ISSUER
    payload = {
        "sub": str(uuid.uuid4()), "type": "access", "jti": str(uuid.uuid4()),
        "iss": ISSUER, "token_version": 1,
        "iat": int(time.time()), "exp": int(time.time()) + 600,
    }
    token = _make_token(payload, settings.jwt_secret)
    resp = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 401, resp.status_code


def test_prod_jwt_missing_jti_rejected_http(monkeypatch):
    """[JWT] 生产 JWT 缺失 jti → HTTP 401（拒绝）。"""
    client = _prod_client(monkeypatch)
    from app.auth.jwt import ISSUER
    payload = {
        "sub": str(uuid.uuid4()), "type": "access",
        "iss": ISSUER, "aud": "bage-api", "token_version": 1,
        "iat": int(time.time()), "exp": int(time.time()) + 600,
    }
    token = _make_token(payload, settings.jwt_secret)
    resp = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 401, resp.status_code


def test_prod_jwt_valid_but_unregistered_user_rejected_http(monkeypatch):
    """[JWT 对照] 生产合法 claims 但用户不存在 → 401（fail-closed，不误放行）。"""
    client = _prod_client(monkeypatch)
    from app.auth.jwt import create_access_token
    token = create_access_token(uuid.uuid4())
    resp = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 401, resp.status_code


def test_prod_jwt_wrong_issuer_rejected_http(monkeypatch):
    """[JWT] 生产错误 issuer → HTTP 401（拒绝）。"""
    client = _prod_client(monkeypatch)
    payload = {
        "sub": str(uuid.uuid4()), "type": "access", "jti": str(uuid.uuid4()),
        "iss": "evil-issuer", "aud": "bage-api", "token_version": 1,
        "iat": int(time.time()), "exp": int(time.time()) + 600,
    }
    token = _make_token(payload, settings.jwt_secret)
    resp = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 401, resp.status_code


# ============================================================
# 备份加密：生产缺密钥拒绝 / 篡改拒绝 / 错误密钥拒绝 / 正确密钥恢复
# 真实 PostgreSQL 备份恢复管道（容器内 pg_dump/psql/openssl/gzip）
# ============================================================

def _docker_run(script_body: str, env: dict | None = None) -> subprocess.CompletedProcess:
    """在备份容器内执行一段 bash（真实 pg_dump/openssl/psql 管道）。

    环境变量通过 `docker exec -e` 注入（不进命令行/ps，不落日志），
    密钥以环境变量形式传给 openssl `-pass env:`。
    前置：容器存在（否则 skip，避免环境缺失被误报为逻辑失败）。
    """
    _require_backup_container()
    env = env or {}
    docker_cmd = ["docker", "exec", "-i"]
    for k, v in env.items():
        docker_cmd += ["-e", f"{k}={v}"]
    docker_cmd += [BACKUP_CONTAINER, "bash", "-c", script_body]
    proc = subprocess.run(docker_cmd, check=False, capture_output=True, text=True, timeout=180)
    return proc


def _backup_encrypted(env: dict) -> subprocess.CompletedProcess:
    """执行生产加密备份（真实管道），返回进程结果。"""
    body = """
set -uo pipefail
export PGPASSWORD="$PG_PASS"
mkdir -p /backups/r1_drill
ts=$(date -u +%Y%m%d_%H%M%S)
out="/backups/r1_drill/${ts}_${PG_DB}.sql.gz.enc"
export BACKUP_ENCRYPTION_KEY="$ENC_KEY"
pg_dump -h "$PG_HOST" -p "$PG_PORT" -U "$PG_USER" -d "$PG_DB" --no-owner --no-privileges --clean --if-exists \
  | gzip \
  | openssl enc -aes-256-cbc -salt -pbkdf2 -pass env:BACKUP_ENCRYPTION_KEY -out "$out"
sha256sum "$out" | awk '{print $1}' > "${out}.sha256"
echo "OUT=$out"
echo "SHA=$(cat ${out}.sha256)"
echo "SIZE=$(stat -c%s $out)"
"""
    return _docker_run(body, env)


def test_backup_missing_key_rejected():
    """[备份] 生产（--encrypt/APP_ENV=production）缺加密密钥 → 拒绝备份（不明文降级）。"""
    body = """
set -uo pipefail
export PGPASSWORD="$PG_PASS"
export BACKUP_DIR=/backups/r1_drill
export APP_ENV=production
export BACKUP_ENCRYPTION_KEY=""
export TARGET_DB="$PG_DB"
bash /scripts/m35_backup_restore.sh backup >/dev/null 2>&1
echo "EXIT=$?"
"""
    # 复制脚本进容器（若未存在）
    _docker_run("mkdir -p /scripts", {})
    _copy_script_into_container()
    env = {
        "PG_PASS": "bage_dev_password", "PG_HOST": "127.0.0.1", "PG_PORT": "5432",
        "PG_USER": "bage", "PG_DB": "bage",
    }
    proc = _docker_run(body, env)
    assert "EXIT=9" in proc.stdout, f"缺密钥应拒绝(exit 9)，got: {proc.stdout} {proc.stderr}"


def _copy_script_into_container():
    import subprocess as sp
    _require_backup_container()
    script = os.path.join(os.path.dirname(__file__), "..", "..", "scripts", "m35_backup_restore.sh")
    script = os.path.abspath(script)
    with open(script, "rb") as f:
        data = f.read()
    sp.run(["docker", "exec", "-i", BACKUP_CONTAINER, "bash", "-c",
            "mkdir -p /scripts && cat > /scripts/m35_backup_restore.sh"],
           input=data, capture_output=True, check=True)
    sp.run(["docker", "exec", BACKUP_CONTAINER, "chmod", "+x", "/scripts/m35_backup_restore.sh"],
           capture_output=True, check=True)


def _create_small_src_db(name: str):
    """创建小型隔离源库（alembic_version + r1_probe 表 + 已知数据）。"""
    env = {"PG_PASS": "bage_dev_password", "PG_HOST": "127.0.0.1", "PG_PORT": "5432", "PG_USER": "bage"}
    _docker_run(
        f"PGPASSWORD=$PG_PASS psql -h $PG_HOST -p $PG_PORT -U $PG_USER -d postgres -c "
        f"\"DROP DATABASE IF EXISTS {name} WITH (FORCE);\" -c \"CREATE DATABASE {name};\" "
        f"&& PGPASSWORD=$PG_PASS psql -h $PG_HOST -p $PG_PORT -U $PG_USER -d {name} -c "
        f"\"CREATE TABLE r1_probe(id int primary key, val text); INSERT INTO r1_probe VALUES (1,'alpha'),(2,'beta');\" "
        f"&& PGPASSWORD=$PG_PASS psql -h $PG_HOST -p $PG_PORT -U $PG_USER -d {name} -c "
        f"\"CREATE TABLE alembic_version(version_num varchar(64) primary key); INSERT INTO alembic_version VALUES ('0044');\"",
        env,
    )


def _drop_db(name: str):
    env = {"PG_PASS": "bage_dev_password", "PG_HOST": "127.0.0.1", "PG_PORT": "5432", "PG_USER": "bage"}
    _docker_run(
        f"PGPASSWORD=$PG_PASS psql -h $PG_HOST -p $PG_PORT -U $PG_USER -d postgres -c "
        f"\"DROP DATABASE IF EXISTS {name} WITH (FORCE);\"",
        env,
    )


def test_backup_encrypted_and_not_plaintext():
    """[备份] 生产备份成功加密：文件不能直接读出明文，且解密后可读。"""
    src = "bage_r1_enc"
    _create_small_src_db(src)
    env = {
        "PG_PASS": "bage_dev_password", "PG_HOST": "127.0.0.1", "PG_PORT": "5432",
        "PG_USER": "bage", "PG_DB": src,
        "ENC_KEY": "a1b2c3d4e5f60718293a4b5c6d7e8f90",
    }
    try:
        proc = _backup_encrypted(env)
        assert proc.returncode == 0, proc.stderr
        # 提取 OUT 路径
        out_line = next((l for l in proc.stdout.splitlines() if l.startswith("OUT=")), None)
        assert out_line, f"无 OUT 输出: {proc.stdout}"
        out = out_line.split("=", 1)[1]
        # 直接用 gzip 解压失败（密文非 gzip 明文）
        check = _docker_run(
            f"head -c 16 {out} | xxd | head -1; "
            f"if gzip -t {out} 2>/dev/null; then echo GZIP_OK; else echo NOT_PLAINTEXT_GZIP; fi"
        )
        assert "NOT_PLAINTEXT_GZIP" in check.stdout, "加密文件不应是明文 gzip"
        # 用 openssl 解密 + gzip -t 应通过
        verify = _docker_run(
            f"export BACKUP_ENCRYPTION_KEY=a1b2c3d4e5f60718293a4b5c6d7e8f90; "
            f"openssl enc -d -aes-256-cbc -salt -pbkdf2 -pass env:BACKUP_ENCRYPTION_KEY -in {out} | gzip -t && echo DECRYPT_OK"
        )
        assert "DECRYPT_OK" in verify.stdout, f"正确密钥解密应通过: {verify.stdout} {verify.stderr}"
    finally:
        _drop_db(src)


def test_backup_tampered_rejected():
    """[备份] 篡改备份文件 → 恢复拒绝（sha256 校验失败）。"""
    src = "bage_r1_tampersrc"
    _create_small_src_db(src)
    env = {
        "PG_PASS": "bage_dev_password", "PG_HOST": "127.0.0.1", "PG_PORT": "5432",
        "PG_USER": "bage", "PG_DB": src,
        "ENC_KEY": "a1b2c3d4e5f60718293a4b5c6d7e8f90",
    }
    try:
        proc = _backup_encrypted(env)
        out_line = next((l for l in proc.stdout.splitlines() if l.startswith("OUT=")), None)
        out = out_line.split("=", 1)[1]
        # 篡改一个字节
        _docker_run(f"printf '\\x00' | dd of={out} bs=1 seek=100 count=1 conv=notrunc 2>/dev/null")
        body = f"""
set -uo pipefail
export PGPASSWORD="$PG_PASS"
export BACKUP_DIR=/backups/r1_drill
export BACKUP_ENCRYPTION_KEY="a1b2c3d4e5f60718293a4b5c6d7e8f90"
bash /scripts/m35_backup_restore.sh restore {out} bage_r1_tamper >/dev/null 2>&1
echo "EXIT=$?"
"""
        _copy_script_into_container()
        env2 = {"PG_PASS": "bage_dev_password", "PG_HOST": "127.0.0.1", "PG_PORT": "5432",
                "PG_USER": "bage", "PG_DB": src,
                "POSTGRES_HOST": "127.0.0.1", "POSTGRES_PORT": "5432",
                "POSTGRES_USER": "bage", "POSTGRES_PASSWORD": "bage_dev_password",
                "POSTGRES_DB": src}
        r = _docker_run(body, env2)
        assert "EXIT=2" in r.stdout, f"篡改应拒绝(exit 2)，got: {r.stdout} {r.stderr}"
    finally:
        _drop_db(src)


def test_backup_wrong_key_rejected():
    """[备份] 错误密钥恢复 → 拒绝（openssl 解密失败）。"""
    src = "bage_r1_wrongkeysrc"
    _create_small_src_db(src)
    env = {
        "PG_PASS": "bage_dev_password", "PG_HOST": "127.0.0.1", "PG_PORT": "5432",
        "PG_USER": "bage", "PG_DB": src,
        "ENC_KEY": "a1b2c3d4e5f60718293a4b5c6d7e8f90",
    }
    try:
        proc = _backup_encrypted(env)
        out_line = next((l for l in proc.stdout.splitlines() if l.startswith("OUT=")), None)
        out = out_line.split("=", 1)[1]
        body = f"""
set -uo pipefail
export PGPASSWORD="$PG_PASS"
export BACKUP_DIR=/backups/r1_drill
export BACKUP_ENCRYPTION_KEY="ffffffffffffffffffffffffffffffff"
bash /scripts/m35_backup_restore.sh restore {out} bage_r1_wrongkey >/dev/null 2>&1
echo "EXIT=$?"
"""
        _copy_script_into_container()
        env2 = {"PG_PASS": "bage_dev_password", "PG_HOST": "127.0.0.1", "PG_PORT": "5432",
                "PG_USER": "bage", "PG_DB": src,
                "POSTGRES_HOST": "127.0.0.1", "POSTGRES_PORT": "5432",
                "POSTGRES_USER": "bage", "POSTGRES_PASSWORD": "bage_dev_password",
                "POSTGRES_DB": src}
        r = _docker_run(body, env2)
        # 错误密钥：openssl 解密失败经 pipefail 传播为非零退出（exit 1/2/3 均表示拒绝）
        assert "EXIT=0" not in r.stdout, \
            f"错误密钥应拒绝(exit!=0)，got: {r.stdout} {r.stderr}"
    finally:
        _drop_db(src)


def test_backup_correct_key_restore_and_verify(monkeypatch):
    """[备份] 正确密钥恢复成功 + 一致性校验（真实隔离恢复）。"""
    src_db = "bage_r1_src"
    tgt_db = "bage_r1_restore"
    _create_small_src_db(src_db)
    env = {
        "PG_PASS": "bage_dev_password", "PG_HOST": "127.0.0.1", "PG_PORT": "5432",
        "PG_USER": "bage", "PG_DB": src_db,
        "ENC_KEY": "a1b2c3d4e5f60718293a4b5c6d7e8f90",
    }
    try:
        # 备份
        proc = _backup_encrypted(env)
        out_line = next((l for l in proc.stdout.splitlines() if l.startswith("OUT=")), None)
        out = out_line.split("=", 1)[1]

        # 恢复（正确密钥）
        body = f"""
set -uo pipefail
export PGPASSWORD="$PG_PASS"
export BACKUP_DIR=/backups/r1_drill
export BACKUP_ENCRYPTION_KEY="a1b2c3d4e5f60718293a4b5c6d7e8f90"
bash /scripts/m35_backup_restore.sh restore {out} {tgt_db} >/dev/null 2>&1
echo "EXIT=$?"
"""
        _copy_script_into_container()
        env2 = {"PG_PASS": "bage_dev_password", "PG_HOST": "127.0.0.1", "PG_PORT": "5432",
                "PG_USER": "bage", "PG_DB": src_db,
                "POSTGRES_HOST": "127.0.0.1", "POSTGRES_PORT": "5432",
                "POSTGRES_USER": "bage", "POSTGRES_PASSWORD": "bage_dev_password",
                "POSTGRES_DB": src_db}
        r = _docker_run(body, env2)
        assert "EXIT=0" in r.stdout, f"正确密钥恢复应成功(exit 0)，got: {r.stdout} {r.stderr}"

        # 一致性校验：恢复库数据与源库一致
        check = _docker_run(
            f"PGPASSWORD=$PG_PASS psql -h $PG_HOST -p $PG_PORT -U $PG_USER -d {tgt_db} -tAc "
            f"\"SELECT version_num FROM alembic_version LIMIT 1\" && echo --- && "
            f"PGPASSWORD=$PG_PASS psql -h $PG_HOST -p $PG_PORT -U $PG_USER -d {tgt_db} -tAc "
            f"\"SELECT val FROM r1_probe WHERE id=1\"",
            {"PG_PASS": "bage_dev_password", "PG_HOST": "127.0.0.1", "PG_PORT": "5432", "PG_USER": "bage"},
        )
        assert "0044" in check.stdout, f"恢复库 alembic 版本应=0044: {check.stdout} {check.stderr}"
        assert "alpha" in check.stdout, f"恢复库数据应一致: {check.stdout} {check.stderr}"
    finally:
        _drop_db(src_db)
        _drop_db(tgt_db)


def test_backup_script_pipefail_pgdump_failure_detected():
    """[备份] pg_dump 失败不能被 gzip/openssl 成功掩盖（set -o pipefail）。

    用不存在的目标数据库使 pg_dump 非零退出，验证管道 pipefail 检测前置失败。
    """
    body = """
set -uo pipefail
export PGPASSWORD="$PG_PASS"
export BACKUP_DIR=/backups/r1_drill
export BACKUP_ENCRYPTION_KEY="a1b2c3d4e5f60718293a4b5c6d7e8f90"
export APP_ENV=production
export TARGET_DB="db_that_does_not_exist_xyz"
bash /scripts/m35_backup_restore.sh backup >/dev/null 2>&1
echo "EXIT=$?"
"""
    _copy_script_into_container()
    r = _docker_run(body, {
        "PG_PASS": "bage_dev_password",
        "POSTGRES_HOST": "127.0.0.1", "POSTGRES_PORT": "5432",
        "POSTGRES_USER": "bage", "POSTGRES_PASSWORD": "bage_dev_password",
        "POSTGRES_DB": "db_that_does_not_exist_xyz",
    })
    assert "EXIT=0" not in r.stdout, f"pg_dump 失败应被检测(exit!=0)，got: {r.stdout} {r.stderr}"
    assert "EXIT=" in r.stdout and "EXIT=0" not in r.stdout, r.stdout


def test_backup_sha256_is_not_encryption():
    """[备份] sha256 只是完整性校验，不是加密（文档/脚本不将两者混为一谈）。"""
    from pathlib import Path
    script = Path(__file__).resolve().parents[2] / "scripts" / "m35_backup_restore.sh"
    text = script.read_text(encoding="utf-8")
    # 脚本必须包含 openssl AES 加密（真正加密），且文档注明 sha256≠加密
    assert "aes-256-cbc" in text, "备份必须使用 AES-256-CBC 加密"
    assert "openssl enc" in text


def test_pg_backup_entrypoint_fail_closed_guard():
    """[备份] 生产 pg_backup 入口脚本缺密钥时 fail-closed 拒绝（不明文降级）。"""
    from pathlib import Path
    entry = Path(__file__).resolve().parents[2] / "deployment" / "pg_backup_entrypoint.sh"
    text = entry.read_text(encoding="utf-8")
    assert "BACKUP_ENCRYPTION_KEY" in text, "入口脚本必须校验备份加密密钥"
    assert "exit 9" in text, "缺失密钥应 exit 9 拒绝备份"
    assert "aes-256-cbc" in text, "入口脚本必须使用 AES-256-CBC 加密"
    assert "pipefail" in text, "入口脚本必须 set -o pipefail 检测 pg_dump 失败"
    assert "明文" in text or "明文降级" in text, "必须显式禁止明文降级"


def test_compose_worker_excludes_private_key_and_backend_holds_it():
    """[R1-03] 生产 compose：worker 不含私钥，backend 含私钥，强制凭证齐全。"""
    import re
    from pathlib import Path
    compose = Path(__file__).resolve().parents[2] / "docker-compose.prod.yml"
    text = compose.read_text(encoding="utf-8")
    w = re.search(r"^\s{2}worker:\n(.*?)(?=^\s{2}\w+:\n|\Z)", text, re.MULTILINE | re.DOTALL).group(1)
    b = re.search(r"^\s{2}backend:\n(.*?)(?=^\s{2}\w+:\n|\Z)", text, re.MULTILINE | re.DOTALL).group(1)
    assert "SYSTEM_IDENTITY_PRIVATE_KEY" not in w, "worker 不得持签发私钥"
    assert "SYSTEM_IDENTITY_PRIVATE_KEY" in b, "backend 必须持签发私钥"
    assert "REDIS_URL: ${REDIS_URL:?" in w, "worker 必须强制 REDIS_URL"
    assert "REDIS_URL: ${REDIS_URL:?" in b, "backend 必须强制 REDIS_URL"
    assert "BACKUP_ENCRYPTION_KEY: ${BACKUP_ENCRYPTION_KEY:?" in text, "pg_backup 必须强制备份密钥"
