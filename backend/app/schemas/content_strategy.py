"""M12 内容策略引擎 Pydantic schemas。"""
from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


# —— 内容策略 ——
class StrategyDraftOut(BaseModel):
    direction: str
    title: str
    description: str
    score: float
    priority: int
    evidence: list[str]
    existing_topic_count: int


class StrategyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    brand_id: uuid.UUID
    direction: str
    title: str
    description: str
    source: str
    target_audiences: list[str]
    keywords: list[str]
    priority: int
    status: str
    coverage: float
    related_topic_ids: list[uuid.UUID]
    evidence: dict
    created_at: datetime
    updated_at: datetime


# —— 主题集群 ——
class ClusterAnalysisOut(BaseModel):
    cluster_type: str
    name: str
    description: str
    topics: list[dict]
    topic_count: int
    covered_count: int
    coverage_score: float
    core_keywords: list[str]
    gaps: list[dict]


class ClusterOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    brand_id: uuid.UUID
    product_id: uuid.UUID | None
    cluster_type: str
    name: str
    description: str
    core_keywords: list[str]
    topic_count: int
    covered_count: int
    coverage_score: float
    covered_refs: list[uuid.UUID]
    gaps: list[dict]
    created_at: datetime
    updated_at: datetime


# —— 内容缺口 ——
class GapOut(BaseModel):
    source_cluster: str
    gap_type: str
    problem: str
    evidence: dict
    priority: str
    fix_direction: str
    expected_outcome: str
    validation: str
    source_modules: list[str]


# —— 多平台适配 ——
class PlatformOut(BaseModel):
    platform: str
    target_length: tuple[int, int]
    format: str
    call_to_action: bool
    notes: dict


class AdaptRequest(BaseModel):
    asset_id: uuid.UUID
    platform: str


class AdaptResultOut(BaseModel):
    platform: str
    adapted_title: str
    adapted_body: str
    adapted_summary: str
    platform_meta: dict
    rule_check: dict
    target_length: tuple[int, int]
    requires_manual_approval: bool


class PlatformVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    asset_id: uuid.UUID
    brand_id: uuid.UUID
    platform: str
    adapted_title: str
    adapted_body: str
    adapted_summary: str
    platform_meta: dict
    rule_check: dict
    status: str
    requires_manual_approval: bool
    published_url: str | None
    created_at: datetime


# —— 效果追踪 ——
class PerformanceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    asset_id: uuid.UUID
    platform_version_id: uuid.UUID | None
    brand_id: uuid.UUID
    platform: str
    url: str | None
    published_at: datetime | None
    access_data: dict
    access_data_status: str
    ai_test_summary: dict
    ai_test_status: str
    page_status: str
    update_records: list[dict]
    created_at: datetime


# —— 优化建议 ——
class OptimizationOut(BaseModel):
    generated_at: str
    total_suggestions: int
    by_module: dict
    suggestions: list[dict]


# —— 事实核验 ——
class FactStatementOut(BaseModel):
    sentence: str
    fact_type: str
    status: str
    citations_found: list[str]
    source_confidence: float
    reason: str
    evidence: dict


class FactGranularOut(BaseModel):
    total_statements: int
    statements: list[FactStatementOut]
    summary: dict[str, int]
    overall_passed: bool
    generated_at: str


# —— 意图识别 ——
class IntentRecognizeRequest(BaseModel):
    question: str
    brand_name: str | None = None
    brand_keywords: list[str] | None = None
    product_names: list[str] | None = None


class IntentOut(BaseModel):
    scores: dict
    final_intent: str
    confidence: float
    evidence: dict
    suggested_funnel_stage: str
