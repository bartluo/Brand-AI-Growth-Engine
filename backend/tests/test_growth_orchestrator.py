"""主控 Agent 模式与状态机测试（不触发外部网络）。"""


def test_four_modes_documented() -> None:
    # 编排器分支覆盖四种模式
    from app.growth import orchestrator

    src = open(orchestrator.__file__, encoding="utf-8").read()
    for mode in ("INIT", "AUDIT", "GROWTH", "MONITOR"):
        assert f'"{mode}"' in src


def test_approval_gated_actions() -> None:
    from app.growth.executor import EXTERNAL_ACTIONS

    assert "external_publish" in EXTERNAL_ACTIONS
    assert "manual_website_fix" in EXTERNAL_ACTIONS
