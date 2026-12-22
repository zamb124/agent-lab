"""Общие данные стенда. Тот же путь для прямого запуска pytest из IDE."""

import asyncio

from core.authz.service import AuthzService
from tests.fixtures.auth import seed_default_memberships
from tests.fixtures.system_admin import ensure_test_system_admin
from tests.fixtures.test_database_env import TEST_DATABASE_ENV


async def _verify_migrations() -> None:
    from core.config.loader import get_project_root
    from core.db.migration_manifest import register_migration_services
    from core.db.migrations import applied_migration_names, migration_stems
    from core.db.parallel import across_databases
    from core.db.service_registry import get_all_services

    register_migration_services()
    root = get_project_root()
    requirements = {
        service.name: (service.get_db_url(), migration_stems(root / service.migrations_dir))
        for service in get_all_services()
    }
    applied = await across_databases(
        (url for url, stems in requirements.values() if stems), applied_migration_names,
    )
    stale_services = [
        name for name, (url, stems) in requirements.items()
        if stems and not set(stems).issubset(applied[url] or ())
    ]
    if stale_services:
        raise RuntimeError(
            "Миграции не применены для сервисов: "
            + ", ".join(stale_services)
            + " — выполните make test-up"
        )


async def _ensure_s3_bucket() -> None:
    import aioboto3
    from botocore.exceptions import ClientError

    bucket = TEST_DATABASE_ENV["S3__BUCKET_NAME"]
    async with aioboto3.Session().client(
        "s3",
        endpoint_url=TEST_DATABASE_ENV["S3__ENDPOINT_URL"],
        aws_access_key_id=TEST_DATABASE_ENV["S3__ACCESS_KEY_ID"],
        aws_secret_access_key=TEST_DATABASE_ENV["S3__SECRET_ACCESS_KEY"],
    ) as client:
        try:
            _ = await client.head_bucket(Bucket=bucket)
        except ClientError as exc:
            if exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode") != 404:
                raise
            _ = await client.create_bucket(Bucket=bucket)


async def prepare_platform(authz: AuthzService) -> None:
    async def prepare_database() -> None:
        await _verify_migrations()
        await ensure_test_system_admin(authz)
        await seed_default_memberships(authz)

    async with asyncio.TaskGroup() as group:
        _ = group.create_task(prepare_database())
        _ = group.create_task(_ensure_s3_bucket())
