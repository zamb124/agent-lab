"""Опубликованные редакции. В каталоге нет ссылок на строки исходных пространств."""

import hashlib
import json
from datetime import date, datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index, atomic, execute_raw

from apps.networkle.models.memory_contracts import MemoryPublishRequest
from core.clients.networkle_memory import MemoryPublication
from core.errors.boundary import PlatformConflictError
from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject, require_json_object
from core.utils.time import utcnow


class MemoryRelease(PlatformModel):
    """Снимок явно отобранных материалов издателя. Меняется только отметка отзыва."""

    __database_alias__: ClassVar[str | None] = "networkle"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "memory_releases"
        unique_together: list[tuple[str, str]] = [("publication_id", "revision")]
        indexes: list[Index] = [Index(["publisher_id", "publication_id"])]

    release_id: str = DbField(db_pk=True, max_length=160)
    publication_id: str = DbField(max_length=100)
    publisher_id: str = DbField(max_length=100)
    revision: int
    title: str = DbField(max_length=160)
    description: str = DbField(db_type="TEXT")
    manifest: JsonObject = DbField(db_type="JSONB")
    created_at: datetime = instant_field(default_factory=utcnow)
    withdrawn: bool = DbField(default=False)

    def publication(self) -> MemoryPublication:
        return MemoryPublication(
            publication_id=self.publication_id,
            revision=self.revision,
            publisher_id=self.publisher_id,
            title=self.title,
            description=self.description,
        )

    def fingerprint(self) -> str:
        payload = self.publication().model_dump(exclude={"publisher_id"})
        payload["manifest"] = self.manifest
        canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()

    @classmethod
    def from_request(cls, publisher: str, request: MemoryPublishRequest) -> Self:
        return cls(
            release_id=f"{request.publication_id}/{request.revision}",
            publication_id=request.publication_id,
            publisher_id=publisher,
            revision=request.revision,
            title=request.title,
            description=request.description,
            manifest=require_json_object(
                request.manifest.model_dump(mode="json", exclude_none=True), "memory.manifest"
            ),
        )

    @classmethod
    async def first_by_revision_desc(cls, publication_id: str) -> Self | None:
        return await cls.objects.filter(publication_id=publication_id).order_by("-revision").first()

    async def edition_on_by_revision_desc(self, day: date) -> Self:
        """История только внутри той же цепочки источника, не новее закреплённого выпуска."""
        edition = self.manifest.get("edition")
        if not isinstance(edition, dict) or str(edition["as_of"]) <= day.isoformat():
            return self
        rows = await execute_raw(
            """
            SELECT release_id FROM memory_releases
            WHERE publication_id = $1 AND publisher_id = $2 AND revision < $3
              AND NOT withdrawn AND manifest->'edition'->>'base_sha256' = $4
              AND manifest->'edition'->>'as_of' <= $5
            ORDER BY revision DESC LIMIT 1
            """,
            [
                self.publication_id,
                self.publisher_id,
                self.revision,
                edition["base_sha256"],
                day.isoformat(),
            ],
            using="networkle",
        )
        if rows:
            release = require_json_object(rows[0], "memory.edition")
            earlier = await type(self).get(str(release["release_id"]))
            if earlier is not None and not earlier.withdrawn:
                return earlier
        return self

    @classmethod
    async def list_current_by_title_asc(cls) -> list[MemoryPublication]:
        rows = await execute_raw(
            """
            SELECT publication_id, publisher_id, revision, title, description
            FROM (
                SELECT DISTINCT ON (publication_id)
                       publication_id, publisher_id, revision, title, description, withdrawn
                FROM memory_releases ORDER BY publication_id, revision DESC
            ) latest WHERE NOT withdrawn ORDER BY lower(title), publication_id
            """,
            [],
            using="networkle",
        )
        return [MemoryPublication.model_validate(row) for row in rows]

    @classmethod
    async def _lock_current(cls, publication_id: str) -> Self | None:
        _ = await execute_raw(
            "SELECT pg_advisory_xact_lock(hashtextextended($1, 0)) IS NULL AS locked",
            [f"memory-release:{publication_id}"],
            using="networkle",
        )
        return await cls.first_by_revision_desc(publication_id)

    @classmethod
    async def publish(
        cls,
        publisher: str,
        request: MemoryPublishRequest,
        *,
        reconcile: bool = False,
        previous_sha256: str | None = None,
    ) -> tuple[Self, bool]:
        """Ручная публикация требует следующий номер. Джоба сверяет также содержимое."""
        if not reconcile and (
            request.manifest.edition is not None or request.manifest.index_sha256 is not None
        ):
            raise PlatformConflictError("Only the refresh job can set source provenance")
        candidate = cls.from_request(publisher, request)
        async with atomic(using="networkle"):
            current = await cls._lock_current(request.publication_id)
            if current is not None and current.publisher_id != publisher:
                raise PlatformConflictError("Memory publication owner changed")
            if reconcile and current is not None:
                fingerprint = current.fingerprint()
                if current.withdrawn or fingerprint == candidate.fingerprint():
                    return current, False
                if fingerprint != previous_sha256:
                    raise PlatformConflictError("Unexpected memory publication content")
            if current is None:
                if not reconcile and request.revision != 1:
                    raise PlatformConflictError("First memory revision must be 1")
            elif request.revision != current.revision + 1:
                raise PlatformConflictError("Refresh the catalog before publishing")
            return await cls.objects.create(instance=candidate), True

    @classmethod
    async def revoke(cls, publisher: str, publication_id: str, revision: int) -> None:
        async with atomic(using="networkle"):
            current = await cls._lock_current(publication_id)
            if current is None or current.publisher_id != publisher or current.revision != revision:
                raise PlatformConflictError("Refresh the catalog before withdrawal")
            _ = await cls.objects.filter(
                publication_id=publication_id, revision__lte=revision, withdrawn=False
            ).update(withdrawn=True)
