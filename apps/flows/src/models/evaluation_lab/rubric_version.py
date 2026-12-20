"""Таблица evaluation lab: rubric_version.py."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index

from core.models.platform_model import CompanyScopedModel, instant_field


class EvaluationRubricVersion(CompanyScopedModel):
    """Неизменяемый промпт рубрики. Таблица ``evaluation_rubric_versions``."""

    __database_alias__: ClassVar[str | None] = "flows"

    class Meta:
        is_table: bool = True
        table_name: str = "evaluation_rubric_versions"
        unique_together: list[tuple[str, str, str]] = [("company_id", "rubric_id", "version")]
        indexes: list[Index] = [
            Index(["company_id", "rubric_id"]),
        ]

    rubric_version_id: str = DbField(db_pk=True)
    rubric_id: str = DbField()
    flow_id: str = DbField()
    version: int = DbField()
    prompt: str = DbField(min_length=1, db_type="TEXT")
    pass_threshold: float = DbField(ge=0.0, le=10.0)
    created_at: datetime = instant_field()
    company_id: str = DbField(default="", db_index=True)

    @classmethod
    async def create(cls, version: Self) -> Self:
        if version.rubric_version_id == "" or version.rubric_id == "":
            raise ValueError("rubric_version_id and rubric_id are required")
        return await cls.objects.create(instance=version)

    @classmethod
    async def list_for_rubric_by_version_desc(cls, rubric_id: str) -> list[Self]:
        """Версии рубрики, ORDER BY version DESC. Предела нет. Пустой rubric_id — ValueError rubric_id is required."""
        if rubric_id == "":
            raise ValueError("rubric_id is required")
        return await cls.objects.filter(rubric_id=rubric_id).order_by("-version").all()

    @classmethod
    async def next_after_latest_version_desc(cls, rubric_id: str) -> int:
        """Следующий version: последняя строка ORDER BY version DESC, плюс 1. Нет строк — 1. Пустой rubric_id — ValueError."""
        if rubric_id == "":
            raise ValueError("rubric_id is required")
        latest = await cls.objects.filter(rubric_id=rubric_id).order_by("-version").first()
        if latest is None:
            return 1
        return latest.version + 1
