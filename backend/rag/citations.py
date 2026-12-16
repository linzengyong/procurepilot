from __future__ import annotations

import math
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Citation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str
    title: str
    version: str
    chunk_id: str
    chunk_index: int = Field(ge=0)
    score: float
    effective_date: str
    status: str = "active"
    effective_to: str | None = None

    @field_validator("score")
    @classmethod
    def _validate_score(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("score must be finite")
        return value

    @field_validator("source_id", "title", "version", "chunk_id", "effective_date")
    @classmethod
    def _validate_non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("citation fields must be non-empty")
        return value


class RetrievalHit(BaseModel):
    """Citation plus internal chunk text; text is excluded from serialization."""

    model_config = ConfigDict(extra="forbid")

    citation: Citation
    text: str = Field(exclude=True)

    @field_validator("text")
    @classmethod
    def _validate_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("retrieval hit text must be non-empty")
        return value

    def to_citation(self) -> Citation:
        return self.citation

    def to_safe_dict(self) -> dict[str, Any]:
        return {"citation": self.citation.model_dump()}
