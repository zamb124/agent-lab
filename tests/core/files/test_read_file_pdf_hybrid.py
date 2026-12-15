"""read_file: vision только если текст единицы непригоден; иначе TEXT + figure."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest

from apps.flows.src.state import ExecutionState
from apps.flows.tools.files.files import read_file
from apps.frontend.di import FrontendDi
from core.clients.sandbox_client import SandboxClient
from core.clients.service_client import ServiceClient
from core.files.create_spec import FileCreateSpec, FileSourceKind, FileSourceRef
from core.files.file_ref import FileRef
from core.files.reader import ReadLane
from core.files.registry import default_retention_for_source
from core.types import require_json_array, require_json_object
from tests.core.files.corpus.manifest import POSITIVE
from tests.core.files.corpus.read_helpers import store_corpus_in_files_service
from tests.fixtures.s3 import require_s3_configured

_PEER_CLIENTS = (SandboxClient(ServiceClient()),)


_MOCK_VISION = "MOCK_VISION"
_TEXT_MARKER = "Hello PDF text marker"
_TEXT_AND_IMAGE_PDF = Path(__file__).parent / "fixtures" / "pdf_text_and_image.pdf"


def _state_with(file_ref: FileRef) -> ExecutionState:
    return ExecutionState(
        task_id="pdf_hybrid_task",
        context_id="pdf_hybrid_ctx",
        user_id="test_user",
        session_id="pdf_hybrid_flow:pdf_hybrid_ctx",
        files=[file_ref],
    )


@pytest.mark.asyncio
@pytest.mark.timeout(300)
@pytest.mark.usefixtures("file_reader_billing_service")
async def test_read_file_pdf_scanned_table_uses_hybrid_ocr(
    frontend_di: FrontendDi,
    unique_id: str,
    mock_llm_redis: Callable[[list[dict[str, str]]], Awaitable[None]],
) -> None:
    require_s3_configured()
    entry = next(e for e in POSITIVE if e.relative_path == "pdf/single_table.pdf")
    await mock_llm_redis([{"type": "text", "content": _MOCK_VISION}] * 4)
    file_ref = await store_corpus_in_files_service(frontend_di, entry, unique_id=unique_id)
    state = _state_with(file_ref)

    payload = require_json_object(
        await read_file.with_dependencies(_PEER_CLIENTS).run(
            {"names": [file_ref.original_name], "image_mode": "ocr"}, state
        ),
        "read_file.single_table",
    )
    files = require_json_array(payload["files"], "read_file.single_table.files")
    file_result = require_json_object(files[0], "read_file.single_table.files[0]")
    assert file_result["success"] is True
    assert file_result["read_lane"] == ReadLane.HYBRID.value
    results = require_json_array(file_result["results"], "read_file.single_table.results")
    merged = require_json_object(results[0], "read_file.single_table.results[0]")["result"]
    assert isinstance(merged, str)
    assert _MOCK_VISION in merged


@pytest.mark.asyncio
@pytest.mark.timeout(300)
@pytest.mark.usefixtures("file_reader_billing_service")
async def test_read_file_pdf_text_only_stays_text_lane(
    frontend_di: FrontendDi,
    unique_id: str,
    mock_llm_redis: Callable[[list[dict[str, str]]], Awaitable[None]],
) -> None:
    require_s3_configured()
    await mock_llm_redis([])
    entry = next(e for e in POSITIVE if e.relative_path == "pdf/DA-1p.pdf")
    file_ref = await store_corpus_in_files_service(frontend_di, entry, unique_id=unique_id)
    state = _state_with(file_ref)

    payload = require_json_object(
        await read_file.with_dependencies(_PEER_CLIENTS).run(
            {"names": [file_ref.original_name], "image_mode": "ocr"}, state
        ),
        "read_file.da_1p",
    )
    files = require_json_array(payload["files"], "read_file.da_1p.files")
    file_result = require_json_object(files[0], "read_file.da_1p.files[0]")
    assert file_result["success"] is True
    assert file_result["read_lane"] == ReadLane.TEXT.value
    results = require_json_array(file_result["results"], "read_file.da_1p.results")
    merged = "\n".join(
        str(require_json_object(item, "read_file.da_1p.result_item")["result"]) for item in results
    )
    assert len(merged.strip()) > 0
    assert _MOCK_VISION not in merged


@pytest.mark.asyncio
@pytest.mark.timeout(300)
@pytest.mark.usefixtures("file_reader_billing_service")
async def test_read_file_pdf_text_and_embedded_image_merged(
    frontend_di: FrontendDi,
    unique_id: str,
    mock_llm_redis: Callable[[list[dict[str, str]]], Awaitable[None]],
) -> None:
    require_s3_configured()
    spec = FileCreateSpec.model_validate(
        {
            "source_kind": FileSourceKind.PLATFORM_AUXILIARY.value,
            "source_ref": FileSourceRef.model_validate({}).model_dump(),
            "retention": default_retention_for_source(FileSourceKind.PLATFORM_AUXILIARY),
        }
    )
    record = await frontend_di.files_service.create(
        spec,
        _TEXT_AND_IMAGE_PDF.read_bytes(),
        original_name=unique_id + "-" + _TEXT_AND_IMAGE_PDF.name,
        content_type="application/pdf",
    )
    file_ref = FileRef.model_validate(record)
    await mock_llm_redis([{"type": "text", "content": _MOCK_VISION}] * 8)
    state = _state_with(file_ref)

    payload = require_json_object(
        await read_file.with_dependencies(_PEER_CLIENTS).run(
            {"names": [file_ref.original_name], "image_mode": "ocr"}, state
        ),
        "read_file.text_and_image",
    )
    files = require_json_array(payload["files"], "read_file.text_and_image.files")
    file_result = require_json_object(files[0], "read_file.text_and_image.files[0]")
    assert file_result["success"] is True
    assert file_result["read_lane"] == ReadLane.HYBRID.value
    results = require_json_array(file_result["results"], "read_file.text_and_image.results")
    merged = str(require_json_object(results[0], "read_file.text_and_image.results[0]")["result"])
    assert _TEXT_MARKER in merged
    assert _MOCK_VISION in merged
    assert "[image 1]" in merged
