from itertools import combinations
from collections import Counter

# 节点列表
nodes = [
    "RBAC-D1", "RBAC-D2", "RBAC-D3", "RBAC-D4", "RBAC-D5", "RBAC-D6", "RBAC-D7", "RBAC-D8",
    "APIKEY-D1", "APIKEY-D2", "APIKEY-D4", "APIKEY-D7", "APIKEY-D9", "APIKEY-D10"
]

# 生成所有无序对，并确保每个对内部按字典序排列
pairs = [tuple(sorted(p)) for p in combinations(nodes, 2)]
# 再确保整个列表也按字典序排列
pairs.sort()
assert len(pairs) == 91, f"Expected 91 pairs, got {len(pairs)}"

# 验证：所有 pair 内部都按字典序
for a, b in pairs:
    assert a < b, f"Pair not sorted: {a}|{b}"

# Register 关联矩阵 RELATED 声明
related_raw = {
    "RBAC-D1": ["RBAC-D7"],
    "RBAC-D2": ["RBAC-D1", "RBAC-D3"],
    "RBAC-D3": ["RBAC-D1", "RBAC-D2"],
    "RBAC-D4": ["RBAC-D2"],
    "RBAC-D5": ["RBAC-D7"],
    "RBAC-D6": ["RBAC-D7", "APIKEY-D7"],
    "RBAC-D7": ["RBAC-D1", "RBAC-D6", "RBAC-D8"],
    "RBAC-D8": ["APIKEY-D9"],
    "APIKEY-D1": ["APIKEY-D10"],
    "APIKEY-D7": ["RBAC-D6"],
    "APIKEY-D9": ["RBAC-D8"],
    "APIKEY-D10": ["APIKEY-D1"],
}

# 构建规范化的 RELATED 集合
related_pairs = set()
for a, friends in related_raw.items():
    for b in friends:
        pair = tuple(sorted([a, b]))
        related_pairs.add(pair)

# 阻塞链 PREREQUISITE 声明（有方向）
prerequisite_raw = [
    ("RBAC-D7", "RBAC-D1"),    # RBAC-D7 → RBAC-D1
    ("RBAC-D7", "RBAC-D6"),    # RBAC-D7 → RBAC-D6
    ("RBAC-D7", "RBAC-D8"),    # RBAC-D7 → RBAC-D8
    ("RBAC-D6", "APIKEY-D7"),  # RBAC-D6 → APIKEY-D7
]

# 构建带方向的 prerequisite 映射
prerequisite_from = {}  # 前置 → 依赖者集合
prerequisite_to = {}    # 依赖者 → 前置集合
for prereq, dependent in prerequisite_raw:
    prerequisite_from.setdefault(prereq, set()).add(dependent)
    prerequisite_to.setdefault(dependent, set()).add(prereq)

# D7 歧义：Register 关联矩阵未声明 RELATED 但 L63 文字暗示
d7_ambiguous_nodes = [
    "RBAC-D2", "RBAC-D3", "RBAC-D4", "RBAC-D5",
    "APIKEY-D1", "APIKEY-D2", "APIKEY-D4", "APIKEY-D9", "APIKEY-D10"
]
d7_ambiguous_pairs = set()
for n in d7_ambiguous_nodes:
    pair = tuple(sorted(["RBAC-D7", n]))
    d7_ambiguous_pairs.add(pair)

# 分类逻辑（优先级：PREREQUISITE > RELATED > UNCLASSIFIED_PENDING_CONFIRMATION > NO_DECLARED_RELATIONSHIP）
def classify_pair(pair):
    a, b = pair
    
    # PREREQUISITE：有明确 → 方向证据
    has_prereq = (b in prerequisite_from.get(a, set())) or (a in prerequisite_from.get(b, set()))
    if has_prereq:
        if b in prerequisite_from.get(a, set()):
            direction = f"{a} → {b}"
        else:
            direction = f"{b} → {a}"
        return ("PREREQUISITE", direction)
    
    # RELATED：关联矩阵明确声明
    if pair in related_pairs:
        return ("RELATED", "无方向（关联矩阵声明）")
    
    # UNCLASSIFIED_PENDING_CONFIRMATION：D7 歧义
    if pair in d7_ambiguous_pairs:
        return ("UNCLASSIFIED_PENDING_CONFIRMATION", "D7 歧义：Register 关联矩阵未声明但 L63 文字暗示")
    
    # NO_DECLARED_RELATIONSHIP
    return ("NO_DECLARED_RELATIONSHIP", "Register 未提及")

# 输出所有 91 对
results = []
for pair in pairs:
    cat, note = classify_pair(pair)
    results.append((pair[0], pair[1], cat, note))

# 打印结果
print("=" * 100)
print("91 组规范化无向节点对及关系分类")
print("=" * 100)

for i, (a, b, cat, note) in enumerate(results, 1):
    print(f"{i:3d}. {a}|{b:22s}  →  {cat:42s}  [{note}]")

# 统计
cat_counts = Counter(r[2] for r in results)

print()
print("=" * 100)
print("分类统计")
print("=" * 100)
for cat in ["PREREQUISITE", "RELATED", "UNCLASSIFIED_PENDING_CONFIRMATION", "NO_DECLARED_RELATIONSHIP"]:
    cnt = cat_counts.get(cat, 0)
    print(f"  {cat:42s}: {cnt:3d} 组")
print(f"  {'TOTAL':42s}: {sum(cat_counts.values()):3d} 组")

# 验证：列出各类别的具体成员
print()
print("=" * 100)
print("各分类具体成员")
print("=" * 100)
for cat in ["PREREQUISITE", "RELATED", "UNCLASSIFIED_PENDING_CONFIRMATION", "NO_DECLARED_RELATIONSHIP"]:
    members = [(a, b, n) for a, b, c, n in results if c == cat]
    print(f"\n【{cat}】({len(members)} 组):")
    for a, b, n in members:
        print(f"  {a}|{b}  [{n}]")

# 关键对验证
print()
print("=" * 100)
print("关键对验证（优先级覆盖检查）")
print("=" * 100)
key_pairs = [
    ("RBAC-D1", "RBAC-D7"),     # 既是 RELATED 又是 PREREQUISITE → 应为 PREREQUISITE
    ("RBAC-D6", "APIKEY-D7"),   # 既是 RELATED 又是 PREREQUISITE → 应为 PREREQUISITE
    ("RBAC-D1", "RBAC-D2"),     # RELATED only
    ("RBAC-D2", "RBAC-D7"),     # D7 歧义
    ("APIKEY-D1", "APIKEY-D7"), # 无关系
    ("RBAC-D7", "APIKEY-D4"),   # D7 歧义
    ("RBAC-D5", "APIKEY-D9"),   # 无关系
]
for a, b in key_pairs:
    pair = tuple(sorted([a, b]))
    cat, note = classify_pair(pair)
    print(f"  {a}|{b:25s}  →  {cat:42s}  [{note}]")
