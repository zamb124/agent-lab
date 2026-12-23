"""Контракты каталога моделей без таблиц."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

AIAvailabilityStatus = Literal[
    "unknown",
    "available",
    "unavailable",
    "disabled",
]
AIModelMetadataStatus = Literal["discovered", "verified"]
AICostOrigin = Literal["platform", "company"]


class ArtificialAnalysisIndices(BaseModel):
    intelligence_index: float
    coding_index: float | None = None
    agentic_index: float | None = None
    model_permaslug: str
