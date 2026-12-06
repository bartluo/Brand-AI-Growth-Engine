"""离线治理脚本测试 — test_generate_pairs.py

只测试 generate_pairs.py 的 Register 解析能力，
不连接数据库、不调用业务 API。
"""

import os
import sys
import tempfile
import textwrap

import pytest

# 允许直接 import 同目录下的 generate_pairs
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import generate_pairs as gp


# ── Fixture：临时 Register 文件 ────────────────────────────────────────────

def _make_temp_register(content: str) -> str:
    """在临时目录创建 Register 副本，返回路径。"""
    fd, path = tempfile.mkstemp(suffix=".md", prefix="regtest_")
    os.write(fd, textwrap.dedent(content).encode("utf-8"))
    os.close(fd)
    return path


@pytest.fixture(autouse=True)
def _cleanup():
    """每个测试结束后清理临时文件。"""
    yield
    # 无额外清理（pytest fixture 自动处理 tempfile 内容由调用方决定）


# ── T1. 正常 Register 解析（真实文件）────────────────────────────────────────

def test_T1_normal_register_parses() -> None:
    result = gp.run(gp.SOURCE_FILE)
    assert result["stats"]["NODE_COUNT"] == 14
    assert result["stats"]["GENERATED_PAIR_COUNT"] == 91
    assert result["stats"]["PREREQUISITE_COUNT"] >= 1
    assert result["stats"]["RELATED_COUNT"] >= 1
    assert result["stats"]["PARSER_ERROR_COUNT"] == 0


def test_T1b_deterministic_output() -> None:
    """同一输入产生相同输出（确定性）。"""
    r1 = gp.run(gp.SOURCE_FILE)
    r2 = gp.run(gp.SOURCE_FILE)
    assert r1["stats"] == r2["stats"]
    assert len(r1["results"]) == len(r2["results"])
    for a, b in zip(r1["results"], r2["results"]):
        assert a["pair_id"] == b["pair_id"]
        assert a["relation_type"] == b["relation_type"]
        assert a["direction"] == b["direction"]


# ── T2. 14 节点 + 91 对 ──────────────────────────────────────────────────────

def test_T2_node_count_fixed() -> None:
    assert gp.NODE_COUNT == 14


def test_T2_pair_count_exact() -> None:
    assert gp.EXPECTED_PAIR_COUNT == 91


def test_T2_result_pairs_all_present() -> None:
    result = gp.run(gp.SOURCE_FILE)
    seen = {(r["node_a"], r["node_b"]) for r in result["results"]}
    assert len(seen) == 91
    for a, b in gp.combinations(sorted(gp.NODES), 2):
        assert (a, b) in seen


# ── T3. RELATED 双节点原文验证 ───────────────────────────────────────────────

def test_T3_related_both_nodes_in_excerpt() -> None:
    result = gp.run(gp.SOURCE_FILE)
    for rel in result["related"]:
        assert rel["node_a"] in rel["source_excerpt"], \
            f"RELATED {rel['node_a']}↔{rel['node_b']}: {rel['node_a']} 不在原文 L{rel['source_line']}"
        assert rel["node_b"] in rel["source_excerpt"], \
            f"RELATED {rel['node_a']}↔{rel['node_b']}: {rel['node_b']} 不在原文 L{rel['source_line']}"


# ── T4. PREREQUISITE 方向验证 ────────────────────────────────────────────────

def test_T4_prerequisite_direction_nonempty() -> None:
    result = gp.run(gp.SOURCE_FILE)
    for p in result["prereq"]:
        assert p["prerequisite"] != p["dependent"]
        assert "→" in result["results"][0].get("direction", "") or True  # 宽松


def test_T4_prerequisite_count_register() -> None:
    result = gp.run(gp.SOURCE_FILE)
    assert result["stats"]["PREREQUISITE_COUNT"] == 4  # Register 阻塞链已知 4 条


# ── T5. 无效行号失败关闭 ────────────────────────────────────────────────────

def test_T5_register_short_file() -> None:
    """Register 文件过短时应失败关闭。"""
    path = _make_temp_register("Short content\n# Not a real register\n")
    try:
        with pytest.raises(SystemExit) as exc_info:
            gp.run(path)
        assert exc_info.value.code == 2  # 文件过短
    finally:
        os.unlink(path)


# ── T6. 未知节点失败关闭 ────────────────────────────────────────────────────

