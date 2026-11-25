"""问题库 8 大分类与语言常量。"""
from __future__ import annotations

QUESTION_CATEGORIES = (
    "brand",        # 品牌词问题
    "product",      # 产品词问题
    "industry",     # 行业词问题
    "scenario",     # 场景词问题
    "user_need",    # 用户需求问题
    "comparison",   # 对比问题
    "recommendation",  # 推荐问题
    "long_tail",    # 长尾问题
)

CATEGORY_LABELS = {
    "brand": "品牌词问题",
    "product": "产品词问题",
    "industry": "行业词问题",
    "scenario": "场景词问题",
    "user_need": "用户需求问题",
    "comparison": "对比问题",
    "recommendation": "推荐问题",
    "long_tail": "长尾问题",
}

SUPPORTED_LANGUAGES = ("zh-CN", "en-US")
