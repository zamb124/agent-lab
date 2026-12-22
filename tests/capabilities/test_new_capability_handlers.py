"""Новые capabilities: files.materialize_image_regions, files.fill_docx_template, sandbox.codegen.

Manifest parity + валидация handler'ов + e2e через реальный FilesService/S3.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from io import BytesIO

import pytest
from docx import Document
from fastapi import HTTPException
from pydantic import ValidationError

from core.capabilities import CapabilityManifest
from core.clients.service_client import ServiceClientError
from core.errors.boundary import PlatformNotFoundError
from core.files.create_spec import FileCreateSpec, FileSourceKind, FileSourceRef
from core.files.models import FileRecord
from core.files.registry import default_retention_for_source
from core.types import require_json_array, require_json_object
from tests.capabilities.requests_factory import (
    capability_request,
    codegen_request,
    python_codegen_responses,
)
from tests.core.files.corpus.manifest import POSITIVE
from tests.core.files.corpus.read_helpers import store_corpus_in_files_service
from tests.fixtures.s3 import require_s3_configured

_EMBEDDED_PDF = "pdf/embedded-images.pdf"
_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@contextmanager
def _invalid_arguments(*location: str | int) -> Iterator[None]:
    """The domain error must survive as the cause without exposing inputs over HTTP."""
    with pytest.raises(HTTPException) as rejected:
        yield
    error = rejected.value
    assert error.status_code == 422
    assert isinstance(error.__cause__, ValidationError)
    issues = error.__cause__.errors(include_input=False, include_url=False, include_context=False)
    assert error.detail == issues
    assert [issue["loc"] for issue in issues] == [location]


@pytest.mark.asyncio
async def test_manifest_exposes_new_capabilities(
    sdk_manifest: CapabilityManifest,
) -> None:
    by_name = {capability.name: capability for capability in sdk_manifest.capabilities}
    for name, namespace, method in (
        ("files.materialize_image_regions", "files", "materialize_image_regions"),
        ("files.fill_docx_template", "files", "fill_docx_template"),
        ("images.generate", "images", "generate"),
        ("images.edit", "images", "edit"),
        ("sandbox.codegen", "sandbox", "codegen"),
    ):
        assert name in by_name, name
        assert by_name[name].sdk_namespace == namespace
        assert by_name[name].sdk_method == method


@pytest.mark.asyncio
async def test_files_materialize_image_regions_rejects_non_array_sections(
    documents,
    system_user_id: str,
) -> None:
    with _invalid_arguments("sections"):
        _ = await documents.invoke(
            capability_request(
                "files.materialize_image_regions",
                {"sections": "oops"},
                user_id=system_user_id,
            )
        )


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_files_materialize_image_regions_crops_pdf_page(
    documents,
    frontend_di,
    system_user_id: str,
    unique_id: str,
) -> None:
    require_s3_configured()
    entry = next(e for e in POSITIVE if e.relative_path == _EMBEDDED_PDF)
    file_ref = await store_corpus_in_files_service(frontend_di, entry, unique_id=unique_id)
    assert file_ref.file_id is not None

    response = await documents.invoke(
        capability_request(
            "files.materialize_image_regions",
            {
                "sections": [
                    {
                        "title": "menu",
                        "items": [
                            {
                                "name": "dish",
                                "photo": {
                                    "file_id": file_ref.file_id,
                                    "page": 0,
                                    "x0": 0.1,
                                    "y0": 0.1,
                                    "x1": 0.8,
                                    "y1": 0.6,
                                },
                            }
                        ],
                    }
                ],
                "attachment_file_ids": [file_ref.file_id],
            },
            user_id=system_user_id,
        )
    )
    assert response.status == "ok"
    body = require_json_object(response.result, "materialize.result")
    sections = require_json_array(body["sections"], "sections")
    items = require_json_array(
        require_json_object(sections[0], "sections[0]")["items"], "items"
    )
    photo = require_json_object(
        require_json_object(items[0], "items[0]")["photo"], "photo"
    )
    crop_file_id = photo.get("file_id")
    assert isinstance(crop_file_id, str) and crop_file_id.strip()
    record = await FileRecord.get(crop_file_id)
    assert record and record.source_kind == "flow_session" and record.catalog_id
    assert record.metadata["cropped_from"] == file_ref.file_id


@pytest.mark.asyncio
async def test_images_generate_rejects_missing_prompt(
    documents,
    system_user_id: str,
) -> None:
    with _invalid_arguments("prompt"):
        _ = await documents.invoke(
            capability_request("images.generate", {}, user_id=system_user_id)
        )


@pytest.mark.asyncio
async def test_images_edit_rejects_empty_references(
    documents,
    system_user_id: str,
) -> None:
    with _invalid_arguments("references"):
        _ = await documents.invoke(
            capability_request(
                "images.edit",
                {"prompt": "crop it", "references": []},
                user_id=system_user_id,
            )
        )


@pytest.mark.asyncio
async def test_images_edit_rejects_reference_without_file_id(
    documents,
    system_user_id: str,
) -> None:
    with _invalid_arguments("references", 0, "file_id"):
        _ = await documents.invoke(
            capability_request(
                "images.edit",
                {"prompt": "crop it", "references": [{"page": 0}]},
                user_id=system_user_id,
            )
        )


@pytest.mark.asyncio
async def test_files_fill_docx_template_rejects_missing_file_id(
    documents,
    system_user_id: str,
) -> None:
    with _invalid_arguments("file_id"):
        _ = await documents.invoke(
            capability_request(
                "files.fill_docx_template",
                {"variables": {}, "output_original_name": "out.docx"},
                user_id=system_user_id,
            )
        )


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_files_fill_docx_template_e2e(
    documents,
    frontend_di,
    system_user_id: str,
    unique_id: str,
) -> None:
    require_s3_configured()
    buf = BytesIO()
    doc = Document()
    doc.add_paragraph("Hello {{ name }}")
    doc.save(buf)
    spec = FileCreateSpec.model_validate(
        {
            "source_kind": FileSourceKind.PLATFORM_AUXILIARY.value,
            "source_ref": FileSourceRef.model_validate({}).model_dump(),
            "retention": default_retention_for_source(FileSourceKind.PLATFORM_AUXILIARY),
        }
    )
    record = await frontend_di.files_service.create(
        spec,
        buf.getvalue(),
        original_name=f"tpl_{unique_id}.docx",
        content_type=_DOCX_MIME,
    )

    response = await documents.invoke(
        capability_request(
            "files.fill_docx_template",
            {
                "file_id": record.file_id,
                "variables": {"name": "World"},
                "output_original_name": f"filled_{unique_id}.docx",
                "strict": False,
            },
            user_id=system_user_id,
        )
    )
    assert response.status == "ok"
    file_item = require_json_object(response.result, "fill_docx.result")
    assert file_item["file_id"]
    assert file_item["original_name"] == f"filled_{unique_id}.docx"
    assert file_item["content_type"] == _DOCX_MIME


@pytest.mark.asyncio
async def test_sandbox_codegen_rejects_positional_args(
    sandbox_client,
    system_user_id: str,
) -> None:
    with pytest.raises(ServiceClientError) as rejected:
        _ = await sandbox_client.call(
            capability_request(
                "sandbox.codegen",
                {},
                user_id=system_user_id,
                args=["task"],
            )
        )
    assert rejected.value.status_code == 400
    assert rejected.value.http_detail() == "Only named capability arguments are supported"


@pytest.mark.asyncio
async def test_sandbox_codegen_validates_kwargs(
    sandbox_client,
    system_user_id: str,
) -> None:
    with pytest.raises(ServiceClientError) as rejected:
        _ = await sandbox_client.call(codegen_request(system_user_id, "print hi", attempts=0))
    assert rejected.value.status_code == 422
    assert rejected.value.http_detail() == [
        {"loc": ["max_iterations"], "type": "greater_than_equal", "msg": "Input should be greater than or equal to 1"}
    ]


@pytest.mark.asyncio
async def test_sandbox_codegen_denied_by_allowed_capabilities(
    sandbox_client,
    system_user_id: str,
) -> None:
    with pytest.raises(ServiceClientError) as rejected:
        _ = await sandbox_client.call(codegen_request(
            system_user_id, "print hi", attempts=1, allowed_capabilities=["files.read"],
        ))
    assert rejected.value.status_code == 403
    assert rejected.value.http_detail() == "Capability not allowed by execution token"


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_sandbox_codegen_executes_generated_python_in_runner(
    sandbox_client,
    mock_llm_redis,
    system_user_id: str,
) -> None:
    """Полный цикл: LLM генерирует код → реальный sandbox python исполняет."""
    await mock_llm_redis(python_codegen_responses('return {"echo": args["x"]}'))
    response = await sandbox_client.call(codegen_request(
        system_user_id, "echo x back", attempts=2, run_args={"x": 41},
    ))
    assert response.status == "ok"
    body = require_json_object(response.result, "codegen.result")
    assert body["success"] is True
    assert body["result"] == {"echo": 41}
    assert body["attempts"] == 1
    assert "async def run" in str(body["final_code"])


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_sandbox_codegen_retries_on_runner_failure(
    sandbox_client,
    mock_llm_redis,
    system_user_id: str,
) -> None:
    """Первая генерация падает в runner'е → feedback → вторая генерация успешна."""
    await mock_llm_redis(python_codegen_responses('raise RuntimeError("boom")', 'return {"ok": True}'))
    response = await sandbox_client.call(codegen_request(
        system_user_id, "return ok flag", attempts=3, run_args={},
    ))
    assert response.status == "ok"
    body = require_json_object(response.result, "codegen.result")
    assert body["success"] is True
    assert body["result"] == {"ok": True}
    assert body["attempts"] == 2
    trace = require_json_array(body["trace"], "codegen.trace")
    assert len(trace) == 2
    first = require_json_object(trace[0], "trace[0]")
    assert first["phase"] == "execute"
    assert "boom" in str(first["error"])


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_sandbox_codegen_fails_after_max_iterations(
    sandbox_client,
    mock_llm_redis,
    system_user_id: str,
) -> None:
    """Все итерации неуспешны → capability завершается ошибкой."""
    await mock_llm_redis(python_codegen_responses('raise RuntimeError("always fails")'))
    with pytest.raises(ServiceClientError) as rejected:
        _ = await sandbox_client.call(codegen_request(system_user_id, "never succeed", attempts=1))
    assert rejected.value.status_code == 400
    assert rejected.value.http_detail() == (
        "sandbox.codegen: max_iterations exhausted (attempts=1, language=python): always fails"
    )


@pytest.mark.asyncio
async def test_existing_crop_requires_authorized_source_before_returning_bytes(
    documents, system_user_id: str, unique_id: str,
) -> None:
    with pytest.raises(PlatformNotFoundError):
        _ = await documents.invoke(capability_request(
            "files.materialize_image_regions",
            {
                "sections": [{"items": [{"photo": {"file_id": unique_id, "already_cropped": True}}]}],
                "include_bytes_b64": True,
            },
            user_id=system_user_id,
        ))
