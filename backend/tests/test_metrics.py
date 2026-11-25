"""指标聚合测试：样本量强制返回、小样本警示。"""
from types import SimpleNamespace

from app.ai_visibility.metrics import _aggregate


def _row(**kwargs) -> SimpleNamespace:
    defaults = dict(
        mentioned=False, recommends_brand=False, has_brand_link=False,
        cites_official_site=False, has_error_info=False, competitor_recommended=False,
        recommendation_level=0, reviewed_level=None, review_status="auto",
        analysis={},
    )
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def test_empty_sample_returns_none_metrics() -> None:
    metrics = _aggregate([])
    assert metrics["sample_size"] == 0
    assert metrics["mention_rate"] is None


def test_rates_and_small_sample_note() -> None:
    rows = [
        _row(mentioned=True, recommends_brand=True, has_brand_link=True,
             cites_official_site=True, recommendation_level=5),
        _row(mentioned=True, recommendation_level=2),
        _row(mentioned=False),
    ]
    metrics = _aggregate(rows)
    assert metrics["sample_size"] == 3
    assert metrics["mention_rate"] == round(2 / 3, 4)
    assert metrics["recommend_rate"] == round(1 / 3, 4)
    assert metrics["citation_rate"] == round(1 / 3, 4)
    assert "样本量较小" in metrics["note"]
    assert metrics["avg_recommendation_level"] == round(7 / 3, 2)


def test_reviewed_level_overrides_auto() -> None:
    rows = [_row(recommendation_level=1, review_status="reviewed", reviewed_level=4)]
    metrics = _aggregate(rows)
    assert metrics["avg_recommendation_level"] == 4
