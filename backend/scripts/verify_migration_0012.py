"""迁移 0012 结果验证（阶段 16.1）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db.session import SessionLocal
from app.models import Permission, Role, RolePermission
from sqlalchemy import text, select, func

with SessionLocal() as db:
    cols = db.execute(text(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name='api_keys' ORDER BY ordinal_position"
    )).all()
    print("api_keys 列数:", len(cols))
    print([c[0] for c in cols])

    acols = [c[0] for c in db.execute(text(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name='audit_logs' ORDER BY ordinal_position"
    )).all()]
    print("audit_logs 含新列:", [n for n in
          ["auth_type", "org_id", "api_key_id", "role_code", "request_id"] if n in acols])

    print("permissions 总数:", db.execute(select(func.count()).select_from(Permission)).scalar_one())
    print("role_permissions 总数:", db.execute(select(func.count()).select_from(RolePermission)).scalar_one())

    for pc in ["dashboard.view", "api_key.manage", "fact.edit", "product.edit"]:
        rows = db.execute(text(
            "SELECT r.code FROM role_permissions rp "
            "JOIN roles r ON r.id = rp.role_id WHERE rp.permission_code = :c"
        ), {"c": pc}).all()
        print(f"  {pc} ->", [r[0] for r in rows])

    # 索引验证
    idx = db.execute(text(
        "SELECT indexname FROM pg_indexes WHERE tablename='audit_logs' "
        "AND indexname LIKE 'ix_audit_logs_%'"
    )).all()
    print("audit_logs 新索引:", [i[0] for i in idx])
