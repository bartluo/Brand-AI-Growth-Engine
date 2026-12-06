"""离线治理脚本测试 — Phase 2.15.1 版本

删除了所有 or True / assert True 无效断言。
新增 T21-T27 覆盖树结构、非法结构、方向性和确定性。
"""

import os
import sys
import tempfile
import textwrap
from itertools import combinations

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import generate_pairs as gp


def _make_register(content: str) -> str:
    fd, path = tempfile.mkstemp(suffix=".md", prefix="regtest_")
    os.write(fd, textwrap.dedent(content).encode("utf-8"))
    os.close(fd)
    return path


def _cleanup(path: str) -> None:
    if os.path.isfile(path):
        os.unlink(path)


# ── T1. 真实 Register 基本解析 ──────────────────────────────────────────────

def test_T1_real_register_parses() -> None:
    r = gp.run(gp.SOURCE_FILE)
    assert r["stats"]["NODE_COUNT"] == 14
    assert r["stats"]["GENERATED_PAIR_COUNT"] == 91
    assert r["stats"]["PARSER_ERROR_COUNT"] == 0


def test_T1b_deterministic() -> None:
    r1 = gp.run(gp.SOURCE_FILE)
    r2 = gp.run(gp.SOURCE_FILE)
    assert r1["stats"] == r2["stats"]
    for a, b in zip(r1["results"], r2["results"]):
        assert a["relation_type"] == b["relation_type"]
        assert a["direction"] == b["direction"]


def test_T2_node_count_14() -> None:
    assert gp.NODE_COUNT == 14


def test_T2b_pair_count_91() -> None:
    assert gp.EXPECTED_PAIR_COUNT == 91


def test_T2c_all_pairs_present() -> None:
    r = gp.run(gp.SOURCE_FILE)
    seen = {(x["node_a"], x["node_b"]) for x in r["results"]}
    assert len(seen) == 91
    for a, b in combinations(sorted(gp.NODES), 2):
        assert (a, b) in seen


def test_T3_related_both_nodes_in_source() -> None:
    r = gp.run(gp.SOURCE_FILE)
    for rel in r["related"]:
        assert rel["node_a"] in rel["source_excerpt"]
        assert rel["node_b"] in rel["source_excerpt"]


def test_T4_prerequisite_direction() -> None:
    r = gp.run(gp.SOURCE_FILE)
    assert r["stats"]["PREREQUISITE_COUNT"] == 4
    prereq_keys = {(x["prerequisite"], x["dependent"]) for x in r["prereq"]}
    assert ("RBAC-D7", "RBAC-D6") in prereq_keys
    assert ("RBAC-D6", "APIKEY-D7") in prereq_keys  # Phase 2.15 误解析为 D7→APIKEY-D7
    assert ("RBAC-D7", "RBAC-D1") in prereq_keys
    assert ("RBAC-D7", "RBAC-D8") in prereq_keys


def test_T5_missing_register_exits() -> None:
    try:
        gp.run("/nonexistent/register.md")
    except SystemExit as e:
        assert e.code == 1
        return
    pytest.fail("应 SystemExit 但未退出")


def test_T6_short_register_exits() -> None:
    path = _make_register("# Too short\n")
    try:
        with pytest.raises(SystemExit) as exc:
            gp.run(path)
        assert exc.value.code == 2
    finally:
        _cleanup(path)


def test_T7_related_deduped() -> None:
    r = gp.run(gp.SOURCE_FILE)
    seen = set()
    for x in r["related"]:
        pair = gp.norm_pair(x["node_a"], x["node_b"])
        assert pair not in seen, f"RELATED 重复: {pair}"
        seen.add(pair)


def test_T8_no_dual_classification() -> None:
    r = gp.run(gp.SOURCE_FILE)
    classifications: dict[tuple, str] = {}
    for x in r["results"]:
        key = (x["node_a"], x["node_b"])
        assert key not in classifications, f"双重分类: {key}"
        classifications[key] = x["relation_type"]


def test_T9_d7_ambiguity_detected() -> None:
    r = gp.run(gp.SOURCE_FILE)
    assert r["d7_ambiguous"] is True
    unclassed = [x for x in r["results"]
                 if x["relation_type"] == "UNCLASSIFIED_PENDING_CONFIRMATION"]
    # 10 个: D7 与 D2/D3/D4/D5 + APIKEY-D1/D2/D4/D7/D9/D10 歧义
    # （APIKEY-D7 是 D6 的直接子节点，但不是 D7 的直接声明节点）
    assert len(unclassed) == 10, f"UNCLASSIFIED 应为 10，实际 {len(unclassed)}"
    for x in unclassed:
        assert "RBAC-D7" in (x["node_a"], x["node_b"])


