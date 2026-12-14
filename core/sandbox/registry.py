"""Неизменяемые публикации Sandbox в platform_shared."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import ClassVar, Self, override

from oxyde import Field as DbField
from oxyde import atomic
from oxyde.exceptions import UniqueViolationError

from core.context.scope import require_active_company_id
from core.errors.boundary import PlatformConflictError, PlatformNotFoundError
from core.models.platform_model import CompanyScopedModel
from core.sandbox.program import Architecture, Digest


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
    created_at: datetime = DbField(default_factory=lambda: datetime.now(UTC))

    class Meta:
        is_table: bool = True
        table_name: str = "sandbox_programs"
        unique_together: list[tuple[str, str]] = [("company_id", "build_key")]

    @classmethod
    def identity(cls, build_key: Digest) -> str:
        owner = require_active_company_id()
        return hashlib.sha256(f"{owner}:{build_key}".encode()).hexdigest()

    @override
    async def pre_save(self, *, is_create: bool, update_fields: set[str] | None = None) -> None:
        if not is_create or update_fields is not None:
            raise ValueError("programs are immutable")
        if (
            self.company_id != require_active_company_id()
            or self.program_id != self.identity(self.build_key)
        ):
            raise ValueError("invalid program identity")

    @classmethod
    async def ensure_publication(cls, candidate: Self) -> Self:
        """Конкурирующие сборки одинакового снимка обязаны совпасть побайтно."""
        try:
            async with atomic(using="shared"):
                return await cls.objects.create(instance=candidate)
        except UniqueViolationError:
            current = await cls.get(candidate.program_id)
            if current is None:
                raise
            if current.model_dump(exclude={"created_at"}) != candidate.model_dump(exclude={"created_at"}):
                raise PlatformConflictError("program build produced inconsistent artifacts")
            return current

    @classmethod
    async def require_published(cls, program_id: str) -> Self:
        program = await cls.get(program_id)
        if program is None:
            raise PlatformNotFoundError("sandbox program not found")
        return program
