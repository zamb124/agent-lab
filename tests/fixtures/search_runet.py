"""Idempotent runet platform index seed for search integration tests."""

from apps.search.config import get_search_settings
from apps.search.di import SearchDi
from apps.search.services.crawl.bootstrap_service import (
    RUNET_SEARCH_INDEX_ID,
    ensure_runet_platform_seeded,
)
from core.context import reset_context, set_context
from core.di import open_di
from core.di.kit import ProcessIdentity
from core.files.urls import resolve_files_route_segment
from core.identity.system_bootstrap import build_system_admin_job_context
from core.models.identity_models import SYSTEM_COMPANY_ID


async def ensure_runet_platform_index_seeded() -> None:
    async with open_di(
        SearchDi,
        settings=get_search_settings(),
        identity=ProcessIdentity(
            service_name="search",
            files_route_segment=resolve_files_route_segment("search"),
        ),
        database="search_url",
    ) as di:
        await ensure_runet_platform_seeded()
        # В тестовой БД до первого запроса нет тика краулера. Применяем ту же
        # регистрацию пространства через RAG, включая штатное назначение доступа.
        index = await di.search_index_service.get(RUNET_SEARCH_INDEX_ID, company_id=SYSTEM_COMPANY_ID)
        token = set_context(await build_system_admin_job_context(
            trace_id="search:seed", session_id="search:seed", channel="search",
        ))
        try:
            await di.crawl_orchestrator_service.ensure_rag_namespace(index)
        finally:
            reset_context(token)
