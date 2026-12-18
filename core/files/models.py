"""
Модели для работы с файлами (shared между всеми сервисами).

ВАЖНО: Это shared модели - используются всеми сервисами через shared БД.
"""

from collections.abc import AsyncIterator
from datetime import datetime, timezone
from enum import Enum
from typing import ClassVar, Self, override

from oxyde import Field as DbField
from oxyde import Index as OxydeIndex
from oxyde import Q
from pydantic import BaseModel, Field, SerializerFunctionWrapHandler, model_serializer

from core.documents.names import autorename, name_key, validate_original_name
from core.errors.boundary import PlatformConflictError
from core.files.create_spec import FileSourceKind
from core.files.object_storage import PLATFORM_STORAGE_ID
from core.files.retention import FileRetentionKind, FileRetentionSpec, resolve_retention_ttl_seconds
from core.files.selection import FileSelection
from core.files.urls import files_download_url
from core.models.platform_model import PlatformModel
from core.types import JsonObject, require_serializer_json_object


class FileStatus(str, Enum):
    """Статус файла"""

    UPLOADING = "uploading"
    UPLOADED = "uploaded"
    READY = "ready"
    FAILED = "failed"
    DELETED = "deleted"


class AudioTranscriptionStatus(str, Enum):
    """Канонический статус транскрипции аудио."""

    IDLE = "idle"
    PROCESSING = "processing"
    DONE = "done"
    FAILED = "failed"


STT_FAILED_ERROR_CODE = "stt_failed"
_NAME_BATCH_SIZE = 64


