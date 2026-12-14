"""Общие зависимости приложения Sandbox."""

from collections.abc import AsyncIterator
from typing import Annotated

from apps.sandbox.capability.services.registry import CapabilityRegistry
from apps.sandbox.services.code import CodeService
from apps.sandbox.services.pool import ProgramPool
from apps.sandbox.services.projects import ProjectService
from core.capabilities.lsp_session import LspSessionManager
from core.clients.files_client import FilesClient
from core.clients.service_client import ServiceClient
from core.config.models import SandboxExecConfig
from core.di import http_di, recipe, task_di
from core.di.platform import PlatformDi
from core.files.reader import FileReader
from core.files.service import FilesService
from core.text_transforms import TextTransformService


@recipe
async def configure_file_reader_asset_persist(
    files_service: FilesService,
) -> AsyncIterator[None]:
    """Nested persist (refs) для files.read page_summarizations / nested_mode."""
    FileReader.configure_asset_persist(files_service)
    yield


@recipe
async def configure_file_reader_text_transform(
    text_transform: TextTransformService,
) -> AsyncIterator[None]:
    """LLM-суммаризация страниц FileReader через TextTransformService процесса."""
    FileReader.configure_text_transform(text_transform)
    yield


@recipe
def files_client(service_client: ServiceClient) -> FilesClient:
    return FilesClient(service_client, service="office")


@recipe
async def lsp_manager() -> AsyncIterator[LspSessionManager]:
    manager = LspSessionManager()
    try:
        yield manager
    finally:
        await manager.aclose()


@recipe
async def program_pool(config: SandboxExecConfig) -> AsyncIterator[ProgramPool]:
    async with ProgramPool.open(config) as pool:
        yield pool


class SandboxDi(PlatformDi, recipes=(files_client, lsp_manager, program_pool)):
    code_service: CodeService
    lsp_manager: LspSessionManager
    capability_registry: CapabilityRegistry
    project_service: ProjectService


Di = Annotated[SandboxDi, http_di(SandboxDi), task_di(SandboxDi)]
