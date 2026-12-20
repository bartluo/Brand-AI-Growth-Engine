"""P4-M28-R3：未验证转化数据不得形成实验胜出结论。

全部基于真实 PostgreSQL 与真实 FastAPI 应用，仅通过 dependency_overrides 注入认证上下文。
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.db.session import SessionLocal
from app.models import GrowthExperiment
from test_p4_m28_r2_assignment_independence import (  # noqa: F401
    _analytics,
    admin,
    api_build_experiment,
    api_start,
    assert_status,
    client,
    create_brand,
    db_assign,
    db_event,
    db_variants,
    env,
)


def _started_at(experiment_id: uuid.UUID) -> datetime:
    with SessionLocal() as db:
        return db.scalar(
            select(GrowthExperiment.started_at).where(GrowthExperiment.id == experiment_id)
        )


def _seed(
    experiment_id: uuid.UUID,
    brand_id: uuid.UUID,
    plan: dict[str, tuple[int, int]],
) -> dict[str, uuid.UUID]:
    """按 {变体名: (曝光人数, 转化人数)} 造数，返回变体名到 ID 的映射。"""
    variants = db_variants(experiment_id)
    started_at = _started_at(experiment_id)
    with SessionLocal() as db:
        for name, (exposed, converted) in plan.items():
            variant = variants[name]
            for i in range(exposed):
                visitor = f"v-{experiment_id.hex[:6]}-{name}-{i}"
                db_assign(db, experiment_id, variant.id, brand_id, visitor, started_at)
                db_event(
                    db, experiment_id, variant.id, brand_id, visitor,
                    "experiment_exposure", f"expo-{experiment_id.hex[:6]}-{name}-{i}", started_at,
                )
                if i < converted:
                    db_event(
                        db, experiment_id, variant.id, brand_id, visitor,
                        "experiment_conversion",
                        f"conv-{experiment_id.hex[:6]}-{name}-{i}",
                        started_at + timedelta(minutes=5),
                    )
        db.commit()
    return {name: variant.id for name, variant in variants.items()}


def _setup(client, auth, label: str, plan: dict[str, tuple[int, int]], **overrides):
    brand_id = create_brand(auth, label)
    experiment = api_build_experiment(client, auth, brand_id, **overrides)
    api_start(client, auth, experiment["id"])
    eid = uuid.UUID(experiment["id"])
    ids = _seed(eid, brand_id, plan)
    return experiment, brand_id, ids


def _assert_no_winner(evidence: dict) -> None:
    assert evidence["sufficient"] is False
    assert evidence["winner"] is None
    assert evidence["winner_name"] is None
    assert "证据不足" in evidence["conclusion"]


def test_unverified_treatment_conversion_blocks_winner(client, admin):
    """场景 1：两组均有曝光，对照组有转化、实验组零转化 → unverified，不得宣布胜出。"""
    auth, _ = admin
    experiment, _, ids = _setup(
        client, auth, "R3 单侧零转化", {"对照组": (60, 30), "实验组": (60, 0)}, target_sample_size=100
    )
    body = _analytics(client, auth, experiment["id"])

    assert body["conversion_health"]["state"] == "unverified"
    _assert_no_winner(body["evidence"])
    assert any("未验证" in reason for reason in body["evidence"]["reasons"])

    # 原始统计数据未被伪造
    metrics = {item["variant_id"]: item for item in body["variants"]}
    assert metrics[str(ids["对照组"])]["exposed_visitors"] == 60
    assert metrics[str(ids["对照组"])]["converted_visitors"] == 30
    assert metrics[str(ids["对照组"])]["conversion_rate"] == 0.5
    assert metrics[str(ids["实验组"])]["exposed_visitors"] == 60
    assert metrics[str(ids["实验组"])]["converted_visitors"] == 0
    assert metrics[str(ids["实验组"])]["conversion_rate"] == 0.0
    # 统计检验结果保留，只是不可采纳
    assert metrics[str(ids["实验组"])]["p_value"] is not None
    assert metrics[str(ids["实验组"])]["p_value"] < 0.05


def test_unverified_control_zero_treatment_converts_no_treatment_win(client, admin):
    """场景 2：对照组零转化、实验组有转化 → unverified，不得宣布实验组胜出。"""
    auth, _ = admin
    experiment, _, ids = _setup(
        client, auth, "R3 对照组零转化", {"对照组": (60, 0), "实验组": (60, 30)}, target_sample_size=100
    )
    body = _analytics(client, auth, experiment["id"])

    assert body["conversion_health"]["state"] == "unverified"
    _assert_no_winner(body["evidence"])
    assert body["evidence"]["winner"] != str(ids["实验组"])

    metrics = {item["variant_id"]: item for item in body["variants"]}
    assert metrics[str(ids["对照组"])]["conversion_rate"] == 0.0
    assert metrics[str(ids["实验组"])]["conversion_rate"] == 0.5


def test_unverified_both_zero_no_winner(client, admin):
    """场景 3：两组均零转化 → unverified，不得宣布胜出。"""
    auth, _ = admin
    experiment, _, ids = _setup(
        client, auth, "R3 双零转化", {"对照组": (30, 0), "实验组": (30, 0)}, target_sample_size=60
    )
    body = _analytics(client, auth, experiment["id"])

    assert body["conversion_health"]["state"] == "unverified"
    _assert_no_winner(body["evidence"])
    metrics = {item["variant_id"]: item for item in body["variants"]}
    assert metrics[str(ids["对照组"])]["conversion_rate"] == 0.0
    assert metrics[str(ids["实验组"])]["conversion_rate"] == 0.0


def test_unverified_with_p_value_below_threshold_still_blocked(client, admin):
    """场景 4：样本量达标且 p<0.05，但 unverified 仍不得宣布胜出（不得被统计显著性绕过）。"""
    auth, _ = admin
    experiment, _, ids = _setup(
        client, auth, "R3 达标样本", {"对照组": (200, 160), "实验组": (200, 0)}, target_sample_size=300
    )
    body = _analytics(client, auth, experiment["id"])

    assert body["overall"]["exposed_visitors"] == 400
    assert body["conversion_health"]["state"] == "unverified"
    metrics = {item["variant_id"]: item for item in body["variants"]}
    assert metrics[str(ids["实验组"])]["p_value"] is not None
    assert metrics[str(ids["实验组"])]["p_value"] < 0.05
    assert metrics[str(ids["实验组"])]["confidence_interval_95"] is not None
    # 统计条件满足也不能绕过转化状态门禁
    _assert_no_winner(body["evidence"])
    assert body["conversion_health"]["eligible_for_winner"] is False


def test_observed_keeps_normal_statistical_conclusion(client, admin):
    """场景 5：observed 且其他条件满足时，原有统计结论逻辑保持正常。"""
    auth, _ = admin
    experiment, _, ids = _setup(
        client, auth, "R3 observed 胜出", {"对照组": (200, 40), "实验组": (200, 120)}, target_sample_size=300
    )
    body = _analytics(client, auth, experiment["id"])

    assert body["conversion_health"]["state"] == "observed"
    assert body["conversion_health"]["eligible_for_winner"] is True
    assert body["evidence"]["sufficient"] is True
    assert body["evidence"]["winner"] == str(ids["实验组"])
    assert body["evidence"]["winner_name"] == "实验组"
    assert "显著" in body["evidence"]["conclusion"]
    assert "不构成因果证明" in body["evidence"]["conclusion"]


def test_observed_without_significance_reports_no_difference(client, admin):
    """observed 且样本达标但无显著差异：结论为未发现差异，且不宣布胜出。"""
    auth, _ = admin
    experiment, _, _ = _setup(
        client, auth, "R3 observed 无差异", {"对照组": (200, 50), "实验组": (200, 52)}, target_sample_size=300
    )
    body = _analytics(client, auth, experiment["id"])

    assert body["conversion_health"]["state"] == "observed"
    assert body["evidence"]["sufficient"] is True
    assert body["evidence"]["winner"] is None
    assert body["evidence"]["winner_name"] is None
    assert "未发现" in body["evidence"]["conclusion"]


def test_no_exposure_cannot_declare_winner(client, admin):
    """场景 6：no_exposure 仍不能宣布胜出。"""
    auth, _ = admin
    brand_id = create_brand(auth, "R3 无曝光")
    experiment = api_build_experiment(client, auth, brand_id, target_sample_size=10)
    api_start(client, auth, experiment["id"])
    body = _analytics(client, auth, experiment["id"])

    assert body["conversion_health"]["state"] == "no_exposure"
    assert body["conversion_health"]["eligible_for_winner"] is False
    _assert_no_winner(body["evidence"])
    assert body["overall"]["conversion_rate"] is None
    assert any("没有任何有效曝光" in reason for reason in body["evidence"]["reasons"])


def test_snapshot_keeps_unverified_and_insufficient_evidence(client, admin):
    """场景 7：结果快照完整保留 unverified 与 evidence 不充分，不得出现快照仍保存胜出。"""
    auth, _ = admin
    experiment, _, _ = _setup(
        client, auth, "R3 快照", {"对照组": (200, 160), "实验组": (200, 0)}, target_sample_size=300
    )
    analysis = _analytics(client, auth, experiment["id"])

    resp = client.post(f"/api/v1/experiments/{experiment['id']}/complete", headers=auth)
    assert_status(resp, 200)
    resp = client.get(f"/api/v1/experiments/{experiment['id']}/results", headers=auth)
    assert_status(resp, 200)
    snapshot = resp.json()["items"][0]

    assert snapshot["analytics"]["conversion_health"]["state"] == "unverified"
    assert snapshot["analytics"]["evidence"]["sufficient"] is False
    assert snapshot["analytics"]["evidence"]["winner"] is None
    assert snapshot["analytics"]["evidence"]["winner_name"] is None
    assert "证据不足" in snapshot["analytics"]["evidence"]["conclusion"]
    # 快照与分析接口完全一致
    assert snapshot["analytics"]["evidence"] == analysis["evidence"]
    assert snapshot["analytics"]["conversion_health"] == analysis["conversion_health"]
    assert snapshot["data_quality"]["conversion_state"] == "unverified"
    assert snapshot["data_quality"]["evidence_sufficient"] is False
    assert snapshot["data_quality"]["winner"] is None
    assert snapshot["conclusion"] == analysis["evidence"]["conclusion"]
    assert any("无法把'有效转化为 0'" in item or "unverified" in item or "转化" in item for item in snapshot["limitations"])


def test_snapshot_observed_keeps_winner_consistent(client, admin):
    """observed 胜出时快照与分析接口一致保留胜出结论。"""
    auth, _ = admin
    experiment, _, ids = _setup(
        client, auth, "R3 快照 observed", {"对照组": (200, 40), "实验组": (200, 120)}, target_sample_size=300
    )
    analysis = _analytics(client, auth, experiment["id"])

    resp = client.post(f"/api/v1/experiments/{experiment['id']}/complete", headers=auth)
    assert_status(resp, 200)
    resp = client.get(f"/api/v1/experiments/{experiment['id']}/results", headers=auth)
    assert_status(resp, 200)
    snapshot = resp.json()["items"][0]

    assert snapshot["analytics"]["conversion_health"]["state"] == "observed"
    assert snapshot["analytics"]["evidence"]["winner"] == str(ids["实验组"])
    assert snapshot["data_quality"]["evidence_sufficient"] is True
    assert snapshot["data_quality"]["winner"] == str(ids["实验组"])
    assert snapshot["analytics"]["evidence"] == analysis["evidence"]
