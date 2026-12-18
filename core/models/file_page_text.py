"""Immutable recognized pages. Only a versioned Files selection can reopen one."""

from typing import ClassVar

from oxyde import Field as DbField
from oxyde import execute_raw

from core.files.checksum import compute_content_checksum_sha256
from core.files.selection import FileSelection
from core.models.platform_model import PlatformModel


class FilePageText(PlatformModel):
    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "file_page_texts"

    file_page_text_id: str = DbField(db_pk=True, max_length=64)
    file_id: str = DbField(db_index=True)
    payload: str = DbField(db_type="TEXT")

    @staticmethod
    def _digest(ref: FileSelection, payload: str) -> str:
        address = ref.model_dump_json(exclude={"ocr_id"})
        return compute_content_checksum_sha256(f"{address}\n{payload}".encode())

    @classmethod
    async def pin(cls, ref: FileSelection, payload: str) -> FileSelection | None:
        """Never publish text against a concurrently replaced or removed source."""
        key = cls._digest(ref, payload)
        rows = await execute_raw(
            """
            WITH source AS (
                SELECT file_id FROM files WHERE file_id = $1 AND checksum = $2
                    AND deleted_at IS NULL AND status <> 'deleted' FOR SHARE
            ), saved AS (
                INSERT INTO file_page_texts (file_page_text_id, file_id, payload)
                SELECT $3, file_id, $4 FROM source ON CONFLICT DO NOTHING
            )
            SELECT file_id FROM source
            """,
            [ref.file_id, ref.checksum, key, payload], using="shared",
        )
        return ref.model_copy(update={"ocr_id": key}) if rows else None

    @classmethod
    async def load(cls, ref: FileSelection) -> str | None:
        row = await cls.objects.filter(file_page_text_id=ref.ocr_id, file_id=ref.file_id).first()
        if row is None or cls._digest(ref, row.payload) != ref.ocr_id:
            return None
        return row.payload
