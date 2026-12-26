"""Live, isolated inputs for the full MegaFlow graph."""

from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest_asyncio
from httpx2 import AsyncClient

from core.clients.networkle_models import NetworkleMemoryImportArgs
from tests.fixtures.llm_runtime import SeedMockLLM
from tests.fixtures.sandbox import sandbox_capability_url
from tests.megaflow.compiler import (
    CoverageInventory,
    Invocation,
    compile_invocations,
    mock_response_count,
)
from tests.megaflow.matrix import fetch_live_inventory
from tests.networkle.memory_test_helpers import ensure_memory_namespace, upload_evidence
from tests.office.access_helpers import create_private_catalog


@pytest_asyncio.fixture
async def megaflow_inventory(
    sandbox_services: dict[str, str],
    networkle_client_http: AsyncClient,
    office_client_http: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> CoverageInventory:
    live = await fetch_live_inventory(sandbox_services)
    namespace = f"mega-memory-{unique_id}"
    await ensure_memory_namespace(networkle_client_http, auth_headers_system, namespace)
    catalog = await create_private_catalog(office_client_http, auth_headers_system, unique_id, title_prefix="mega")
    selection = await upload_evidence(
        office_client_http, auth_headers_system, catalog, f"source-{unique_id}", "MegaFlow sample document",
    )
    # Preview only. Confirmation requires a separate, explicit decision.
    memory = NetworkleMemoryImportArgs.model_validate({"namespace": namespace, "selections": [selection]})
    return compile_invocations(
        live.manifest.capabilities, manifest_url=sandbox_capability_url(sandbox_services, "manifest"), memory=memory,
    )


@pytest_asyncio.fixture
async def seed_megaflow_llm(
    mock_llm_redis: SeedMockLLM,
    office_client_http: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> Callable[[list[Invocation], int], Awaitable[None]]:
    from tests.office.helpers import upload_office_file_bytes

    image = await upload_office_file_bytes(
        office_client_http, auth_headers_system,
        filename=f"megaflow-{unique_id}.png",
        content=(Path(__file__).parents[1] / "flows" / "image_text.png").read_bytes(),
        content_type="image/png",
    )
    file_id = image["file_id"]
    assert isinstance(file_id, str) and file_id.startswith("file_")

    async def seed(calls: list[Invocation], size: int) -> None:
        # Sessions interleave in one test-scoped FIFO. The same non-empty
        # text works for text transforms and references a real PNG for images.
        count = mock_response_count(calls, size)
        await mock_llm_redis([{"type": "text", "content": f"Image stored: {file_id}"} for _ in range(count)])

    return seed
