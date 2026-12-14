"""Опубликованные редакции. В каталоге нет ссылок на строки исходных пространств."""

from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index, execute_raw

from apps.crm.models.memory_contracts import MemoryPublication, MemoryPublishRequest
from core.models.platform_model import PlatformModel
from core.types import JsonObject, require_json_object
from core.utils.time import utcnow


class MemoryRelease(PlatformModel):
    """Снимок явно отобранных материалов издателя. Меняется только отметка отзыва."""

    __database_alias__: ClassVar[str | None] = "crm"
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
    created_at: datetime = DbField(default_factory=utcnow)
    withdrawn: bool = DbField(default=False)

    def publication(self) -> MemoryPublication:
        return MemoryPublication(
            publication_id=self.publication_id,
            revision=self.revision,
            publisher_id=self.publisher_id,
            title=self.title,
            description=self.description,
        )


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
                request.manifest.model_dump(mode="json"), "memory.manifest"
            ),
        )

    @classmethod
    async def first_by_revision_desc(cls, publication_id: str) -> Self | None:
        return await cls.objects.filter(publication_id=publication_id).order_by("-revision").first()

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
            using="crm",
        )
        return [MemoryPublication.model_validate(row) for row in rows]

    @classmethod
    async def create(cls, row: Self) -> Self:
        return await cls.objects.create(instance=row)

    @classmethod
    async def revoke(cls, publication_id: str, revision: int) -> int:
        return await cls.objects.filter(
            publication_id=publication_id, revision__lte=revision, withdrawn=False
        ).update(withdrawn=True)
