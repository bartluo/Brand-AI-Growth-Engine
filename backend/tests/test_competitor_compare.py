"""竞品对比矩阵逻辑测试。"""
from app.competitor.compare import feature_diff


def test_feature_diff_matrix() -> None:
    diff = feature_diff({"A", "B", "C"}, {"B", "C", "D"})
    assert diff["shared"] == ["B", "C"]
    assert diff["brand_only"] == ["A"]
    assert diff["competitor_only"] == ["D"]
    assert diff["coverage"] == round(2 / 3, 3)


def test_feature_diff_empty_brand() -> None:
    assert feature_diff(set(), {"A"})["coverage"] is None
