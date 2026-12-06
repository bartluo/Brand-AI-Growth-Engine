"""阶段16验收脚本：端点级权限保护扫描。
只读分析，不改任何代码。输出每个 HTTP 端点的权限依赖分类。
"""
import ast
import json
from pathlib import Path

ROUTERS_DIR = Path(r"d:\Brand AI Growth Engine\backend\app\routers")

AUTH_DEPS = {
    "require_permission", "require_role", "get_current_user",
    "get_resolved_user", "_validate_brand_access",
}
# 端点函数体内手工鉴权的关键调用（非 Depends 但同样生效）
MANUAL_AUTH = {"_validate_brand_access", "get_current_user", "ResolvedUser"}


def endpoint_protection(file: Path):
    tree = ast.parse(file.read_text(encoding="utf-8"))
    results = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        http = None
        route_path = ""
        for deco in node.decorator_list:
            if isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute):
                if deco.func.attr in ("get", "post", "put", "patch", "delete"):
                    http = deco.func.attr.upper()
                    if deco.args and isinstance(deco.args[0], ast.Constant):
                        route_path = deco.args[0].value
        if not http:
            continue
        deps = set()
        # 函数参数里的 Depends(...)
        args = node.args.args + node.args.kwonlyargs
        for arg in args:
            d = arg.annotation
            # 默认值里的 Depends
        for default in list(node.args.defaults) + [d for d in node.args.kw_defaults if d]:
            if isinstance(default, ast.Call):
                fn = default.func
                name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
                if name == "Depends" and default.args:
                    inner = default.args[0]
                    iname = inner.attr if isinstance(inner, ast.Attribute) else getattr(inner, "id", "")
                    deps.add(iname)
                    # require_permission("xxx") 形式
                    if iname in ("require_permission", "require_role") and inner.args if isinstance(inner, ast.Call) else False:
                        pass
        # 函数体内手工鉴权调用
        body_src = ast.get_source_segment(file.read_text(encoding="utf-8"), node) or ""
        manual = [m for m in MANUAL_AUTH if m in body_src]
        protected = bool(deps & AUTH_DEPS) or bool(manual)
        results.append({
            "file": file.name,
            "endpoint": f"{http} {route_path}",
            "func": node.name,
            "depends": sorted(deps),
            "manual": manual,
            "protected": protected,
        })
    return results


def main():
    all_eps = []
    for f in sorted(ROUTERS_DIR.glob("*.py")):
        if f.name == "__init__.py":
            continue
        all_eps.extend(endpoint_protection(f))
    unprotected = [e for e in all_eps if not e["protected"]]
    print(f"总端点数: {len(all_eps)}")
    print(f"显式权限保护端点: {len(all_eps) - len(unprotected)}")
    print(f"无端点级权限依赖端点: {len(unprotected)}")
    print("\n=== 显式保护端点 ===")
    for e in all_eps:
        if e["protected"]:
            print(f"  [OK] {e['file']:22} {e['endpoint']:40} deps={e['depends']} manual={e['manual']}")
    print("\n=== 无端点级权限依赖（仅靠中间件/无保护） ===")
    by_file = {}
    for e in unprotected:
        by_file.setdefault(e["file"], []).append(e)
    for f, eps in sorted(by_file.items()):
        print(f"\n  {f} ({len(eps)}个):")
        for e in eps:
            print(f"    - {e['endpoint']:42} func={e['func']} deps={e['depends']}")
    Path(r"d:\Brand AI Growth Engine\backend\scripts\_endpoint_scan.json").write_text(
        json.dumps(all_eps, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
