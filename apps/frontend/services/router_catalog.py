"""Publish discovery changes outside the request path, once per deployment revision."""

import asyncio

from core.ai.router_access import RouterAccessDenied, RouterApplicationAccess
from core.ai.router_identity import InvalidRouterKey
from core.db.advisory_lock import try_session_advisory_lock
from core.errors.boundary import PlatformAccessDeniedError
from core.logging import get_logger
from core.models.api_key import ApiKeyRecord

logger = get_logger(__name__)
_BATCH = 64
_INTERVAL = 10


async def refresh_catalogs(access: RouterApplicationAccess) -> int:
    revision = access.catalog_revision
    if not revision or access.deployment.draining:
        return 0
    count = 0
    after = ""
    while keys := await ApiKeyRecord.pending_router_catalogs_by_key_id_asc(revision, after, _BATCH):
        for key_id in keys:
            try:
                await access.publish_catalog(key_id)
            except (InvalidRouterKey, RouterAccessDenied, PlatformAccessDeniedError):
                # The dependency fence already invalidates any earlier publication.
                continue
            except Exception as exc:
                # A malformed provider profile must not prevent unrelated tenants from publishing.
                logger.error("router.catalog.publish_failed", key_id=key_id, reason=type(exc).__name__)
            else:
                count += 1
        after = keys[-1]
        if len(keys) < _BATCH:
            break
    return count


async def publish_catalogs(access: RouterApplicationAccess, database_url: str | None) -> None:
    revision = access.catalog_revision
    if not revision:
        return
    while True:
        try:
            async with try_session_advisory_lock(database_url, "router.catalog", revision) as leader:
                if leader:
                    count = await refresh_catalogs(access)
                    if count:
                        logger.info("router.catalog.published", count=count, revision=revision)
        except Exception as exc:
            logger.error("router.catalog.refresh_failed", reason=type(exc).__name__)
        await asyncio.sleep(_INTERVAL)
