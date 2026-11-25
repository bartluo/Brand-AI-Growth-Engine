"""问题模板库测试：200 条、8 类、双语、占位符全部替换。"""
from app.ai_visibility.categories import QUESTION_CATEGORIES
from app.ai_visibility.question_templates import TEMPLATES_EN, TEMPLATES_ZH, build_questions


def test_template_counts_and_languages() -> None:
    questions = build_questions("SoloAgent")
    assert len(questions) == 200
    zh = [q for q in questions if q["language"] == "zh-CN"]
    en = [q for q in questions if q["language"] == "en-US"]
    assert len(zh) == 104
    assert len(en) == 96


def test_eight_categories_covered() -> None:
    questions = build_questions("SoloAgent")
    assert set(q["category"] for q in questions) == set(QUESTION_CATEGORIES)


def test_placeholder_replaced() -> None:
    questions = build_questions("SoloAgent")
    assert all("{brand}" not in q["question_text"] for q in questions)
    assert any("SoloAgent" in q["question_text"] for q in questions)
