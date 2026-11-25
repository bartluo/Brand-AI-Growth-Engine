"""评分引擎测试：扣分项必须带原因与建议。"""
from app.audits.scoring import build_scores


def test_issues_contain_reason_and_advice() -> None:
    pages = [
        {
            "url": "https://brand.example/",
            "status_code": 200,
            "title": None,
            "meta_description": None,
            "canonical": None,
            "headings": {},
            "json_ld_blocks": 0,
            "schema_types": [],
            "internal_links": 0,
            "images_total": 0,
            "images_missing_alt": 0,
            "indexable": True,
            "content_hash": "a",
        }
    ]
    robots = {"robots_exists": False, "bots": []}
    llms = {"exists": False}
    render = {"rendered": True, "rendered_word_count": 300}
    result = build_scores(pages, robots, False, llms, render)
    assert set(result["breakdown"]) == {
        "technical", "search_accessibility", "ai_bot_policy", "content_structure", "structured_data"
    }
    assert result["breakdown"]["structured_data"] < 75
    assert all(issue["reason"] and issue["advice"] for issue in result["issues"])