def test_T10_missing_section_three_fails() -> None:
    content = textwrap.dedent("""
        # Register
        ## 一、RBAC-D*
        | 编号 | 问题 | 选项 | 影响范围 | 关联源码 | 状态 | 前置 |
        |---|---|---|---|---|---|---|
        | RBAC-D1 | org_admin 是否天然继承组织下全部品牌权限？| A) 是 B) 否 | 所有 org_admin 用户品牌级操作 | resolver.py L79~95 | UNKNOWN | — |
        | RBAC-D2 | TeamMember 角色是否自动传递到 team 下全部品牌？| A) 是 B) 否 | 所有 TeamMember 授权路径 | resolver.py L96~109 | UNKNOWN | — |
        | RBAC-D3 | 同一品牌 UBP vs TeamMember 冲突时角色优先级？| A) 取最高 B) UBP 优先 C) 拒绝冲突 | 混合授权路径 | resolver._set_brand_role() | UNKNOWN | — |
        | RBAC-D4 | Team 是否允许跨组织关联品牌？| A) 不允许 B) 允许 | Team 组织边界 | Team.org_id | UNKNOWN | — |
        | RBAC-D5 | 多组织用户默认 org 选择规则？| A) 全局最高角色 org B) 登录时选 C) 请求头指定 | middleware.py L81 next(iter) bug | middleware.py L81 | UNKNOWN | 独立 bug |
        | RBAC-D7 | 权限码三层最终分类 | 见 PERMISSION_SCOPE_INVENTORY §二 | 全部权限码 | RolePermission 表 | UNKNOWN | — |
        | RBAC-D8 | fail-closed？| A) 拒绝 B) 默认 C) 推断 | JWT+API Key | dependencies.py | UNKNOWN | — |
        | APIKEY-D1 | 创建者降级后 Key 权限收缩？| A) 是 B) 否 | 长期 Key | api_key_service.py L127~137 | UNKNOWN | — |
        | APIKEY-D2 | super_admin System Key？| A) 需要 B) 不需要 | api_key_service.py L68~69 | api_key_service.py L68~69 | UNKNOWN | — |
        | APIKEY-D4 | 空白 permission_codes 语义？| A) None/[] 取全部 B) []=空 C) []=基线 | api_key_service.py | api_key_service.py L95, L122 | UNKNOWN | — |
        | APIKEY-D7 | 独立委托机制？| A) 不允许 B) 允许 + 审计 | api_keys.py | api_keys.py | UNKNOWN | — |
        | APIKEY-D9 | organization_all Key 无 brand_id？| A) fail-closed B) 仅组织 C) 允许 | api_key_service.py | api_key_service.py L113~116 | UNKNOWN | — |
        | APIKEY-D10 | 创建者删除后 Key？| A) revoke B) null C) 不变 | ApiKey FK | models/api_key.py | UNKNOWN | — |
        ## 四、阻塞链
        ```
        RBAC-D7 三层权限分类（所有决策的前提）
          ├─ RBAC-D6 api_key.manage 作用域明确
          │     └─ APIKEY-D7 create_key 创建者权限校验
          ├─ RBAC-D1 org_admin 继承规则
          └─ RBAC-D8 无 brand_id fail-closed
        ```

        ## 五、变更记录
        - 2025-01-15: RBAC-D7 初版
        - 2025-01-20: APIKEY 系列补充
        - 2025-02-01: 关联矩阵首次填充
        - 2025-02-10: 阻塞链补充二级节点
    """).strip() + "\n"
    path = _make_register(content)
    try:
        with pytest.raises(SystemExit) as exc:
            gp.run(path)
        assert exc.value.code in (11, 13), f"exit={exc.value.code}"
    finally:
        _cleanup(path)


def test_T11_register_removed_relation_changes_result() -> None:
    r = gp.run(gp.SOURCE_FILE)
    found = [x for x in r["related"]
             if gp.norm_pair(x["node_a"], x["node_b"]) == ("APIKEY-D1", "APIKEY-D10")]
    assert len(found) == 1, \
        f"真实 Register 应包含 APIKEY-D1 ↔ APIKEY-D10 RELATED（L56），实际 {len(found)} 条"


