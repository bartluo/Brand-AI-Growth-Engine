"""阶段 5 种子：为 SoloAgent 创建首批 40 篇 GEO 内容规划（幂等）。"""
from __future__ import annotations

import sys
import uuid
from datetime import date, timedelta

sys.path.insert(0, "backend")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from sqlalchemy import select  # noqa: E402

from app.content_factory.planning import score_priority  # noqa: E402
from app.content_factory.topic_templates import build_40_topics  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models import Brand, ContentTopic  # noqa: E402


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("用法: python scripts/dev/seed_phase5.py <brand_id>")
    brand_id = uuid.UUID(sys.argv[1])
    topics = build_40_topics()
    assert len(topics) == 40

    with SessionLocal() as db:
        brand = db.get(Brand, brand_id)
        if not brand:
            raise SystemExit(f"品牌不存在: {brand_id}")
        existing_titles = set(db.execute(
            select(ContentTopic.title).where(ContentTopic.brand_id == brand_id)
        ).scalars().all())
        added = 0
        start = date.today()
        for index, item in enumerate(topics):
            if item["title"] in existing_titles:
                continue
            funnel = item.pop("funnel_stage")
            score, reasons = score_priority(
                intent=item["search_intent"],
                content_type=item["content_type"],
                priority=3,
                keyword_count=len(item["keywords"]),
                has_outline=bool(item["outline"]),
                funnel_stage=funnel,
            )
            db.add(ContentTopic(
                brand_id=brand_id,
                planned_date=start + timedelta(days=index * 2),
                priority_score=score,
                priority_reasons=reasons,
                status="planned",
                **item,
            ))
            added += 1
        db.commit()
        total = db.execute(
            select(ContentTopic).where(ContentTopic.brand_id == brand_id)
        ).scalars().all()
        print(f"首批内容规划新增 {added} 篇，当前共 {len(total)} 篇")


if __name__ == "__main__":
    main()
