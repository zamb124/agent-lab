"""Неизменяемые публикации Sandbox в platform_shared."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, ClassVar, Literal

from oxyde import Field as DbField
from pydantic import Field

from core.models.platform_model import CompanyScopedModel, instant_field
from core.utils.time import utcnow

type Architecture = Literal["amd64", "arm64"]
type Digest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]


class SandboxProgram(CompanyScopedModel):
    """Одна подтверждённая публикация на компанию и полный ключ сборки."""

    __database_alias__: ClassVar[str | None] = "shared"

    program_id: str = DbField(db_pk=True, min_length=64, max_length=64)
    is_function: bool = DbField(default=False)
    build_key: Digest = DbField(db_type="TEXT")
    source_digest: Digest = DbField(db_type="TEXT")
    manifest_digest: Digest = DbField(db_type="TEXT")
    runtime_digest: Digest = DbField(db_type="TEXT")
    builder_digest: Digest | None = DbField(db_type="TEXT")
    shim_digest: Digest = DbField(db_type="TEXT")
    architecture: Architecture = DbField(db_type="TEXT")
    image_bytes: int = DbField(gt=0, db_type="BIGINT")
    created_at: datetime = instant_field(default_factory=utcnow)

    class Meta:
        is_table: bool = True
        table_name: str = "sandbox_programs"
        unique_together: list[tuple[str, str]] = [("company_id", "build_key")]