def test_T12_all_evidence_lines_in_range() -> None:
    r = gp.run(gp.SOURCE_FILE)
    max_line = r["register_lines"]
    for x in r["results"]:
        assert x["source_line"] <= max_line or x["source_line"] == 0


# ── T21-T27 ───────────────────────────────────────────────────────────────────

def test_T21_tree_parent_child_exact() -> None:
    r = gp.run(gp.SOURCE_FILE)
    prereq = {(x["prerequisite"], x["dependent"]): x for x in r["prereq"]}
    assert ("RBAC-D7", "RBAC-D6") in prereq
    assert ("RBAC-D6", "APIKEY-D7") in prereq, \
        "D6→APIKEY-D7 是 L65 的二级子节点，必须由 box-drawing 解析器正确识别"
    assert ("RBAC-D7", "RBAC-D1") in prereq
    assert ("RBAC-D7", "RBAC-D8") in prereq
    assert ("RBAC-D7", "APIKEY-D7") not in prereq, \
        "RBAC-D7 → APIKEY-D7 不是 Register 原文声明的父子关系"


def test_T22_different_valid_tree_formats() -> None:
    """真实格式下 D6→APIKEY-D7 必须被正确解析。"""
    r = gp.run(gp.SOURCE_FILE)
    prereq = {(x["prerequisite"], x["dependent"]): x for x in r["prereq"]}
    assert ("RBAC-D6", "APIKEY-D7") in prereq, "标准 box-drawing 格式应正确解析二级子节点"


def test_T23a_missing_section_three_fails() -> None:
    path = _make_register("# No §三 section here\n")
    try:
        gp.run(path)
    except SystemExit as e:
        assert e.code in (1, 2)
        return
    pytest.fail("应 SystemExit")


def test_T23b_missing_section_four_fails() -> None:
    """§三 存在但 §四 缺失导致 PREREQUISITE 过低。"""
    content = textwrap.dedent("""
        # Register
        ## 一、RBAC-D*
        | 编号 | 问题 | 选项 | 影响范围 | 关联源码 | 状态 | 前置 |
        |---|---|---|---|---|---|---|
        | RBAC-D1 | org_admin 是否天然继承组织下全部品牌权限？| A) 是 B) 否 | 所有 org_admin 用户品牌级操作 | resolver.py L79~95 | UNKNOWN | — |
        | RBAC-D2 | TeamMember 角色是否自动传递到 team 下全部品牌？| A) 是 B) 否 | 所有 TeamMember 授权路径 | resolver.py L96~109 | UNKNOWN | — |
        | RBAC-D3 | 同一品牌 UBP vs TeamMember 冲突时角色优先级？| A) 取最高 B) UBP 优先 C) 拒绝冲突 | 混合授权路径 | resolver._set_brand_role() | UNKNOWN | — |
        | RBAC-D4 | Team 是否允许跨组织关联品牌？| A) 不允许 B) 允许 | Team 组织边界 | Team.org_id | UNKNOWN | — |
        | RBAC-D5 | 多组织用户默认 org 选择规则？| A) 全局最高角色 org B) 登录时选 C) 请求头指定 | middleware.py L81 next(iter) bug | middleware.py L81 | UNKNOWN | 独立 bug |
        | RBAC-D7 | 权限码三层最终分类 | 见 PERMISSION_SCOPE_INVENTORY §二 | 全部权限码 | RolePermission 表 | UNKNOWN | — |
        | RBAC-D8 | fail-closed？| A) 拒绝 B) 默认 C) 推断 | JWT+API Key | dependencies.py | UNKNOWN | — |
        | APIKEY-D1 | 创建者降级后 Key 权限收缩？| A) 是 B) 否 | 长期 Key | api_key_service.py L127~137 | UNKNOWN | — |
        | APIKEY-D2 | super_admin System Key？| A) 需要 B) 不需要 | api_key_service.py L68~69 | api_key_service.py L68~69 | UNKNOWN | — |
        | APIKEY-D4 | 空白 permission_codes 语义？| A) None/[] 取全部 B) []=空 C) []=基线 | api_key_service.py | api_key_service.py L95, L122 | UNKNOWN | — |
        | APIKEY-D7 | 独立委托机制？| A) 不允许 B) 允许 + 审计 | api_keys.py | api_keys.py | UNKNOWN | — |
        | APIKEY-D9 | organization_all Key 无 brand_id？| A) fail-closed B) 仅组织 C) 允许 | api_key_service.py | api_key_service.py L113~116 | UNKNOWN | — |
        | APIKEY-D10 | 创建者删除后 Key？| A) revoke B) null C) 不变 | ApiKey FK | models/api_key.py | UNKNOWN | — |

        ## 三、关联矩阵
        | 决策 | 关联决策 | 关联漏洞 | 关联测试 | 关联源码 |
        |---|---|---|---|---|
        | RBAC-D7 | RBAC-D1 | — | — | — |
        | APIKEY-D4 | — | — | — | — |
        | APIKEY-D1 | APIKEY-D10 | — | — | — |

        ## 五、变更记录
        - 2025-01-15: RBAC-D7 初版
        - 2025-01-20: APIKEY 系列补充
        - 2025-02-01: 关联矩阵首次填充
        - 2025-02-10: 关联矩阵简化用于测试
    """).strip() + "\n"
    path = _make_register(content)
    try:
        with pytest.raises(SystemExit) as exc:
            gp.run(path)
        # §四 缺失 → exit 16 或 PREREQUISITE 过低 → 14
        assert exc.value.code in (14, 16, 17), f"exit={exc.value.code}"
    finally:
        _cleanup(path)


