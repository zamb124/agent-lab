"""Redis extract-cache для read_file.

Первый read = полный extract файла кладётся в Redis (TTL 24ч). Повторные read
(другие страницы / summary) — дешёвый render из кэша, без повторного S3 и парсинга.
Cache miss (истёк TTL / первого read не было) → caller перечитывает файл и кладёт
заново. Ошибки Redis не фатальны: кэш просто пропускается (см. RedisClient.get/set).
"""

from __future__ import annotations

from core.clients.process_store import ProcessStore
from core.clients.redis_client import RedisClient
from core.context import get_context
from core.files.reader.models import FileExtract
from core.logging import get_logger

logger = get_logger(__name__)

_EXTRACT_CACHE_TTL_SECONDS: int = 24 * 60 * 60
_KEY_PREFIX: str = "file_extract:v6"

_installed: ProcessStore[FileExtractCache] = ProcessStore("FileExtractCache")


class FileExtractCache:
    """Кэш extract и vision-страниц в Redis процесса."""

    def __init__(self, redis_client: RedisClient) -> None:
        self._redis: RedisClient = redis_client

    async def load_extract(
        self, *, file_id: str | None, checksum: str | None
    ) -> FileExtract | None:
        key = extract_cache_key(file_id=file_id, checksum=checksum)
        if key is None:
            return None
        raw = await self._redis.get(key)
        if raw is None:
            return None
        try:
            return FileExtract.model_validate_json(raw)
        except ValueError as exc:
            logger.warning("files.extract_cache", key=key, exc=exc)
            return None

    async def store_extract(self, extract: FileExtract) -> None:
        key = extract_cache_key(file_id=extract.file_id, checksum=extract.source_checksum)
        if key is None:
            return
        stored = await self._redis.set(
            key, extract.model_dump_json(), ttl=_EXTRACT_CACHE_TTL_SECONDS
        )
        if not stored:
            logger.warning("files.extract_cache", key=key)

    async def load_vision_page(
        self, *, file_id: str | None, checksum: str | None, page: int
    ) -> str | None:
        """Кэш одной обработанной vision-страницы (ленивый режим без пере-биллинга)."""
        key = _vision_page_key(file_id=file_id, checksum=checksum, page=page)
        if key is None:
            return None
        return await self._redis.get(key)

    async def store_vision_page(
        self, *, file_id: str | None, checksum: str | None, page: int, text: str
    ) -> None:
        key = _vision_page_key(file_id=file_id, checksum=checksum, page=page)
        if key is None:
            return
        _ = await self._redis.set(key, text, ttl=_EXTRACT_CACHE_TTL_SECONDS)

    async def load_vision_image(
        self,
        *,
        file_id: str | None,
        checksum: str | None,
        page: int,
        image_checksum: str,
    ) -> str | None:
        """Кэш OCR одного встроенного изображения PDF."""
        key = _vision_image_key(
            file_id=file_id,
            checksum=checksum,
            page=page,
            image_checksum=image_checksum,
        )
        if key is None:
            return None
        return await self._redis.get(key)

    async def store_vision_image(
        self,
        *,
        file_id: str | None,
        checksum: str | None,
        page: int,
        image_checksum: str,
        text: str,
    ) -> None:
        key = _vision_image_key(
            file_id=file_id,
            checksum=checksum,
            page=page,
            image_checksum=image_checksum,
        )
        if key is None:
            return
        _ = await self._redis.set(key, text, ttl=_EXTRACT_CACHE_TTL_SECONDS)


def install_file_extract_cache(cache: FileExtractCache) -> None:
    _installed.install(cache)


def reset_file_extract_cache() -> None:
    _installed.reset()


def file_extract_cache_is_installed() -> bool:
    return _installed.installed()


def require_file_extract_cache() -> FileExtractCache:
    return _installed.require()


def extract_cache_key(*, file_id: str | None, checksum: str | None) -> str | None:
    if not checksum or not file_id:
        return None
    context = get_context()
    tenant = context.active_company.company_id if context and context.active_company else None
    if not tenant:
        return None
    return f"{_KEY_PREFIX}:{tenant}:{file_id}:sha:{checksum}"


def _vision_page_key(*, file_id: str | None, checksum: str | None, page: int) -> str | None:
    base = extract_cache_key(file_id=file_id, checksum=checksum)
    if base is None:
        return None
    return f"{base}:vis:{page}"


def _vision_image_key(
    *,
    file_id: str | None,
    checksum: str | None,
    page: int,
    image_checksum: str,
) -> str | None:
    base = extract_cache_key(file_id=file_id, checksum=checksum)
    if base is None:
        return None
    return f"{base}:vis:{page}:img:{image_checksum}"


async def load_file_extract(*, file_id: str | None, checksum: str | None) -> FileExtract | None:
    return await require_file_extract_cache().load_extract(file_id=file_id, checksum=checksum)


async def store_file_extract(extract: FileExtract) -> None:
    await require_file_extract_cache().store_extract(extract)


async def load_vision_page(*, file_id: str | None, checksum: str | None, page: int) -> str | None:
    return await require_file_extract_cache().load_vision_page(
        file_id=file_id, checksum=checksum, page=page
    )


async def store_vision_page(
    *, file_id: str | None, checksum: str | None, page: int, text: str
) -> None:
    await require_file_extract_cache().store_vision_page(
        file_id=file_id, checksum=checksum, page=page, text=text
    )


async def load_vision_image(
    *,
    file_id: str | None,
    checksum: str | None,
    page: int,
    image_checksum: str,
) -> str | None:
    return await require_file_extract_cache().load_vision_image(
        file_id=file_id,
        checksum=checksum,
        page=page,
        image_checksum=image_checksum,
    )


async def store_vision_image(
    *,
    file_id: str | None,
    checksum: str | None,
    page: int,
    image_checksum: str,
    text: str,
) -> None:
    await require_file_extract_cache().store_vision_image(
        file_id=file_id,
        checksum=checksum,
        page=page,
        image_checksum=image_checksum,
        text=text,
    )
