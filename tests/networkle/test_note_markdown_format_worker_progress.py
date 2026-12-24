"""Форматирование Markdown заметки: TextTransformService через MockLLM, OCC по description."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from apps.networkle.constants_graph import NOTE_ROOT_ENTITY_TYPE_ID
from apps.networkle.di import NetworkleDi
from apps.networkle.models.networkle_entity import NetworkleEntity
from apps.networkle.models.task import NetworkleTask
from apps.networkle.tasks.note_markdown_tasks import format_note_description_markdown_task
from core.clients.llm.runtime import setup_mock_responses
from core.files.checksum import compute_content_checksum_sha256
from core.utils.tokens import get_token_service

_COMPANY_ID = "system"


async def _seed_note(unique_id: str, description: str) -> NetworkleEntity:
    return await NetworkleEntity.create(
        NetworkleEntity(
            entity_id=f"note_md_{unique_id}",
            company_id=_COMPANY_ID,
            namespace=f"md_ns_{unique_id}",
            entity_type=NOTE_ROOT_ENTITY_TYPE_ID,
            name=f"Note {unique_id}",
            description=description,
            user_id="test_user",
            note_date=datetime(2026, 1, 9, tzinfo=UTC),
            attributes={},
        )
    )


@pytest.mark.asyncio
async def test_note_markdown_format_replaces_description_with_one_transform_call(
    networkle_worker_di: NetworkleDi,
    unique_id: str,
) -> None:
    full_text = "alpha\n\n" * 800
    note = await _seed_note(unique_id, full_text)
    _ = await networkle_worker_di.namespace_service.get_or_create(
        note.namespace, description="markdown format test"
    )

    task = await NetworkleTask.create(NetworkleTask(
        task_id=unique_id, task_type="note_markdown_format", user_id="test_user",
        company_id=_COMPANY_ID, namespace=note.namespace, payload={
            "note_id": note.entity_id, "source_text_sha256": compute_content_checksum_sha256(full_text.encode()),
        },
    ))
    # The worker is invoked in this process, without a remote Redis consumer.
    model = setup_mock_responses(response_queue=["# ok"])
    try:
        with patch.object(model, "chat", wraps=model.chat) as chat:
            result = await format_note_description_markdown_task(
                note.entity_id,
                _COMPANY_ID,
                note.namespace,
                get_token_service().create_token("test_user", company_id=_COMPANY_ID),
                "test_user",
                "ru",
                task_id=task.task_id, di=networkle_worker_di,
            )
            _ = chat.assert_awaited_once()
    finally:
        model.reset()

    assert result == {
        "status": "completed",
        "note_id": note.entity_id,
        "chunks_total": 1,
        "chunks_processed": 1,
    }
    stored = await NetworkleEntity.get(note.entity_id)
    assert stored is not None
    assert stored.description == "# ok"


@pytest.mark.asyncio
async def test_description_update_is_skipped_when_description_changed(unique_id: str) -> None:
    note = await _seed_note(unique_id, "hello")

    merged = await NetworkleEntity.update_description_if_current(
        note.entity_id,
        expected_description="hello, edited by the user meanwhile",
        description="# ok",
    )

    assert merged is None
    stored = await NetworkleEntity.get(note.entity_id)
    assert stored is not None
    assert stored.description == "hello"


@pytest.mark.asyncio
async def test_file_import_skips_edits_made_before_worker_start(
    networkle_worker_di: NetworkleDi, unique_id: str,
) -> None:
    note = await _seed_note(unique_id, "Текст, введённый до запуска обработки")
    _ = await networkle_worker_di.namespace_service.get_or_create(
        note.namespace, description="delayed formatting test"
    )
    task = await NetworkleTask.create(NetworkleTask(
        task_id=unique_id, task_type="note_markdown_format", user_id="test_user",
        company_id=_COMPANY_ID, namespace=note.namespace, payload={
            "note_id": note.entity_id, "source_text_sha256": compute_content_checksum_sha256(b"import"),
        },
    ))
    result = await format_note_description_markdown_task(
        note.entity_id, _COMPANY_ID, note.namespace,
        get_token_service().create_token("test_user", company_id=_COMPANY_ID),
        "test_user", "ru", task_id=task.task_id, di=networkle_worker_di,
    )
    assert result["status"] == "skipped_stale"
    stored = await NetworkleEntity.get(note.entity_id)
    assert stored is not None
    assert stored.description == note.description
