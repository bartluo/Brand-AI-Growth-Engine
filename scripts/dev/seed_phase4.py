"""阶段 4 种子数据：AI 平台字典 + 200 条问题模板。

用法：python scripts/dev/seed_phase4.py <brand_id>
幂等：平台按 code upsert；问题按 (brand_id, question_text) 去重。
"""
from __future__ import annotations

import sys
import uuid

sys.path.insert(0, "backend")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from sqlalchemy import select  # noqa: E402

from app.ai_visibility.question_templates import build_questions  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models import AIPlatform, Brand, QueryQuestion  # noqa: E402

PLATFORMS = [
    {
        "code": "ark-doubao",
        "name": "火山方舟豆包（OpenAI 兼容 API）",
        "vendor": "Volcano Engine",
        "adapter_key": "openai-compatible",
        "capabilities": {"mode": "official_api", "web_search": False, "raw_storage": True},
    },
    {
        "code": "openrouter",
        "name": "OpenRouter 聚合平台",
        "vendor": "OpenRouter",
        "adapter_key": "openai-compatible",
        "capabilities": {"mode": "official_api", "web_search": False, "raw_storage": True},
    },
    {
        "code": "manual-chatgpt",
        "name": "ChatGPT 网页版（人工录入）",
        "vendor": "OpenAI",
        "adapter_key": "manual-input",
        "capabilities": {"mode": "manual", "web_search": True, "raw_storage": True},
    },
    {
        "code": "manual-perplexity",
        "name": "Perplexity 网页版（人工录入）",
        "vendor": "Perplexity",
        "adapter_key": "manual-input",
        "capabilities": {"mode": "manual", "web_search": True, "raw_storage": True},
    },
]


def seed_platforms(db) -> None:
    for item in PLATFORMS:
        existing = db.execute(
            select(AIPlatform).where(AIPlatform.code == item["code"])
        ).scalar_one_or_none()
        if existing:
            existing.name = item["name"]
            existing.adapter_key = item["adapter_key"]
            existing.capabilities = item["capabilities"]
        else:
            db.add(AIPlatform(**item, status="active"))
    db.commit()
    print(f"平台字典已同步：{len(PLATFORMS)} 个")


def seed_questions(db, brand_id: uuid.UUID) -> None:
    brand = db.get(Brand, brand_id)
    if not brand:
        raise SystemExit(f"品牌不存在: {brand_id}")
    templates = build_questions(brand.name)
    existing_texts = set(db.execute(
        select(QueryQuestion.question_text).where(QueryQuestion.brand_id == brand_id)
    ).scalars().all())
    added = 0
    for item in templates:
        if item["question_text"] in existing_texts:
            continue
        db.add(QueryQuestion(
            brand_id=brand_id,
            is_template=True,
            frequency="weekly",
            priority=3,
            status="active",
            **item,
        ))
        added += 1
    db.commit()
    total = db.execute(
        select(QueryQuestion).where(QueryQuestion.brand_id == brand_id)
    ).scalars().all()
    print(f"问题模板新增 {added} 条，品牌问题库当前共 {len(total)} 条")


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("用法: python scripts/dev/seed_phase4.py <brand_id>")
    brand_id = uuid.UUID(sys.argv[1])
    with SessionLocal() as db:
        seed_platforms(db)
        seed_questions(db, brand_id)


if __name__ == "__main__":
    main()