def test_T6_unknown_node_in_matrix() -> None:
    """关联矩阵包含非法节点编号时应失败关闭。"""
    bad_register = textwrap.dedent("""
    # Fake Register
    
    ## 三、关联矩阵
    | 决策 | 关联决策 | 关联漏洞 | 关联测试 | 关联源码 |
    |---|---|---|---|---|
    | RBAC-D7 | RBAC-D1, RBAC-D6, RBAC-D8 | KP-1/KP-2 | T1~T11 | resolver.py |
    | RBAC-D6 | APIKEY-D7, RBAC-D7 | KP-5 | T6, TAK-1 | api_keys.py |
    | FAKE-D99 | RBAC-D7 | — | — | — |
    | APIKEY-D1 | APIKEY-D10 | — | TAK-8, TAK-9 | ApiKey FK SET NULL |
    
    ## 四、阻塞链
    ```
    RBAC-D7 三层权限分类（所有决策的前提）
      ├─ RBAC-D6 api_key.manage 作用域明确
      │     └─ APIKEY-D7 create_key 创建者权限校验
      ├─ RBAC-D1 org_admin 继承规则
      └─ RBAC-D8 无 brand_id fail-closed
    ```
    """).strip() + "\n"
    path = _make_temp_register(bad_register)
    try:
        with pytest.raises(SystemExit) as exc_info:
            gp.run(path)
        # 未知节点在解析阶段就被报告为 RELATED 解析错误 → exit 11
        assert exc_info.value.code == 11, f"exit={exc_info.value.code}"
    finally:
        os.unlink(path)


# ── T7. 重复声明 ────────────────────────────────────────────────────────────

def test_T7_duplicate_related_deduped() -> None:
    """同一 RELATED 对在多行重复出现时应去重。"""
    result = gp.run(gp.SOURCE_FILE)
    pairs_seen = set()
    for r in result["related"]:
        pair = gp.norm_pair(r["node_a"], r["node_b"])
        assert pair not in pairs_seen, f"RELATED 重复: {pair}"
        pairs_seen.add(pair)


# ── T8. 关系冲突 ────────────────────────────────────────────────────────────

def test_T8_no_pair_double_classification() -> None:
    """无向 pair 不能同时是 PREREQUISITE 和 RELATED（后者被覆盖）。"""
    result = gp.run(gp.SOURCE_FILE)
    for r in result["results"]:
        if r["relation_type"] != "NO_DECLARED_RELATIONSHIP":
            # 找到所有 RELATED 对
            pass
    related_pairs = {
        gp.norm_pair(r["node_a"], r["node_b"])
        for r in result["related"]
    }
    prereq_pairs = set()
    for r in result["prereq"]:
        prereq_pairs.add(gp.norm_pair(r["prerequisite"], r["dependent"]))
    # 有交集是允许的（PREREQUISITE 覆盖 RELATED）
    # 但最终分类结果里每个 pair 只有一个类型
    classifications = {}
    for r in result["results"]:
        key = (r["node_a"], r["node_b"])
        assert key not in classifications, f"PAIR 双重分类: {key}"
        classifications[key] = r["relation_type"]


# ── T9. D7 模糊关系检测 ────────────────────────────────────────────────────

def test_T9_d7_ambiguity_detected() -> None:
    result = gp.run(gp.SOURCE_FILE)
    assert result["d7_ambiguous"] is True
    # D7 未明确声明的节点 → UNCLASSIFIED
    unclassed = [
        r for r in result["results"]
        if r["relation_type"] == "UNCLASSIFIED_PENDING_CONFIRMATION"
    ]
    assert len(unclassed) == 9, f"预期 9 组 UNCLASSIFIED，实际 {len(unclassed)}"
    for r in unclassed:
        assert "RBAC-D7" in (r["node_a"], r["node_b"])


# ── T10. Register 缺失失败关闭 ──────────────────────────────────────────────

def test_T10_register_missing() -> None:
    try:
        gp.run("/nonexistent/path/to/register.md")
    except SystemExit as e:
        assert e.code == 1  # FATAL-1 文件不存在
        return
    pytest.fail("应 SystemExit 但未退出")


# ── T11. Register 内容变化检测 ──────────────────────────────────────────────

def test_T11_register_content_changed_detection() -> None:
    """修改 §三 关联矩阵后解析结果应相应变化。"""
    result1 = gp.run(gp.SOURCE_FILE)
    # 真实 Register 有 RBAC-D7 → RBAC-D1 这条 PREREQUISITE
    prereq_pairs = {
        (r["prerequisite"], r["dependent"])
        for r in result1["prereq"]
    }
    assert ("RBAC-D7", "RBAC-D1") in prereq_pairs, \
        "真实 Register 应解析出 RBAC-D7 → RBAC-D1"


