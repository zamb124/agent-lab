from __future__ import annotations

import pytest
from httpx2 import AsyncClient
from pydantic import BaseModel

from apps.frontend.di import FrontendDi
from apps.office.di import OfficeDi
from core.capabilities import CAPABILITY_LANGUAGES, CapabilityLanguage
from core.capabilities.document_operations import DocumentOperations
from core.di import require_di
from tests.capabilities.capability_language_helpers import tool_payloads
from tests.fixtures.service_processes import ServiceProcesses
from tests.fixtures.shared_setup import SharedFixture, SharedSetup
from tests.flows.fixtures.editor import EditorCode


class _ToolCatalog(BaseModel):
    company_id: str
    ids: dict[str, str]


@pytest.fixture
async def cross_language_tools(
    flows_client_http: AsyncClient, frontend_di: FrontendDi, unique_id: str,
    language: CapabilityLanguage, shared_setup: SharedSetup,
) -> tuple[EditorCode, dict[str, str]]:
    editor: EditorCode | None = None

    async def publish() -> str:
        nonlocal editor
        editor = await EditorCode.isolated(flows_client_http, frontend_di, language, unique_id=unique_id)
        catalog = _ToolCatalog(
            company_id=editor.principal.company_id, ids={lang: f"cap_{lang}_{unique_id}" for lang in CAPABILITY_LANGUAGES},
        )
        await editor.register_tools(tool_payloads(catalog.ids))
        return catalog.model_dump_json()

    raw = await shared_setup.catalog(SharedFixture.cross_language_tools, publish)
    catalog = _ToolCatalog.model_validate_json(raw)
    if editor is None:
        editor = await EditorCode.isolated(
            flows_client_http, frontend_di, language, unique_id=unique_id, company_id=catalog.company_id,
        )
    return editor, catalog.ids


@pytest.fixture
async def documents(service_processes: ServiceProcesses) -> DocumentOperations:
    return require_di(await service_processes.app("office"), OfficeDi).document_operations