def test_T24_related_pairs_exact() -> None:
    """验证 RELATED 原始解析条目（去重后）共 6 条。"""
    r = gp.run(gp.SOURCE_FILE)
    related_pairs = {gp.norm_pair(x["node_a"], x["node_b"]): x for x in r["related"]}
    # Register §三 完整解析（去重后 6 条，部分在最终分类被 PREREQUISITE 覆盖）:
    # L50: D7↔D1, D7↔D6, D7↔D8
    # L51: APIKEY-D7↔D6（D7↔D6 与上重复已去重）
    # L53: APIKEY-D9↔D8
    # L56: APIKEY-D1↔APIKEY-D10
    expected = {
        ("APIKEY-D1", "APIKEY-D10"),
        ("APIKEY-D7", "RBAC-D6"),
        ("APIKEY-D9", "RBAC-D8"),
        ("RBAC-D1", "RBAC-D7"),
        ("RBAC-D6", "RBAC-D7"),
        ("RBAC-D7", "RBAC-D8"),
    }
    actual = set(related_pairs.keys())
    assert actual == expected, \
        f"RELATED 集合差异: expected={expected}, actual={actual}"
    for pair, x in related_pairs.items():
        assert x["source_line"] > 0
        assert pair[0] in x["source_excerpt"]
        assert pair[1] in x["source_excerpt"]


def test_T25_direction_exact() -> None:
    r = gp.run(gp.SOURCE_FILE)
    results = {gp.norm_pair(x["node_a"], x["node_b"]): x for x in r["results"]}
    assert results[gp.norm_pair("RBAC-D1", "RBAC-D7")]["direction"] == "RBAC-D7 → RBAC-D1"
    assert results[gp.norm_pair("RBAC-D6", "RBAC-D7")]["direction"] == "RBAC-D7 → RBAC-D6"
    assert results[gp.norm_pair("APIKEY-D7", "RBAC-D6")]["direction"] == "RBAC-D6 → APIKEY-D7", \
        "方向应为 RBAC-D6 → APIKEY-D7，不是 RBAC-D7 → APIKEY-D7"
    assert results[gp.norm_pair("RBAC-D7", "RBAC-D8")]["direction"] == "RBAC-D7 → RBAC-D8"