class FileRecord(PlatformModel):
    """Файл. Глобальная таблица ``files`` в ``platform_shared``.

    Доступ к байтам проверяет ``FileGate`` по принципалу, не менеджер.
    ``s3_key`` и ``storage_id`` пишутся в таблицу и не попадают в JSON ответа.
    """

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    file_id: str = DbField(db_pk=True, description="Уникальный ID файла в системе")

    class Meta:
        is_table: bool = True
        table_name: str = "files"
        indexes: list[OxydeIndex] = [
            OxydeIndex(
                ["catalog_id", "name_key"],
                unique=True,
                where="deleted_at IS NULL AND catalog_id IS NOT NULL",
            ),
        ]

    original_name: str = DbField(db_type="TEXT", description="Оригинальное имя файла")
    s3_key: str = DbField(db_type="TEXT", description="Ключ файла в S3")
    storage_id: str = DbField(
        db_index=True,
        description="Хранилище байтов: platform или storage_id компании",
    )
    storage_url: str | None = DbField(
        default=None,
        db_type="TEXT",
        description="Прямой URL источника файла для proxy-download",
    )
    content_type: str = DbField(db_type="TEXT", description="MIME тип файла")
    file_size: int = DbField(description="Размер файла в байтах")
    checksum: str | None = DbField(
        default=None,
        description="SHA-256 hex содержимого файла (как при upload в core.files.api)",
    )
    status: FileStatus = DbField(
        default=FileStatus.UPLOADING, db_index=True, description="Статус файла"
    )
    uploaded_by: str | None = DbField(default=None, description="ID пользователя который загрузил")
    company_id: str | None = DbField(
        default=None, db_index=True, description="ID компании владельца файла"
    )
    metadata: JsonObject = DbField(
        default_factory=dict, description="Дополнительные метаданные файла"
    )
    tags: list[str] = DbField(default_factory=list, description="Теги для категоризации")
    is_public: bool = DbField(default=False, description="Доступен ли файл без авторизации")
    download_url: str | None = DbField(
        default=None,
        db_type="TEXT",
        description=(
            "Same-origin download URL сервиса, который создал FileRecord "
            "(`/{segment}/api/v1/files/download/{file_id}`)."
        ),
    )
    created_at: datetime = DbField(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Время создания файла",
    )
    updated_at: datetime = DbField(
        default_factory=lambda: datetime.now(timezone.utc),
        db_index=True,
        description="Время обновления файла",
    )
    source_kind: str = DbField(
        default="", max_length=64, db_index=True, description="FileSourceKind записи"
    )
    catalog_id: str | None = DbField(
        default=None,
        max_length=64,
        db_index=True,
        description="Каталог Документов; NULL только у exempt-источников",
    )
    name_key: str | None = DbField(
        default=None,
        max_length=255,
        description="NFC casefold original_name для уникальности в каталоге",
    )
    deleted_at: datetime | None = DbField(default=None, description="Корзина Документов")
    deleted_by_user_id: str | None = DbField(default=None, max_length=100)
    authz_synced_at: datetime | None = DbField(default=None)
    retention_kind: str | None = DbField(
        default=None,
        description="Канонический FileRetentionKind для audit и purge",
    )
    expires_at: datetime | None = DbField(
        default=None,
        db_index=True,
        description="None только для permanent (ttl_seconds=0)",
    )
    duration_ms: int | None = DbField(
        default=None, description="Длительность аудио в миллисекундах"
    )
    language: str | None = DbField(default=None, description="Язык аудио (ru, en, ...)")
    sample_rate: int | None = DbField(default=None, description="Частота дискретизации в Гц")
    channels: int | None = DbField(default=None, description="Количество аудио каналов (1, 2)")
    audio_format: str | None = DbField(default=None, description="Формат аудио (mp3, wav, ogg)")
    transcription_status: AudioTranscriptionStatus = DbField(
        default=AudioTranscriptionStatus.IDLE,
        description="Текущий статус расшифровки аудио.",
    )
    transcription_text: str | None = DbField(
        default=None, db_type="TEXT", description="Результат распознавания речи."
    )
    transcription_error: str | None = DbField(
        default=None, db_type="TEXT", description="Текст ошибки расшифровки."
    )
    transcription_provider: str | None = DbField(
        default=None,
        description="Идентификатор STT-провайдера, обработавшего аудио.",
    )

    @classmethod
    async def list_unordered_expired(cls, *, before: datetime, limit: int) -> list[Self]:
        """Живые файлы с expires_at не позже before и статусом не DELETED. Порядка нет. Не больше limit."""
        return await (
            cls.objects.filter(
                deleted_at__isnull=True,
                expires_at__isnull=False,
                expires_at__lte=before,
            )
            .exclude(status=FileStatus.DELETED)
            .limit(limit)
            .all()
        )

    @classmethod
    async def list_missing_retention_by_file_id_asc(
        cls, *, limit: int, offset: int, file_ids: list[str] | None = None,
    ) -> list[Self]:
        """Stable order allows the caller to advance past unresolved rows without changing them."""
        finite_kinds = [
            kind.value
            for kind in FileRetentionKind
            if resolve_retention_ttl_seconds(FileRetentionSpec(kind=kind)) > 0
        ]
        if file_ids == []:
            return []
        candidates = cls.objects.filter(deleted_at__isnull=True).exclude(status=FileStatus.DELETED)
        if file_ids is not None:
            candidates = candidates.filter(file_id__in=file_ids)
        return await (
            candidates.filter(
                Q(retention_kind__isnull=True)
                | Q(expires_at__isnull=True, retention_kind__in=finite_kinds)
            )
            .order_by("file_id")
            .offset(offset)
            .limit(limit)
            .all()
        )

    async def fill_missing_retention(self, kind: FileRetentionKind, expires_at: datetime | None) -> bool:
        """Change only retention, only while the row still matches the backfill snapshot."""
        if self.retention_kind is not None and (self.expires_at is not None or self.retention_kind != kind):
            return False
        affected = await FileRecord.objects.filter(
            file_id=self.file_id, updated_at=self.updated_at, checksum=self.checksum, source_kind=self.source_kind,
            retention_kind=self.retention_kind, expires_at=self.expires_at, deleted_at__isnull=True,
        ).exclude(status=FileStatus.DELETED).update(
            retention_kind=kind.value, expires_at=expires_at, updated_at=datetime.now(timezone.utc),
        )
        return affected == 1

    @classmethod
    def _alive_storage_query(cls, storage_id: str, company_id: str, created_before: datetime | None):
        query = cls.objects.filter(
            company_id=company_id, storage_id=storage_id, deleted_at__isnull=True,
        ).exclude(status=FileStatus.DELETED)
        if storage_id == PLATFORM_STORAGE_ID:
            # Never transfer infrastructure artifacts or records of unknown origin.
            allowed = [kind.value for kind in FileSourceKind if kind != FileSourceKind.PLATFORM_AUXILIARY]
            query = query.filter(source_kind__in=allowed)
            # Platform storage keeps accepting uploads throughout a company's move.
            if created_before is not None:
                query = query.filter(created_at__lt=created_before)
        return query

    @classmethod
    async def count_for_storage(
        cls, storage_id: str, *, company_id: str, created_before: datetime | None = None
    ) -> int:
        return await cls._alive_storage_query(storage_id, company_id, created_before).count()

    @classmethod
    async def list_alive_for_storage_by_file_id_asc(
        cls, storage_id: str, *, company_id: str, created_before: datetime, limit: int,
    ) -> list[Self]:
        """Файлы компании в исходном хранилище по file_id ASC, не больше limit."""
        return await cls._alive_storage_query(storage_id, company_id, created_before).order_by("file_id").limit(limit).all()

    @classmethod
    async def claim_storage_move(
        cls,
        file_id: str,
        *,
        company_id: str,
        source_storage_id: str,
        target_storage_id: str,
        s3_key: str,
        checksum: str | None,
    ) -> bool:
        affected = await cls.objects.filter(
            file_id=file_id,
            company_id=company_id,
            storage_id=source_storage_id,
            s3_key=s3_key,
            checksum=checksum,
            deleted_at__isnull=True,
        ).exclude(status=FileStatus.DELETED).update(storage_id=target_storage_id, storage_url=None)
        return affected == 1

    @classmethod
    async def claim_content_replace(
        cls,
        file_id: str,
        *,
        expected_checksum: str | None,
        expected_storage_id: str,
        expected_s3_key: str,
        s3_key: str,
        file_size: int,
        checksum: str,
    ) -> bool:
        query = cls.objects.filter(
            file_id=file_id, checksum=expected_checksum, storage_id=expected_storage_id,
            s3_key=expected_s3_key, deleted_at__isnull=True,
        ).exclude(status=FileStatus.DELETED)
        affected = await query.update(s3_key=s3_key, file_size=file_size, checksum=checksum)
        return affected == 1

    @classmethod
    async def list_pending_authz_with_catalog_by_created_at_asc(cls, *, limit: int) -> list[Self]:
        """Файлы с пустым authz_synced_at и непустым catalog_id, ORDER BY created_at ASC, не больше limit."""
        return await (
            cls.objects.filter(authz_synced_at__isnull=True, catalog_id__isnull=False)
            .order_by("created_at")
            .limit(limit)
            .all()
        )

    @classmethod
    async def mark_authz_synced(cls, file_id: str, synced_at: datetime) -> None:
        _ = await cls.objects.filter(file_id=file_id).update(authz_synced_at=synced_at)

    @classmethod
    async def list_with_catalog_by_created_at_asc(cls, *, limit: int) -> list[Self]:
        """Файлы с catalog_id, ORDER BY created_at ASC, не больше limit."""
        if limit < 1:
            raise ValueError("limit must be positive")
        return await (
            cls.objects.filter(catalog_id__isnull=False).order_by("created_at").limit(limit).all()
        )

    @classmethod
    async def list_alive_by_original_name_by_created_at_desc(
        cls, company_id: str, original_name: str, *, limit: int
    ) -> list[Self]:
        """Живые файлы компании с этим именем, ORDER BY created_at DESC."""
        if limit < 1:
            raise ValueError("limit must be positive")
        return await (
            cls.objects.filter(
                company_id=company_id,
                original_name=original_name,
                deleted_at__isnull=True,
            )
            .order_by("-created_at")
            .limit(limit)
            .all()
        )

    @classmethod
    async def list_alive_in_catalog_by_updated_at_desc(
        cls, *, company_id: str, catalog_id: str
    ) -> list[Self]:
        """Живые файлы каталога, ORDER BY updated_at DESC. Предела нет. Пустые поля не проверяются."""
        return await (
            cls.objects.filter(
                company_id=company_id, catalog_id=catalog_id, deleted_at__isnull=True
            )
            .order_by("-updated_at")
            .all()
        )

    @classmethod
    async def count_in_catalog(cls, catalog_id: str) -> int:
        return await cls.objects.filter(catalog_id=catalog_id, deleted_at__isnull=True).count()

    @classmethod
    async def count_held_in_catalog(cls, catalog_id: str) -> int:
        return await cls.objects.filter(catalog_id=catalog_id).count()

    @classmethod
    async def by_file_id(cls, file_id: str, company_id: str) -> Self | None:
        """Строка по file_id в компании. Нет строки — None. Пустые идентификаторы не проверяются."""
        return await cls.objects.filter(file_id=file_id, company_id=company_id).get_or_none()

    @classmethod
    async def alive_by_checksum_source_and_name(
        cls,
        *,
        company_id: str,
        source_kind: str,
        checksum: str,
        original_name: str,
        is_public: bool,
    ) -> Self | None:
        """Живой файл компании данного источника по содержимому и имени. Нет записи — None."""
        return await (
            cls.objects.filter(
                company_id=company_id,
                source_kind=source_kind,
                checksum=checksum,
                original_name=original_name,
                is_public=is_public,
                deleted_at__isnull=True,
            )
            .exclude(status=FileStatus.DELETED)
            .get_or_none()
        )

    @classmethod
    async def count_alive(cls, company_id: str) -> int:
        return await cls.objects.filter(
            company_id=company_id, deleted_at__isnull=True, catalog_id__isnull=False
        ).count()

    @classmethod
    async def list_alive_matching_original_name_by_updated_at_desc(
        cls,
        company_id: str,
        catalog_ids: list[str],
        title_query: str,
        limit: int,
    ) -> list[Self]:
        """Живые файлы компании в каталогах, у которых original_name содержит title_query. Порядок — updated_at по убыванию, не больше limit. Пустой список каталогов — []."""
        if not catalog_ids:
            return []
        return await (
            cls.objects.filter(
                company_id=company_id,
                catalog_id__in=catalog_ids,
                deleted_at__isnull=True,
                original_name__icontains=title_query,
            )
            .order_by("-updated_at")
            .limit(limit)
            .all()
        )

    @classmethod
    async def list_with_catalog_by_original_name_asc(
        cls, company_id: str, query: str, limit: int
    ) -> list[Self]:
        """Живые файлы компании с каталогом по возрастанию original_name, не больше limit. Пустой query не фильтрует имя."""
        rows = cls.objects.filter(
            company_id=company_id, deleted_at__isnull=True, catalog_id__isnull=False
        )
        if query != "":
            rows = rows.filter(original_name__icontains=query)
        return await rows.order_by("original_name").limit(limit).all()

    @classmethod
    async def iter_alive(
        cls, company_id: str, *, name_query: str = "", catalog_id: str | None = None, file_ids: list[str] | None = None
    ) -> AsyncIterator[Self]:
        boundary: datetime | None = None
        seen_at_boundary: list[str] = []
        batch_size = 256
        while True:
            rows = await cls.list_alive_by_updated_at_desc(
                company_id,
                name_query=name_query,
                catalog_id=catalog_id,
                file_ids=file_ids,
                limit=batch_size,
                through=boundary,
                exclude_ids=seen_at_boundary,
            )
            for record in rows:
                yield record
            if len(rows) < batch_size:
                return
            # Oxyde supports range filters on timestamps but not on string IDs.
            # Revisit just the final timestamp, excluding its already emitted IDs.
            if boundary != rows[-1].updated_at:
                boundary = rows[-1].updated_at
                seen_at_boundary.clear()
            seen_at_boundary.extend(item.file_id for item in rows if item.updated_at == boundary)

    @classmethod
    async def list_alive_by_updated_at_desc(
        cls,
        company_id: str,
        *,
        name_query: str,
        limit: int,
        through: datetime | None = None,
        exclude_ids: list[str] | None = None,
        catalog_id: str | None = None,
        file_ids: list[str] | None = None,
    ) -> list[Self]:
        """Живые файлы компании, ORDER BY updated_at DESC, не больше limit.

        Пустой name_query не фильтрует имя. Непустой — original_name содержит подстроку
        без учёта регистра. Каталог не обязателен: сюда входят и файлы code node.
        """
        if company_id == "":
            raise ValueError("company_id is required")
        if limit < 1:
            raise ValueError("limit must be >= 1")
        rows = cls.objects.filter(company_id=company_id, deleted_at__isnull=True).exclude(
            status=FileStatus.DELETED
        )
        if name_query != "":
            rows = rows.filter(original_name__icontains=name_query)
        if catalog_id is not None:
            rows = rows.filter(catalog_id=catalog_id)
        if file_ids is not None:
            if not file_ids:
                return []
            rows = rows.filter(file_id__in=file_ids)
        if through is not None:
            rows = rows.filter(updated_at__lte=through)
        if exclude_ids:
            rows = rows.exclude(file_id__in=exclude_ids)
        return await rows.order_by("-updated_at", "-file_id").limit(limit).all()

    @classmethod
    async def mark_trashed(cls, record: Self, *, user_id: str, deleted_at: datetime) -> Self:
        record.deleted_at = deleted_at
        record.deleted_by_user_id = user_id
        _ = await record.save()
        return record

    @classmethod
    async def clear_trash(cls, record: Self) -> Self:
        record.deleted_at = None
        record.deleted_by_user_id = None
        _ = await record.save()
        return record

    @classmethod
    async def trashed_in_catalog(cls, catalog_id: str) -> list[Self]:
        return await cls.objects.filter(
            catalog_id=catalog_id,
            deleted_at__isnull=False,
        ).all()

    @classmethod
    async def trashed_in_namespace_by_deleted_at_desc(
        cls, company_id: str, namespace_catalog_ids: list[str]
    ) -> list[Self]:
        """Файлы namespace в корзине, ORDER BY deleted_at DESC. Предела нет. Пустой namespace_catalog_ids — []."""
        if not namespace_catalog_ids:
            return []
        return await (
            cls.objects.filter(
                company_id=company_id,
                catalog_id__in=namespace_catalog_ids,
                deleted_at__isnull=False,
            )
            .order_by("-deleted_at")
            .all()
        )

    @classmethod
    async def claim_catalog_name(
        cls,
        record: Self,
        *,
        company_id: str,
        catalog_id: str,
        original_name: str,
        conflict: str,
        dedupe_identical: bool,
    ) -> Self:
        """Choose the first free name while the caller holds the destination catalog lock."""
        checked_name = validate_original_name(original_name)
        offset = 0
        while True:
            # One indexed lookup for the common case, then bounded batches for recurring reports.
            candidates = (
                [checked_name]
                if offset == 0
                else [
                    autorename(checked_name, number)
                    for number in range(offset, offset + _NAME_BATCH_SIZE)
                ]
            )
            keys = [name_key(candidate) for candidate in candidates]
            occupied = {
                row.name_key: row
                for row in await cls.objects.filter(
                    catalog_id=catalog_id,
                    name_key__in=keys,
                    deleted_at=None,
                ).all()
            }
            for candidate, key in zip(candidates, keys, strict=True):
                existing = occupied.get(key)
                if existing is None or existing.file_id == record.file_id:
                    stored = record.model_copy(
                        update={
                            "original_name": candidate,
                            "catalog_id": catalog_id,
                            "name_key": key,
                            "company_id": company_id,
                        }
                    )
                    _ = await cls.set(stored)
                    return stored
                if (
                    dedupe_identical
                    and existing.source_kind == record.source_kind
                    and existing.metadata == record.metadata
                    and existing.uploaded_by == record.uploaded_by
                    and existing.is_public == record.is_public
                    and existing.content_type == record.content_type
                    and existing.retention_kind == record.retention_kind
                    and existing.tags == record.tags
                    and existing.checksum is not None
                    and existing.checksum == record.checksum
                ):
                    return existing
                if conflict == "fail":
                    raise PlatformConflictError(f"name already exists: {candidate}")
                if conflict == "replace":
                    raise PlatformConflictError(f"replace target: {existing.file_id}")
            offset += len(candidates)

    @model_serializer(mode="wrap", when_used="json")
    def _json_without_storage_location(self, handler: SerializerFunctionWrapHandler) -> JsonObject:
        payload = require_serializer_json_object(handler, self, "FileRecord")
        for name in ("s3_key", "storage_id"):
            if name in payload:
                del payload[name]
        return payload

    @override
    async def pre_save(self, *, is_create: bool, update_fields: set[str] | None = None) -> None:
        _ = update_fields
        now = datetime.now(timezone.utc)
        if is_create and "created_at" not in self.model_fields_set:
            self.created_at = now
        self.updated_at = now

    @property
    def revision_parent_id(self) -> str | None:
        if self.source_kind != FileSourceKind.DOCUMENT_REVISION:
            return None
        ref = self.metadata.get("source_ref")
        parent = ref.get("parent_file_id") if isinstance(ref, dict) else None
        return parent if isinstance(parent, str) and parent and parent != self.file_id else None

    @property
    def url(self) -> str:
        """
        Same-origin URL для доступа к файлу через Files API текущего или создавшего сервиса.

        Если `download_url` задан при создании — возвращает его.
        Иначе строит URL по `files_route_segment` процесса.
        """
        if self.download_url:
            return self.download_url
        return files_download_url(self.file_id)


