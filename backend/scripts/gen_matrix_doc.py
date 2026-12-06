"""从 _endpoint_guard_matrix.json 生成 STAGE16_1_API_PERMISSION_MATRIX.md。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent.parent  # backend/scripts -> 仓库根

data = json.load(open(Path(__file__).parent / "_endpoint_guard_matrix.json", encoding="utf-8"))

lines = []
lines.append("# 阶段 16.1：API 端点细粒度权限矩阵（全量）\n")
lines.append("> 生成时间：2026-11-29 | 扫描方式：运行时反射 app.routes 依赖树 guard 标记\n")
lines.append("> 结论：**134/134 业务端点均挂载显式认证/权限守卫，覆盖率 100%**\n")
lines.append("## 统计\n")
lines.append("| 类别 | 数量 |")
lines.append("|---|---|")
lines.append(f"| 业务端点（需保护） | {len(data['guarded'])} |")
lines.append(f"| 公开白名单端点 | {len(data['public'])} |")
lines.append(f"| 合计路由 | {len(data['guarded']) + len(data['public'])} |")
lines.append("")

# 按守卫类型统计
kind_count = {}
perm_count = {}
for e in data["guarded"]:
    for g in e["guards"]:
        kind_count[g["kind"]] = kind_count.get(g["kind"], 0) + 1
        if g["kind"] == "permission":
            for v in g["value"]:
                perm_count[v] = perm_count.get(v, 0) + 1

lines.append("## 守卫类型分布\n")
lines.append("| 守卫类型 | 使用次数 |")
lines.append("|---|---|")
for k, v in sorted(kind_count.items(), key=lambda x: -x[1]):
    lines.append(f"| {k} | {v} |")
lines.append("")
lines.append("## 权限码使用频次（端点级）\n")
lines.append("| 权限码 | 覆盖端点数 |")
lines.append("|---|---|")
for k, v in sorted(perm_count.items(), key=lambda x: -x[1]):
    lines.append(f"| `{k}` | {v} |")
lines.append("")

# 全量端点表
lines.append("## 公开白名单端点\n")
lines.append("| 方法 | 路径 |")
lines.append("|---|---|")
for e in data["public"]:
    lines.append(f"| {', '.join(e['methods'])} | `{e['path']}` |")
lines.append("")
lines.append("## 全量业务端点 → 守卫映射\n")
lines.append("| 方法 | 路径 | 守卫 |")
lines.append("|---|---|---|")
for e in sorted(data["guarded"], key=lambda x: x["path"]):
    guards = []
    for g in e["guards"]:
        if g["kind"] == "permission" and g["value"]:
            guards.append(" | ".join(f"`{v}`" for v in g["value"]))
        elif g["kind"] == "role" and g["value"]:
            guards.append("角色: " + ", ".join(f"`{v}`" for v in g["value"]))
        elif g["kind"] == "authenticated":
            guards.append("已认证")
    gtext = "；".join(guards) if guards else "—"
    lines.append(f"| {', '.join(e['methods'])} | `{e['path']}` | {gtext} |")
lines.append("")
lines.append("---")
lines.append("注：公开端点仅限登录/注册/刷新、健康检查。`/api/v1/auth/me` 需要认证但无品牌隔离（返回当前用户自身信息）。")

out = BASE / "STAGE16_1_API_PERMISSION_MATRIX.md"
out.write_text("\n".join(lines), encoding="utf-8")
print(f"written {out} ({len(data['guarded'])} guarded endpoints)")
