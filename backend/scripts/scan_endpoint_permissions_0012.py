"""阶段 16.1 L2 验收：扫描所有业务端点是否挂载显式认证/权限依赖。

判定规则：
- 公开白名单（auth 登录注册、/health、/ready、docs/openapi）允许无依赖
- 其余端点必须在路由级 dependencies 或函数参数 Depends 中包含
  require_permission / require_role / require_authenticated 之一
输出未覆盖端点；退出码非 0 表示存在缺口。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.main import app  # noqa: E402

# 公开端点（无需认证）：前缀匹配
PUBLIC_PREFIXES = (
    "/health",
    "/ready",
    "/docs",
    "/redoc",
    "/openapi.json",
    "/api/v1/auth/login",
    "/api/v1/auth/register",
    "/api/v1/auth/refresh",
)

GUARD_KINDS = ("authenticated", "role", "permission")


def _has_guard(dependant) -> tuple[bool, str | None]:
    """递归检查依赖树中是否存在带 guard 标记的依赖。"""
    for sub in dependant.dependencies:
        guard = getattr(sub.call, "guard", None)
        if guard and guard[0] in GUARD_KINDS:
            return True, f"{guard[0]}:{guard[1] if len(guard) > 1 else ''}"
        found, detail = _has_guard(sub)
        if found:
            return True, detail
    return False, None


def main() -> int:
    total = 0
    missing: list[str] = []
    guarded = 0
    public = 0
    for route in app.routes:
        methods = getattr(route, "methods", None)
        path = getattr(route, "path", "")
        if not methods:
            continue
        if path.startswith(PUBLIC_PREFIXES):
            public += 1
            continue
        total += 1
        ok, _detail = _has_guard(route.dependant)
        if ok:
            guarded += 1
        else:
            missing.append(f"{sorted(methods)} {path}")

    print(f"业务端点总数(需保护): {total}")
    print(f"已挂载显式守卫: {guarded}")
    print(f"公开白名单端点: {public}")
    print(f"覆盖率: {guarded}/{total} = {guarded / total * 100:.1f}%")
    if missing:
        print("\n[未覆盖端点]")
        for m in missing:
            print("  -", m)
        return 1
    print("\n所有业务端点均已挂载显式认证/权限依赖 ✓")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