class AudioAttachmentContent(BaseModel):
    """Канонический payload аудио-вложения для сообщений сервисов."""

    file_id: str = Field(description="Идентификатор файла в системе.")
    original_name: str = Field(description="Оригинальное имя файла.")
    content_type: str = Field(description="MIME-тип аудиофайла.")
    file_size: int = Field(description="Размер аудио в байтах.")
    duration_ms: int = Field(description="Длительность аудио в миллисекундах.")
    waveform: list[int] | None = Field(
        default=None,
        description="Опциональные значения амплитуды для визуализации волны.",
    )
    transcription_status: AudioTranscriptionStatus = Field(
        default=AudioTranscriptionStatus.IDLE,
        description="Текущий статус расшифровки аудио.",
    )
    transcription_text: str | None = Field(
        default=None,
        description="Результат распознавания речи.",
    )
    transcription_error: str | None = Field(
        default=None,
        description="Текст ошибки расшифровки.",
    )
    source_speech_to_chat: bool = Field(
        default=False,
        description="Сегмент с серверного speech-to-chat; авто-STT канала на сообщение не ставится.",
    )


class FilePreviewPage(BaseModel):
    """Visible half-open interval in preview text, in Unicode code points."""

    ref: FileSelection
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    full_length: int = Field(ge=0)


