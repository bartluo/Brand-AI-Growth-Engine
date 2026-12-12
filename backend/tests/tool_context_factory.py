"""P1-10E-R1 测试专用 ToolExecutionContext 工厂（生产代码禁止引用）。"""
from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone

from app.auth.tool_authorization import TOOL_PERMISSIONS
from app.auth.tool_context import TEST_TRUST, ToolExecutionContext


def all_tool_permissions() -> frozenset[str]:
    return frozenset(TOOL_PERMISSIONS.values())


def make_tool_context(
    *,
    brand_ids: Iterable[uuid.UUID | str],
    permission_codes: Iterable[str] | None = None,
    actor_id: str = "p1-10e-r1-test",
    org_id: uuid.UUID | str | None = None,
    execution_source: str = "test",
    is_super_admin: bool = False,
    originating_run_id: uuid.UUID | str | None = None,
    fencing_token: str | None = None,
    job_id: str | None = None,
) -> ToolExecutionContext:
    """显式构造测试上下文；不会成为生产入口。"""
    brands = frozenset(uuid.UUID(str(b)) for b in brand_ids)
    permissions = frozenset(permission_codes) if permission_codes is not None else all_tool_permissions()
    now = datetime.now(timezone.utc)
    return ToolExecutionContext(
        actor_type="delegated",
        actor_id=actor_id,
        auth_type="jwt",
        api_key_id=None,
        org_id=uuid.UUID(str(org_id)) if org_id is not None else None,
        allowed_brand_ids=brands,
        permission_codes=permissions,
        execution_source=execution_source,
        originating_run_id=uuid.UUID(str(originating_run_id)) if originating_run_id else None,
        delegated_by=f"test:{actor_id}",
        authorization_timestamp=now,
        expires_at=now + timedelta(minutes=30),
        fencing_token=fencing_token,
        job_id=job_id,
        is_super_admin=is_super_admin,
        _trust=TEST_TRUST,
    )
