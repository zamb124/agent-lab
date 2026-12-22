"""Удаление zombie-копий защищённых штампом сущностей, созданных до guard'а access request.

До введения guard'а access request копировал attributes оптом вместе со scope-штампами:
user/session-штамп ссылается на subject или сессию исходной компании, которых в компании
копии не существует — такая копия невидима всем членам целевой компании навсегда и не
несёт никакой функции. Guard теперь не даёт создать новые, а этот одноразовый backfill
удаляет накопленные: каноническим delete_entity, чтобы ушли relationships, attachments,
FGA-тюплы и RAG-документы. Повторный запуск идемпотентен — после первой чистки выборка
пуста.
"""
from __future__ import annotations

import asyncio
import sys

from apps.networkle.config import get_networkle_settings
from apps.networkle.di import NetworkleDi
from apps.networkle.models.networkle_entity import NetworkleEntity
from core.di import open_di
from core.di.kit import ProcessIdentity
from core.files.urls import resolve_files_route_segment
from core.logging import get_logger

logger = get_logger(__name__)


async def cleanup_protected_scope_copies() -> int:
    settings = get_networkle_settings()
    async with open_di(
        NetworkleDi,
        settings=settings,
        identity=ProcessIdentity(
            service_name="networkle",
            files_route_segment=resolve_files_route_segment("networkle"),
        ),
        database="networkle_url",
    ) as di:
        zombies = await NetworkleEntity.list_protected_scope_copies_by_entity_id_asc()
        removed = 0
        for zombie in zombies:
            deleted = await di.entity_service.delete_entity(zombie.entity_id)
            if deleted:
                removed += 1
            logger.info(
                "networkle.scoped_copy_cleanup.deleted",
                entity_id=zombie.entity_id,
                company_id=zombie.company_id,
                source_entity_id=zombie.source_entity_id,
                deleted=deleted,
            )
        logger.info("networkle.scoped_copy_cleanup.complete", removed=removed, scanned=len(zombies))
        return removed


def main() -> int:
    removed = asyncio.run(cleanup_protected_scope_copies())
    _ = sys.stdout.write(f"removed={removed}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
