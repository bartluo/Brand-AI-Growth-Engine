"""M05 内容状态机测试。"""
import pytest

from app.content_factory.pipeline import ALLOWED_TRANSITIONS


@pytest.mark.parametrize(
    ("action", "status", "expected"),
    [
        ("submit", "draft", "reviewing"),
        ("approve", "reviewing", "approved"),
        ("reject", "reviewing", "rejected"),
        ("publish", "approved", "published"),
    ],
)
def test_allowed_transitions(action, status, expected) -> None:
    assert ALLOWED_TRANSITIONS[action][status] == expected


def test_publish_requires_approval() -> None:
    assert "draft" not in ALLOWED_TRANSITIONS["publish"]
    assert "reviewing" not in ALLOWED_TRANSITIONS["publish"]


def test_rejected_can_resubmit() -> None:
    assert ALLOWED_TRANSITIONS["submit"]["rejected"] == "reviewing"