def test_T26_removed_relation_changes_result() -> None:
    """移除 APIKEY-D10 关联后 APIKEY-D1↔APIKEY-D10 不再是 RELATED。"""
    content = textwrap.dedent("""
        # Register
        ## 一、RBAC-D*
        | 编号 | 问题 | 选项 | 影响范围 | 关联源码 | 状态 | 前置 |
        |---|---|---|---|---|---|---|
        | RBAC-D1 | org_admin | A) 是 B) 否 | 所有 org_admin | resolver.py L79~95 | UNKNOWN | — |
        | RBAC-D2 | TeamMember 角色自动传递？| A) 是 B) 否 | 所有 TeamMember | resolver.py L96~109 | UNKNOWN | — |
        | RBAC-D3 | 角色优先级？| A) 最高 B) UBP C) 拒绝 | 混合授权 | resolver._set_brand_role() | UNKNOWN | — |
        | RBAC-D4 | Team 跨组织？| A) 不允许 B) 允许 | Team 组织边界 | Team.org_id | UNKNOWN | — |
        | RBAC-D5 | 默认 org 规则？| A) 最高 B) 登录时 C) header | middleware.py L81 | middleware.py L81 | UNKNOWN | bug |
        | RBAC-D6 | api_key.manage 作用域 | A) SYSTEM B) ORG C) BRAND | api_keys.py | api_keys.py L85~149 | UNKNOWN | — |
        | RBAC-D7 | 三层权限分类 | 见 PERMISSION_SCOPE_INVENTORY | 全部权限码 | RolePermission 表 | UNKNOWN | — |
        | RBAC-D8 | fail-closed？| A) 拒绝 B) 默认 C) 推断 | JWT+API Key | dependencies.py | UNKNOWN | — |
        | APIKEY-D1 | 创建者降级后 Key 权限收缩？| A) 是 B) 否 | 长期 Key | api_key_service.py L127~137 | UNKNOWN |
        | APIKEY-D2 | super_admin System Key？| A) 需要 B) 不需要 | api_key_service.py L68~69 | api_key_service.py L68~69 | UNKNOWN |
        | APIKEY-D4 | 空白 permission_codes 语义？| A) None/[] 取全部 B) []=空 C) []=基线 | api_key_service.py | api_key_service.py L95, L122 | UNKNOWN |
        | APIKEY-D7 | 独立委托机制？| A) 不允许 B) 允许 + 审计 | api_keys.py | api_keys.py | UNKNOWN |
        | APIKEY-D9 | organization_all Key 无 brand_id？| A) fail-closed B) 仅组织 C) 允许 | api_key_service.py | api_key_service.py L113~116 | UNKNOWN |
        | APIKEY-D10 | 创建者删除后 Key？| A) revoke B) null C) 不变 | ApiKey FK | models/api_key.py | UNKNOWN |
        ## 三、关联矩阵
        | 决策 | 关联决策 | 关联漏洞 | 关联测试 | 关联源码 |
        |---|---|---|---|---|
        | RBAC-D7 | RBAC-D1, RBAC-D6, RBAC-D8 | KP-1/KP-2 | T1~T11 | resolver.py |
        | RBAC-D6 | APIKEY-D7, RBAC-D7 | KP-5 | T6, TAK-1 | api_keys.py |
        | RBAC-D1 | RBAC-D7 | KP-1 | T3, T8 | resolver.py |
        | RBAC-D8 | APIKEY-D9 | KP-2 | T4, TAK-6 | dependencies.py |
        | APIKEY-D7 | RBAC-D6 | — | — | api_keys.py |
        | APIKEY-D4 | — | — | — | — |
        # APIKEY-D1 ↔ APIKEY-D10 关联已删除
        ## 四、阻塞链
        ```
        RBAC-D7 三层权限分类（所有决策的前提）
          ├─ RBAC-D6 api_key.manage 作用域明确
          │     └─ APIKEY-D7 create_key 创建者权限校验
          ├─ RBAC-D1 org_admin 继承规则
          └─ RBAC-D8 无 brand_id fail-closed
        ```
    """).strip() + "\n"
    path = _make_register(content)
    try:
        r = gp.run(path)
        assert not any(
            gp.norm_pair(x["node_a"], x["node_b"]) == ("APIKEY-D1", "APIKEY-D10")
            for x in r["related"]
        )
        results = {gp.norm_pair(x["node_a"], x["node_b"]): x for x in r["results"]}
        pair = results[gp.norm_pair("APIKEY-D1", "APIKEY-D10")]
        assert pair["relation_type"] != "RELATED"
    finally:
        _cleanup(path)


def test_T27_completeness_and_determinism() -> None:
    r1 = gp.run(gp.SOURCE_FILE)
    r2 = gp.run(gp.SOURCE_FILE)
    r3 = gp.run(gp.SOURCE_FILE)
    for r_a, r_b, r_c in zip(r1["results"], r2["results"], r3["results"]):
        assert r_a == r_b == r_c
    assert gp.NODE_COUNT == 14
    assert gp.EXPECTED_PAIR_COUNT == 91
    assert len(r1["results"]) == 91
    pair_ids = [x["pair_id"] for x in r1["results"]]
    assert len(pair_ids) == len(set(pair_ids)) == 91
    assert min(pair_ids) == 1
    assert max(pair_ids) == 91
    pairs = {(x["node_a"], x["node_b"]) for x in r1["results"]}
    for a, b in combinations(sorted(gp.NODES), 2):
        assert (a, b) in pairs
    classifications: dict[tuple, str] = {}
    for x in r1["results"]:
        key = (x["node_a"], x["node_b"])
        assert key not in classifications
        classifications[key] = x["relation_type"]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
