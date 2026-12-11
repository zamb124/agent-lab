"""Backfill scope-штампов в vector index: переиндексация заштампованных сущностей.

До projection-а штампов в `_rag_metadata` chunk'и memory-фактов индексировались без
scope-измерений — retrieval-граница (`rag_visibility_filter`) не могла их увидеть
и ветка `$exists: false` пропускала их как доменный контент: приватные chunk'и были
читаемы прямым RAG search любым членом компании. Backfill переиндексирует все
заштампованные сущности с replace=True — metadata chunk'ов переписывается из текущих
attributes. Новые записи штампуются при индексации самим `_rag_metadata`, поэтому
backfill одноразовый; повторный запуск идемпотентен.
"""
from __future__ import annotations

import asyncio
import sys

from apps.crm.config import get_crm_settings
from apps.crm.di import CrmDi
from apps.crm.models.crm_entity import CRMEntity, index_crm_entity
from core.di import open_di
from core.di.kit import ProcessIdentity
from core.files.urls import resolve_files_route_segment
from core.logging import get_logger

logger = get_logger(__name__)
_BATCH = 500


async def backfill_rag_scope_stamps() -> int:
    settings = get_crm_settings()
    async with open_di(
        CrmDi,
        settings=settings,
        identity=ProcessIdentity(
            service_name="crm",
            files_route_segment=resolve_files_route_segment("crm"),
        ),
        database="crm_url",
    ) as di:
        reindexed = 0
        after: str | None = None
        while True:
            batch = await CRMEntity.list_scope_stamped_batch_by_entity_id_asc(
                after_entity_id=after, limit=_BATCH
            )
            if not batch:
                break
            for entity in batch:
                await index_crm_entity(di.crm_rag_provider, entity, replace=True)
                reindexed += 1
            after = batch[-1].entity_id
            logger.info(
                "crm.rag_scope_stamps_backfill.batch",
                batch=len(batch),
                reindexed=reindexed,
                after_entity_id=after,
            )
            if len(batch) < _BATCH:
                break
        logger.info("crm.rag_scope_stamps_backfill.complete", reindexed=reindexed)
        return reindexed


def main() -> int:
    reindexed = asyncio.run(backfill_rag_scope_stamps())
    _ = sys.stdout.write(f"reindexed={reindexed}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
