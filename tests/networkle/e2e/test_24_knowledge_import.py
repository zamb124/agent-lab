"""
E2E импорта базы знаний: реальный TaskIQ worker, S3/SeaweedFS, парсинг файлов, откат.

LLM мокируется только в сценарии mode=graph (mock_llm_redis), как в test_05_ai_analysis.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Awaitable, Callable
from io import BytesIO
from pathlib import Path
from typing import cast

import openpyxl
import pymupdf
import pytest
from docx import Document
from httpx2 import AsyncClient

from tests.fixtures.networkle_test_setup import ensure_entity_type_in_namespace
from tests.networkle.e2e._json_helpers import (
    analysis_output,
    http_json,
    json_object,
    object_dict,
    object_list,
    object_str,
    string_list,
)
from tests.networkle.knowledge_import_helpers import (
    combined_entity_blob,
    fetch_entity_texts,
    networkle_upload_bytes,
    rollback_task,
    wait_task_terminal,
)

MockLlmRedisFactory = Callable[[list[object]], Awaitable[None]]

pytestmark = [
    pytest.mark.real_taskiq,
    pytest.mark.timeout(120, func_only=True),
]


def _task_data(row: dict[str, object]) -> dict[str, object]:
    payload_raw = row.get("payload")
    if isinstance(payload_raw, dict):
        return object_dict(cast(object, payload_raw), field="payload")
    return {}


def _created_entity_ids(row: dict[str, object]) -> list[str]:
    return string_list(_task_data(row).get("created_entity_ids"))


async def _wait_task_row(
    networkle_client: AsyncClient,
    headers: dict[str, str],
    task_id: str,
) -> dict[str, object]:
    row = await wait_task_terminal(networkle_client, headers, task_id)
    return json_object(cast(object, row))


def _test_namespace(unique_id: str) -> str:
    return f"g_{unique_id}_{uuid.uuid4().hex[:8]}"


def _xlsx_bytes(marker: str) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws["A1"] = marker
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _docx_bytes(marker: str) -> bytes:
    doc = Document()
    _ = doc.add_paragraph(marker)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _pdf_bytes(tmp_path: Path, marker: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    _ = page.insert_text((72, 72), marker)
    out = tmp_path / "kn_e2e.pdf"
    doc.save(out)
    doc.close()
    return out.read_bytes()


async def _start_notes_import(
    networkle_client: AsyncClient,
    headers: dict[str, str],
    *,
    namespace: str,
    source_text: str | None = None,
    source_file_ids: list[str] | None = None,
    split_by_headings: bool = False,
    chunk_max_chars: int = 50_000,
) -> str:
    await _ensure_import_namespace(networkle_client, headers, namespace)

    body: dict[str, object] = {
        "namespace": namespace,
        "mode": "notes_only",
        "split_by_headings": split_by_headings,
        "chunk_max_chars": chunk_max_chars,
    }
    if source_text is not None:
        body["source_text"] = source_text
    if source_file_ids is not None:
        body["source_file_ids"] = source_file_ids
    response = await networkle_client.post(
        "/networkle/api/v1/tasks/knowledge-import",
        json=body,
        headers=headers,
    )
    if response.status_code != 202:
        raise AssertionError(f"start import: {response.status_code} {response.text}")
    payload = http_json(response)
    return object_str(payload.get("task_id"), field="task_id").strip()


async def _ensure_import_namespace(
    networkle_client: AsyncClient,
    headers: dict[str, str],
    namespace: str,
) -> None:
    """Минимальный шаблон: sales pack под -n10 материализует десятки типов + FGA >120s."""
    template_id = f"ki_tmpl_{namespace}"
    create_tpl = await networkle_client.post(
        "/networkle/api/v1/namespaces/templates",
        json={"template_id": template_id, "name": f"KI {namespace}"},
        headers=headers,
    )
    if create_tpl.status_code not in (201, 409):
        raise AssertionError(f"create template: {create_tpl.status_code} {create_tpl.text}")
    for type_id, type_name in (("note", "Note"), ("meeting", "Meeting"), ("task", "Task")):
        type_resp = await networkle_client.post(
            f"/networkle/api/v1/namespaces/templates/{template_id}/types",
            json={
                "type_id": type_id,
                "name": type_name,
                "required_fields": {},
                "optional_fields": {},
                "namespace_ids": [],
            },
            headers=headers,
        )
        if type_resp.status_code not in (201, 409):
            raise AssertionError(
                f"create template type {type_id}: {type_resp.status_code} {type_resp.text}"
            )
    create_ns = await networkle_client.post(
        "/networkle/api/v1/namespaces",
        json={"name": namespace, "template_id": template_id},
        headers=headers,
    )
    if create_ns.status_code not in (201, 409):
        raise AssertionError(f"create namespace: {create_ns.status_code} {create_ns.text}")
    for system_type in ("note", "meeting", "task"):
        _ = await ensure_entity_type_in_namespace(
            networkle_client,
            headers,
            system_type,
            system_type,
            namespace,
        )


async def _assert_blob_then_rollback(
    networkle_client: AsyncClient,
    headers: dict[str, str],
    *,
    task_id: str,
    must_contain: str,
) -> None:
    row = await _wait_task_row(networkle_client, headers, task_id)
    assert row.get("status") == "completed"
    ids = _created_entity_ids(row)
    assert len(ids) >= 1
    blob = combined_entity_blob(await fetch_entity_texts(networkle_client, headers, ids))
    assert must_contain in blob
    _ = await rollback_task(networkle_client, headers, task_id)
    final = await networkle_client.get(
        f"/networkle/api/v1/tasks/{task_id}",
        headers=headers,
    )
    assert final.status_code == 200
    assert http_json(final).get("status") == "rolled_back"
    for eid in ids:
        er = await networkle_client.get(f"/networkle/api/v1/entities/{eid}", headers=headers)
        assert er.status_code == 404, er.text


class TestKnowledgeImportE2E:
    @pytest.mark.asyncio
    async def test_notes_only_inline_text(
        self,
        networkle_client: AsyncClient,
        frontend_client: AsyncClient,
        networkle_worker: object,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        _ = networkle_worker
        ns = _test_namespace(unique_id)
        marker = f"KN_E2E_INLINE_{unique_id}"
        task_id = await _start_notes_import(
            networkle_client,
            auth_headers_system,
            namespace=ns,
            source_text=f"Заголовок\n\n{marker}\n",
        )
        await _assert_blob_then_rollback(
            networkle_client,
            auth_headers_system,
            task_id=task_id,
            must_contain=marker,
        )

    @pytest.mark.asyncio
    async def test_notes_only_markdown_file(
        self,
        networkle_client: AsyncClient,
        frontend_client: AsyncClient,
        networkle_worker: object,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        _ = networkle_worker
        ns = _test_namespace(unique_id)
        marker = f"KN_E2E_MD_{unique_id}"
        raw = f"# Раздел\n\n{marker}\n".encode("utf-8")
        fid = await networkle_upload_bytes(frontend_client, auth_headers_system, f"{unique_id}.md", raw)
        task_id = await _start_notes_import(
            networkle_client,
            auth_headers_system,
            namespace=ns,
            source_file_ids=[fid],
        )
        await _assert_blob_then_rollback(
            networkle_client,
            auth_headers_system,
            task_id=task_id,
            must_contain=marker,
        )

    @pytest.mark.asyncio
    async def test_notes_only_txt_file(
        self,
        networkle_client: AsyncClient,
        frontend_client: AsyncClient,
        networkle_worker: object,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        _ = networkle_worker
        ns = _test_namespace(unique_id)
        marker = f"KN_E2E_TXT_{unique_id}"
        raw = f"plain\n{marker}\n".encode("utf-8")
        fid = await networkle_upload_bytes(frontend_client, auth_headers_system, f"{unique_id}.txt", raw)
        task_id = await _start_notes_import(
            networkle_client,
            auth_headers_system,
            namespace=ns,
            source_file_ids=[fid],
        )
        await _assert_blob_then_rollback(
            networkle_client,
            auth_headers_system,
            task_id=task_id,
            must_contain=marker,
        )

    @pytest.mark.asyncio
    async def test_notes_only_csv_file(
        self,
        networkle_client: AsyncClient,
        frontend_client: AsyncClient,
        networkle_worker: object,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        _ = networkle_worker
        ns = _test_namespace(unique_id)
        marker = f"KN_E2E_CSV_{unique_id}"
        raw = f"col1,col2\n1,{marker}\n".encode("utf-8")
        fid = await networkle_upload_bytes(frontend_client, auth_headers_system, f"{unique_id}.csv", raw)
        task_id = await _start_notes_import(
            networkle_client,
            auth_headers_system,
            namespace=ns,
            source_file_ids=[fid],
        )
        await _assert_blob_then_rollback(
            networkle_client,
            auth_headers_system,
            task_id=task_id,
            must_contain=marker,
        )

    @pytest.mark.asyncio
    async def test_notes_only_xlsx_file(
        self,
        networkle_client: AsyncClient,
        frontend_client: AsyncClient,
        networkle_worker: object,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        _ = networkle_worker
        ns = _test_namespace(unique_id)
        marker = f"KN_E2E_XLSX_{unique_id}"
        raw = _xlsx_bytes(marker)
        fid = await networkle_upload_bytes(frontend_client, auth_headers_system, f"{unique_id}.xlsx", raw)
        task_id = await _start_notes_import(
            networkle_client,
            auth_headers_system,
            namespace=ns,
            source_file_ids=[fid],
        )
        await _assert_blob_then_rollback(
            networkle_client,
            auth_headers_system,
            task_id=task_id,
            must_contain=marker,
        )

    @pytest.mark.asyncio
    async def test_notes_only_docx_file(
        self,
        networkle_client: AsyncClient,
        frontend_client: AsyncClient,
        networkle_worker: object,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        _ = networkle_worker
        ns = _test_namespace(unique_id)
        marker = f"KN_E2E_DOCX_{unique_id}"
        raw = _docx_bytes(marker)
        fid = await networkle_upload_bytes(frontend_client, auth_headers_system, f"{unique_id}.docx", raw)
        task_id = await _start_notes_import(
            networkle_client,
            auth_headers_system,
            namespace=ns,
            source_file_ids=[fid],
        )
        await _assert_blob_then_rollback(
            networkle_client,
            auth_headers_system,
            task_id=task_id,
            must_contain=marker,
        )

    @pytest.mark.asyncio
    async def test_notes_only_pdf_file(
        self,
        networkle_client: AsyncClient,
        frontend_client: AsyncClient,
        networkle_worker: object,
        unique_id: str,
        auth_headers_system: dict[str, str],
        tmp_path: Path,
    ) -> None:
        _ = networkle_worker
        ns = _test_namespace(unique_id)
        marker = f"KN_E2E_PDF_{unique_id}"
        raw = _pdf_bytes(tmp_path, marker)
        fid = await networkle_upload_bytes(frontend_client, auth_headers_system, f"{unique_id}.pdf", raw)
        task_id = await _start_notes_import(
            networkle_client,
            auth_headers_system,
            namespace=ns,
            source_file_ids=[fid],
        )
        await _assert_blob_then_rollback(
            networkle_client,
            auth_headers_system,
            task_id=task_id,
            must_contain=marker,
        )

    @pytest.mark.asyncio
    async def test_notes_only_two_files_and_inline(
        self,
        networkle_client: AsyncClient,
        frontend_client: AsyncClient,
        networkle_worker: object,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        _ = networkle_worker
        ns = _test_namespace(unique_id)
        m1 = f"KN_E2E_M1_{unique_id}"
        m2 = f"KN_E2E_M2_{unique_id}"
        m0 = f"KN_E2E_M0_{unique_id}"
        f1 = await networkle_upload_bytes(
            frontend_client,
            auth_headers_system,
            f"a_{unique_id}.txt",
            f"file1\n{m1}\n".encode("utf-8"),
        )
        f2 = await networkle_upload_bytes(
            frontend_client,
            auth_headers_system,
            f"b_{unique_id}.txt",
            f"file2\n{m2}\n".encode("utf-8"),
        )
        task_id = await _start_notes_import(
            networkle_client,
            auth_headers_system,
            namespace=ns,
            source_text=f"inline\n{m0}\n",
            source_file_ids=[f1, f2],
        )
        row = await _wait_task_row(networkle_client, auth_headers_system, task_id)
        assert row.get("status") == "completed"
        ids = _created_entity_ids(row)
        blob = combined_entity_blob(await fetch_entity_texts(networkle_client, auth_headers_system, ids))
        assert m0 in blob and m1 in blob and m2 in blob
        _ = await rollback_task(networkle_client, auth_headers_system, task_id)

    @pytest.mark.asyncio
    async def test_notes_only_split_by_headings_two_notes(
        self,
        networkle_client: AsyncClient,
        frontend_client: AsyncClient,
        networkle_worker: object,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        _ = networkle_worker
        ns = _test_namespace(unique_id)
        a = f"KN_E2E_HA_{unique_id}"
        b = f"KN_E2E_HB_{unique_id}"
        text = f"# Part one\n\n{a}\n\n## Part two\n\n{b}\n"
        task_id = await _start_notes_import(
            networkle_client,
            auth_headers_system,
            namespace=ns,
            source_text=text,
            split_by_headings=True,
        )
        row = await _wait_task_row(networkle_client, auth_headers_system, task_id)
        assert _task_data(row).get("notes_created_count") == 2
        ids = _created_entity_ids(row)
        blob = combined_entity_blob(await fetch_entity_texts(networkle_client, auth_headers_system, ids))
        assert a in blob and b in blob
        _ = await rollback_task(networkle_client, auth_headers_system, task_id)

    @pytest.mark.asyncio
    async def test_review_list_and_complete_then_rollback(
        self,
        networkle_client: AsyncClient,
        frontend_client: AsyncClient,
        networkle_worker: object,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        _ = networkle_worker
        ns = _test_namespace(unique_id)
        marker = f"KN_E2E_REV_{unique_id}"
        task_id = await _start_notes_import(
            networkle_client,
            auth_headers_system,
            namespace=ns,
            source_text=f"text\n{marker}\n",
        )
        row = await _wait_task_row(networkle_client, auth_headers_system, task_id)
        assert row.get("status") == "completed"
        list_r = await networkle_client.get(
            f"/networkle/api/v1/tasks/{task_id}/created-entities",
            headers=auth_headers_system,
        )
        assert list_r.status_code == 200
        listed = http_json(list_r)
        assert listed.get("task_id") == task_id
        assert len(object_list(listed.get("entities"))) >= 1
        done = await networkle_client.post(
            f"/networkle/api/v1/tasks/{task_id}/review-complete",
            headers=auth_headers_system,
        )
        assert done.status_code == 200
        done_data = _task_data(http_json(done))
        assert done_data.get("review_completed_at") is not None
        _ = await rollback_task(networkle_client, auth_headers_system, task_id)

    @pytest.mark.asyncio
    async def test_graph_mode_single_chunk_mock_llm(
        self,
        networkle_client: AsyncClient,
        frontend_client: AsyncClient,
        networkle_worker: object,
        unique_id: str,
        auth_headers_system: dict[str, str],
        mock_llm_redis: MockLlmRedisFactory,
    ) -> None:
        _ = networkle_worker
        ns = _test_namespace(unique_id)
        chunk_marker = f"KN_E2E_GRAPH_CHUNK_{unique_id}"
        note_title = f"Заметка граф {unique_id}"
        task_name = f"Задача граф {unique_id}"
        payload: dict[str, object] = analysis_output(
            note={
                "entity_type": "note",
                "name": note_title,
                "description": f"Описание {chunk_marker}",
            },
            entities=[
                {
                    "entity_type": "task",
                    "name": task_name,
                    "description": "Задача из импорта графом",
                    "attributes": {"origin": "knowledge_import"},
                },
            ],
            relationships=[
                {
                    "source_type": "note",
                    "source_name": note_title,
                    "target_type": "task",
                    "target_name": task_name,
                    "relationship_type": "mentions",
                    "weight": 1.0,
                    "confidence": 0.9,
                },
            ],
        )
        await mock_llm_redis(
            [
                {"type": "text", "content": json.dumps(payload)},
                {"type": "text", "content": json.dumps(payload)},
            ]
        )
        await _ensure_import_namespace(networkle_client, auth_headers_system, ns)
        body: dict[str, object] = {
            "namespace": ns,
            "mode": "graph",
            "source_text": f"Текст для анализа. {chunk_marker}",
            "extract_entity_types": ["task"],
            "split_by_headings": False,
            "chunk_max_chars": 50_000,
        }
        response = await networkle_client.post(
            "/networkle/api/v1/tasks/knowledge-import",
            json=body,
            headers=auth_headers_system,
        )
        assert response.status_code == 202, response.text
        task_id = object_str(http_json(response).get("task_id"), field="task_id")
        row = await _wait_task_row(networkle_client, auth_headers_system, task_id)
        assert row.get("status") == "completed"
        task_data = _task_data(row)
        notes_created = task_data.get("notes_created_count")
        entities_created = task_data.get("entities_created_count")
        assert isinstance(notes_created, int) and notes_created >= 1
        assert isinstance(entities_created, int) and entities_created >= 1
        ids = _created_entity_ids(row)
        blob = combined_entity_blob(await fetch_entity_texts(networkle_client, auth_headers_system, ids))
        assert chunk_marker in blob
        assert task_name in blob
        _ = await rollback_task(networkle_client, auth_headers_system, task_id)

    @pytest.mark.asyncio
    async def test_graph_mode_meeting_stored_as_note_for_notes_ui(
        self,
        networkle_client: AsyncClient,
        frontend_client: AsyncClient,
        networkle_worker: object,
        unique_id: str,
        auth_headers_system: dict[str, str],
        mock_llm_redis: MockLlmRedisFactory,
    ) -> None:
        _ = networkle_worker
        ns = _test_namespace(unique_id)
        chunk_marker = f"KN_E2E_MEET_NOTE_{unique_id}"
        note_title = f"Заметка контейнер {unique_id}"
        meeting_name = f"Встреча E2E {unique_id}"
        payload: dict[str, object] = analysis_output(
            note={
                "entity_type": "note",
                "name": note_title,
                "description": f"Текст чанка {chunk_marker}",
            },
            entities=[
                {
                    "entity_type": "meeting",
                    "name": meeting_name,
                    "description": "Онлайн звонок",
                    "attributes": {"origin": "knowledge_import"},
                },
            ],
            relationships=[
                {
                    "source_type": "note",
                    "source_name": note_title,
                    "target_type": "meeting",
                    "target_name": meeting_name,
                    "relationship_type": "mentions",
                    "weight": 1.0,
                    "confidence": 0.9,
                },
            ],
        )
        await mock_llm_redis(
            [
                {"type": "text", "content": json.dumps(payload)},
                {"type": "text", "content": json.dumps(payload)},
            ]
        )
        await _ensure_import_namespace(networkle_client, auth_headers_system, ns)
        body: dict[str, object] = {
            "namespace": ns,
            "mode": "graph",
            "source_text": f"Контент импорта. {chunk_marker}",
            "extract_entity_types": ["meeting"],
            "split_by_headings": False,
            "chunk_max_chars": 50_000,
        }
        response = await networkle_client.post(
            "/networkle/api/v1/tasks/knowledge-import",
            json=body,
            headers=auth_headers_system,
        )
        assert response.status_code == 202, response.text
        task_id = object_str(http_json(response).get("task_id"), field="task_id")
        row = await _wait_task_row(networkle_client, auth_headers_system, task_id)
        assert row.get("status") == "completed"
        list_r = await networkle_client.post(
            "/networkle/api/v1/entities/query",
            json={
                "namespace": ns,
                "entity_type": "note",
                "limit": 50,
                "search_mode": "hybrid",
            },
            headers=auth_headers_system,
        )
        assert list_r.status_code == 200, list_r.text
        query_payload = http_json(list_r)
        items_raw = query_payload.get("items")
        items = object_list(items_raw if items_raw is not None else query_payload)
        assert any(
            object_dict(entity, field="entity").get("entity_type") == "note"
            and object_dict(entity, field="entity").get("entity_subtype") in ("meeting", None, "")
            for entity in items
        ), items
        _ = await rollback_task(networkle_client, auth_headers_system, task_id)