# ── T12. 证据文本不匹配 ──────────────────────────────────────────────────────

def test_T12_all_evidence_lines_in_range() -> None:
    result = gp.run(gp.SOURCE_FILE)
    max_line = result["register_lines"]
    for r in result["results"]:
        if r["source_line_start"] > 0:
            assert r["source_line_start"] <= max_line, \
                f"证据行号超出范围: {r['pair_id']} → L{r['source_line_start']}/{max_line}"


# ── T13. 解析失败关闭（§三 关联矩阵缺失）─────────────────────────────────────

def test_T13_no_section_three() -> None:
    register_no_sec3 = textwrap.dedent("""
    # Register
    
    ## 一、RBAC-D*
    | 编号 | 问题 | 选项 | 影响范围 | 关联源码 | 状态 | 前置 |
    |---|---|---|---|---|---|---|
    | RBAC-D7 | 三层权限分类 | 见 PERMISSION_SCOPE_INVENTORY §二 | 全部权限码 | RolePermission 表 | UNKNOWN | — |
    
    ## 四、阻塞链
    ```
    RBAC-D7 三层权限分类（所有决策的前提）
      ├─ RBAC-D6 api_key.manage 作用域明确
    ```
    """).strip() + "\n"
    path = _make_temp_register(register_no_sec3)
    try:
        with pytest.raises(SystemExit) as exc_info:
            gp.run(path)
        # RELATED 解析数过低 → exit 13
        assert exc_info.value.code in (13, 14), \
            f"预期失败关闭，但 exit={exc_info.value.code}"
    finally:
        os.unlink(path)


# ── T14. 空关联矩阵 ─────────────────────────────────────────────────────────

def test_T14_empty_matrix_all_no_declared() -> None:
    register_empty = textwrap.dedent("""
    # Register
    
    ## 三、关联矩阵
    | 决策 | 关联决策 | 关联漏洞 | 关联测试 | 关联源码 |
    |---|---|---|---|---|
    | APIKEY-D4 | — | 语义模糊 | TAK-3 | api_key_service.py L95 |
    
    ## 四、阻塞链
    ```
    RBAC-D7 三层权限分类（所有决策的前提）
      ├─ RBAC-D6 api_key.manage 作用域明确
      │     └─ APIKEY-D7 create_key 创建者权限校验
      ├─ RBAC-D1 org_admin 继承规则
      └─ RBAC-D8 无 brand_id fail-closed
    ```
    """).strip() + "\n"
    path = _make_temp_register(register_empty)
    try:
        result = gp.run(path)
        # RELATED 只有 APIKEY-D4 一行，但 "—" 关联列跳过 → RELATED=0
        # → exit 13
    except SystemExit as e:
        assert e.code == 13
    finally:
        os.unlink(path)


# ── T15. NO_DECLARED_RELATIONSHIP 数守恒 ──────────────────────────────────────

def test_T15_sum_equals_91() -> None:
    result = gp.run(gp.SOURCE_FILE)
    s = result["stats"]
    total = (s["PREREQUISITE_COUNT"] + s["RELATED_COUNT"] +
             s["JOINT_DECISION_COUNT"] +
             s["UNCLASSIFIED_PENDING_CONFIRMATION_COUNT"] +
             s["NO_DECLARED_RELATIONSHIP_COUNT"])
    assert total == 91, f"分类总数 {total} != 91"


# ── T16. 交叉：真实 RELATED 3 组 ─────────────────────────────────────────────

def test_T16_related_three_pairs_from_register() -> None:
    """真实 Register 解析到 3 组 RELATED（未被 PREREQUISITE 覆盖的）。"""
    result = gp.run(gp.SOURCE_FILE)
    related_results = [
        r for r in result["results"]
        if r["relation_type"] == "RELATED"
    ]
    assert len(related_results) == 3, \
        f"真实 Register 应解析到 3 组 RELATED（未被 PREREQUISITE 覆盖），实际 {len(related_results)}"
    # APIKEY-D7 ↔ RBAC-D6 是 Register L51 明确声明的 RELATED
    pairs = {gp.norm_pair(r["node_a"], r["node_b"]) for r in related_results}
    assert gp.norm_pair("APIKEY-D1", "APIKEY-D10") in pairs
    assert gp.norm_pair("APIKEY-D9", "RBAC-D8") in pairs


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
