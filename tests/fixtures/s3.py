"""Фикстуры S3 для тестов: явное закрытие aiobotocore/aiohttp-сессий."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import AsyncExitStack

import pytest_asyncio

from core.files.object_store.s3_client import S3Client, S3ClientFactory


async def ensure_bucket(endpoint: str, access_key: str, secret: str, bucket: str) -> None:
    """Use the same idempotent bucket setup as production SeaweedFS."""
    async with S3Client(
        bucket_name=bucket, access_key_id=access_key, secret_access_key=secret,
        endpoint_url=endpoint, provider_name="seaweedfs",
    ) as client:
        await client.ensure_bucket(bucket)


def require_s3_configured() -> None:
    """Проверяет, что S3 включён и platform bucket задан, без открытия HTTP-сессии."""
    from core.config import get_settings

    settings = get_settings()
    if not settings.s3.enabled:
        raise ValueError("S3 отключен в конфигурации")
    if settings.s3.bucket_name == "":
        raise ValueError("s3.bucket_name is required")


@pytest_asyncio.fixture(scope="session")
async def s3_client() -> AsyncIterator[S3Client]:
    """S3Client для platform bucket; закрывает aiobotocore-сессию в teardown."""
    async with S3ClientFactory.create_platform_client() as client:
        yield client


@pytest_asyncio.fixture
async def s3_object_key(s3_client: S3Client, unique_id: str) -> AsyncIterator[Callable[[str], str]]:
    """Isolate each test under its own prefix and clean all registered objects on failure."""
    async with AsyncExitStack() as cleanup:
        def key(name: str) -> str:
            path = f"test/{unique_id}/{name}"
            cleanup.push_async_callback(s3_client.delete_file, path)
            return path

        yield key
