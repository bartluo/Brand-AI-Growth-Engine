"""信源检查文本判定逻辑测试（不依赖网络）。"""
from app.authority.checker import _contains_any


def test_contains_any_brand_names() -> None:
    text = "SoloAgent 近日发布了新的功能介绍页面。"
    assert _contains_any(text, ["SoloAgent", "不存在品牌"]) == ["SoloAgent"]


def test_contains_any_case_insensitive() -> None:
    assert _contains_any("soloagent works", ["SoloAgent"]) == ["SoloAgent"]


def test_contains_any_no_match() -> None:
    assert _contains_any("完全无关的内容", ["SoloAgent"]) == []
