from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.ai_visibility.categories import QUESTION_CATEGORIES, SUPPORTED_LANGUAGES


class QuestionCreate(BaseModel):
    brand_id: uuid.UUID
    question_text: str = Field(min_length=2, max_length=1000)
    language: str = "zh-CN"
    category: str = Field(pattern=f"^({'|'.join(QUESTION_CATEGORIES)})$")
    context: str | None = Field(default=None, max_length=120)
    frequency: str = Field(default="weekly", pattern="^(daily|weekly|monthly)$")
    priority: int = Field(default=3, ge=1, le=5)


class QuestionBulkCreate(BaseModel):
    brand_id: uuid.UUID
    questions: list[QuestionCreate] = Field(min_length=1, max_length=300)


class QuestionUpdate(BaseModel):
    question_text: str | None = Field(default=None, min_length=2, max_length=1000)
    category: str | None = Field(default=None, pattern=f"^({'|'.join(QUESTION_CATEGORIES)})$")
    language: str | None = Field(default=None, pattern=f"^({'|'.join(SUPPORTED_LANGUAGES)})$")
    frequency: str | None = Field(default=None, pattern="^(daily|weekly|monthly)$")
    priority: int | None = Field(default=None, ge=1, le=5)
    status: str | None = Field(default=None, pattern="^(active|archived)$")


class QuestionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    brand_id: uuid.UUID
    question_text: str
    language: str
    category: str
    context: str | None
    frequency: str
    priority: int
    is_template: bool
    status: str
    created_at: datetime
    updated_at: datetime
