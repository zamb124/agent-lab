"""Backfill support-каналов для существующих компаний (sync.mdc).

Идемпотентен: `ensure_support_channel` доводит строку канала, FGA owner и
каскадные гранты до целевого состояния. Запуск: `uv run python -m apps.sync.backfill_support`.
"""

from __future__ import annotations

import asyncio
import sys

from apps.sync.di import SyncDi
from core.config import get_settings
from core.di import open_di
from core.di.kit import ProcessIdentity
from core.files.urls import resolve_files_route_segment
from core.logging import get_logger
from core.models.identity_models import Company

logger = get_logger(__name__)


async def backfill_support_channels(*, limit: int | None = None) -> int:
    """Создаёт support-канал каждой компании без него. Возвращает число обеспеченных."""
    settings = get_settings()
    async with open_di(
        SyncDi,
        settings=settings,
        identity=ProcessIdentity(
            service_name="sync",
            files_route_segment=resolve_files_route_segment("sync"),
        ),
        database="sync_url",
    ) as di:
        companies = await Company.list(limit=limit if limit is not None else 100000)
        ensured = 0
        for company in companies:
            owner = company.owner_user_id
            if owner is None or owner.strip() == "":
                logger.warning("backfill_support.skip_no_owner", company_id=company.company_id)
                continue
            _ = await di.support_channel_service.ensure_support_channel(
                company.company_id, owner_user_id=owner
            )
            ensured += 1
        return ensured


def main() -> None:
    limit = None
    if len(sys.argv) > 1:
        limit = int(sys.argv[1])
    count = asyncio.run(backfill_support_channels(limit=limit))
    logger.info("backfill_support.done", ensured=count)


if __name__ == "__main__":
    main()