class FileReadPreviewResponse(BaseModel):
    """Текстовое превью содержимого файла (извлечение без vision для изображений)."""

    ref: FileSelection
    pages: list[FilePreviewPage] = Field(default_factory=list)
    text: str = Field(description="Извлечённый текст (может быть усечён для UI)")
    truncated: bool = Field(description="Усечён ли текст по лимиту превью")
    page_count: int = Field(default=0, description="Число страниц после чтения")
    detected_kind: str = Field(description="Тип файла по FileReader")
    content_type: str | None = Field(default=None, description="Content-Type после распознавания")
    warnings: list[str] = Field(default_factory=list, description="Предупреждения парсера")
    preview_note: str | None = Field(
        default=None,
        description="Пояснение для пользователя (например для изображений)",
    )


class VideoAttachmentContent(BaseModel):
    """Видеовложение в сообщении (запись звонка и т.п.)."""

    file_id: str = Field(description="Идентификатор файла в системе.")
    original_name: str = Field(description="Оригинальное имя файла.")
    content_type: str = Field(description="MIME-тип, например video/mp4.")
    file_size: int = Field(description="Размер файла в байтах.")
    duration_ms: int | None = Field(
        default=None,
        description="Длительность в миллисекундах, если известна.",
    )
    transcription_status: AudioTranscriptionStatus = Field(
        default=AudioTranscriptionStatus.IDLE,
        description="Статус расшифровки аудиодорожки.",
    )
    transcription_text: str | None = Field(
        default=None,
        description="Результат распознавания речи.",
    )
    transcription_error: str | None = Field(
        default=None,
        description="Текст ошибки расшифровки.",
    )
