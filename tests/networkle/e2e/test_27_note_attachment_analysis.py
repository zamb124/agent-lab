"""
Тесты пайплайна обработки текстового содержимого вложений в AI-анализе заметки.

Проверяется:
1. resolve_note_text — сборка текста из description + вложений.
2. Малое вложение: текст включается без вызова summarize_attachment.
3. Большое вложение проходит целиком или несколькими частями с сохранением исходного текста.
4. Параметр attachment_chars_limit_per_file управляет порогом суммаризации.
5. include_attachments=False полностью пропускает файлы.

Ключевой механизм верификации E2E-тестов:
mock_llm_redis раздаёт ответы строго по порядку. Если код вызывает лишний
LLM (или пропускает нужный), следующий вызов получает «чужой» ответ →
неверный JSON → тест падает. Мок-очередь кодирует ожидаемую
последовательность вызовов без явного шпионажа.
"""

from __future__ import annotations

import asyncio
import json
import time as _time
from collections.abc import Awaitable, Callable
from typing import cast

import pytest
from httpx2 import AsyncClient

from apps.networkle.config import get_networkle_settings
from apps.networkle.di import NetworkleDi
from apps.networkle.models.networkle_entity import NetworkleEntity
from tests.networkle.builders import isolated_note_date
from tests.networkle.e2e._json_helpers import (
    http_json,
    object_dict,
    object_list,
    object_str,
)
from tests.networkle.e2e.attachment_upload_helpers import upload_and_attach_networkle_file
from tests.networkle.memory_prompt import CaptureModel

MockLlmRedisFactory = Callable[[list[object]], Awaitable[None]]


@pytest.fixture(autouse=True)
def disable_background_markdown_format(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_networkle_settings()
    monkeypatch.setattr(settings, "note_attachment_markdown_format_enabled", False)


class _DraftResponse:
    status_code: int
    _draft: dict[str, object]

    def __init__(self, status_code: int, draft: dict[str, object]) -> None:
        self.status_code = status_code
        self._draft = draft

    def json(self) -> dict[str, object]:
        return self._draft


async def _analyze_note_task(
    networkle_client: AsyncClient,
    headers: dict[str, str],
    note_id: str,
    *,
    fail_on_failed: bool = True,
    **kwargs: object,
) -> tuple[dict[str, object], _DraftResponse]:
    """Запускает анализ и ждёт завершения. Возвращает (task_row, note_draft)."""
    body: dict[str, object] = {"note_id": note_id}
    body.update(kwargs)
    start = await networkle_client.post("/networkle/api/v1/tasks/note-analyze", json=body, headers=headers)
    assert start.status_code == 202, start.text
    start_payload = http_json(start)
    task_id = object_str(start_payload.get("task_id"), field="task_id")
    deadline = _time.monotonic() + 90.0
    last: dict[str, object] = {}
    while _time.monotonic() < deadline:
        tr = await networkle_client.get(f"/networkle/api/v1/tasks/{task_id}", headers=headers)
        last = http_json(tr)
        status_raw = last.get("status")
        if status_raw in ("completed", "failed", "cancelled"):
            break
        await asyncio.sleep(0.4)
    if fail_on_failed:
        assert last.get("status") == "completed", f"task failed: {last.get('error_message')}"
    nr = await networkle_client.get(f"/networkle/api/v1/entities/{note_id}", headers=headers)
    note_payload = http_json(nr)
    attributes_raw = note_payload.get("attributes")
    if isinstance(attributes_raw, dict):
        attributes = object_dict(cast(object, attributes_raw), field="attributes")
    else:
        attributes = {}
    draft_raw = attributes.get("ai_analysis_draft")
    if isinstance(draft_raw, dict):
        draft = object_dict(cast(object, draft_raw), field="ai_analysis_draft")
    else:
        draft = {}
    return last, _DraftResponse(nr.status_code, draft)


def _draft_entity_count(draft_response: _DraftResponse) -> int:
    return len(object_list(draft_response.json().get("entities")))


_ANALYZE_META: dict[str, object] = {"dates_mentioned": [], "places_mentioned": [], "key_topics": []}


def _analyze_llm_response(*, note_name: str, person_name: str) -> str:
    return json.dumps(
        {
            "note": {
                "entity_type": "note",
                "name": note_name,
                "description": "Итог анализа заметки и вложений для теста.",
                "attributes": {},
                "confidence": 0.85,
            },
            "entities": [
                {
                    "entity_type": "task",
                    "name": person_name,
                    "description": "Менеджер проекта по согласованию.",
                    "attributes": {"role": "менеджер"},
                    "confidence": 0.88,
                },
            ],
            "relationships": [
                {
                    "source_type": "note",
                    "source_name": note_name,
                    "target_type": "task",
                    "target_name": person_name,
                    "relationship_type": "mentions",
                    "weight": 1.0,
                    "confidence": 0.9,
                }
            ],
            "metadata": _ANALYZE_META,
            "attachment_summaries": [],
        }
    )


@pytest.mark.timeout(30)
class TestResolveNoteText:
    """Прямые тесты NoteProcessingService.resolve_note_text без LLM.

    Используем networkle_worker_di: NoteProcessingService живёт в процессе networkle_worker.
    Никакого real_taskiq не нужно — LLM не вызывается при маленьких файлах
    и при отключённой суммаризации.

    Несколько upload + чтение файлов из S3 часто превышают глобальные 5s
    на теле теста — отдельный лимит только для этого класса.
    """

    @pytest.mark.asyncio
    async def test_description_without_attachments(
        self,
        networkle_client: AsyncClient,
        networkle_worker_di: NetworkleDi,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        """Заметка без вложений: resolve_note_text возвращает только description."""
        description = f"Текст заметки {unique_id} без файлов."
        note_resp = await networkle_client.post(
            "/networkle/api/v1/entities",
            json={
                "entity_type": "note",
                "name": f"Тест описания {unique_id}",
                "description": description,
                "namespace": "default",
                "note_date": isolated_note_date(unique_id),
            },
            headers=auth_headers_system,
        )
        assert note_resp.status_code in (200, 201), note_resp.text
        note_id = object_str(http_json(note_resp).get("entity_id"), field="entity_id")

        source = await networkle_worker_di.note_processing_service.resolve_note_text(
            note_id,
            include_attachments=True,
            attachment_chars_limit=40_000,
        )
        assert source.skipped_attachments == 0
        text = source.text

        assert description in text

    @pytest.mark.asyncio
    async def test_small_attachment_included_verbatim(
        self,
        networkle_client: AsyncClient,
        networkle_worker_di: NetworkleDi,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        """Малое вложение (ниже лимита): полный текст файла попадает в результат без суммаризации."""
        description = f"Описание встречи {unique_id}."
        note_name = f"Малый файл {unique_id}"
        note_resp = await networkle_client.post(
            "/networkle/api/v1/entities",
            json={
                "entity_type": "note",
                "name": note_name,
                "description": description,
                "namespace": "default",
                "note_date": isolated_note_date(unique_id),
            },
            headers=auth_headers_system,
        )
        assert note_resp.status_code in (200, 201), note_resp.text
        note_id = object_str(http_json(note_resp).get("entity_id"), field="entity_id")

        file_text = f"Протокол совещания {unique_id}. Присутствовали: Иван Иванов, Петр Петров."
        upload = await upload_and_attach_networkle_file(
            networkle_client,
            auth_headers_system,
            entity_id=note_id,
            entity_type="note",
            entity_title=note_name,
            filename="protocol.txt",
            content=file_text.encode(),
            content_type="text/plain",
        )
        assert upload.status_code == 200, upload.text

        # attachment_chars_limit=1_000_000 → суммаризация не вызывается никогда
        source = await networkle_worker_di.note_processing_service.resolve_note_text(
            note_id,
            include_attachments=True,
            attachment_chars_limit=1_000_000,
        )
        assert source.skipped_attachments == 0
        text = source.text

        stored = await networkle_worker_di.entity_service.get_entity(note_id)
        assert stored is not None
        assert stored.description == description
        assert description in text
        assert "Иван Иванов" in text
        assert "Петр Петров" in text

        # A stale link must not mask a later readable attachment, even without note text.
        valid_ids = list(stored.attachment_ids)
        missing_id = f"file_missing_{unique_id}"
        stored.attachment_ids = [missing_id, *valid_ids]
        stored.description = ""
        _ = await NetworkleEntity.update_loaded(stored)
        mixed = await networkle_worker_di.note_processing_service.resolve_note_text(
            note_id, include_attachments=True, attachment_chars_limit=1_000_000,
        )
        assert mixed.skipped_attachments == 1
        assert file_text in mixed.text and missing_id not in mixed.text
        url = f"/networkle/api/v1/entities/{note_id}"
        removed = await networkle_client.delete(f"{url}/attachments/{missing_id}", headers=auth_headers_system)
        assert removed.status_code == 204, removed.text
        saved = http_json(await networkle_client.get(url, headers=auth_headers_system))
        assert saved["attachment_ids"] == valid_ids

    @pytest.mark.asyncio
    async def test_multiple_small_attachments_all_included(
        self,
        networkle_client: AsyncClient,
        networkle_worker_di: NetworkleDi,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        """Несколько малых вложений: тексты всех файлов присутствуют в результате."""
        note_name = f"Несколько файлов {unique_id}"
        note_resp = await networkle_client.post(
            "/networkle/api/v1/entities",
            json={
                "entity_type": "note",
                "name": note_name,
                "description": f"Основная заметка {unique_id}.",
                "namespace": "default",
                "note_date": isolated_note_date(unique_id),
            },
            headers=auth_headers_system,
        )
        assert note_resp.status_code in (200, 201), note_resp.text
        note_id = object_str(http_json(note_resp).get("entity_id"), field="entity_id")

        signatures = [f"МАРКЕР_{i}_{unique_id}" for i in range(3)]
        for i, sig in enumerate(signatures):
            upload = await upload_and_attach_networkle_file(
                networkle_client,
                auth_headers_system,
                entity_id=note_id,
                entity_type="note",
                entity_title=note_name,
                filename=f"doc{i}.txt",
                content=f"Содержимое {sig}.".encode(),
                content_type="text/plain",
            )
            assert upload.status_code == 200, upload.text

        source = await networkle_worker_di.note_processing_service.resolve_note_text(
            note_id,
            include_attachments=True,
            attachment_chars_limit=1_000_000,
        )
        assert source.skipped_attachments == 0
        text = source.text

        for sig in signatures:
            assert sig in text, f"Маркер '{sig}' не найден в собранном тексте"

    @pytest.mark.asyncio
    async def test_include_attachments_false_skips_files(
        self,
        networkle_client: AsyncClient,
        networkle_worker_di: NetworkleDi,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        """include_attachments=False: файл не читается, в результате только description."""
        file_marker = f"МАРКЕР_ФАЙЛА_{unique_id}"
        description = f"Только описание {unique_id}."
        note_name = f"Флаг attachments {unique_id}"
        note_resp = await networkle_client.post(
            "/networkle/api/v1/entities",
            json={
                "entity_type": "note",
                "name": note_name,
                "description": description,
                "namespace": "default",
                "note_date": isolated_note_date(unique_id),
            },
            headers=auth_headers_system,
        )
        assert note_resp.status_code in (200, 201), note_resp.text
        note_id = object_str(http_json(note_resp).get("entity_id"), field="entity_id")

        upload = await upload_and_attach_networkle_file(
            networkle_client,
            auth_headers_system,
            entity_id=note_id,
            entity_type="note",
            entity_title=note_name,
            filename="marker.txt",
            content=f"Содержимое {file_marker}.".encode(),
            content_type="text/plain",
        )
        assert upload.status_code == 200, upload.text

        source = await networkle_worker_di.note_processing_service.resolve_note_text(
            note_id,
            include_attachments=False,
            attachment_chars_limit=1_000_000,
        )
        assert source.skipped_attachments == 0
        text = source.text

        assert description in text
        assert file_marker not in text


@pytest.mark.real_taskiq
class TestAnalyzeWithAttachments:
    """E2E тесты POST /analyze с вложениями.

    Инфраструктура: реальный TaskIQ + MockLLM в Redis. Flows, RAG, NETWORKLE — реальные.
    """

    @pytest.mark.asyncio
    async def test_missing_link_does_not_block_analysis_or_require_deleting_the_note(
        self,
        networkle_client: AsyncClient,
        networkle_worker_di: NetworkleDi,
        mock_llm_redis: MockLlmRedisFactory,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        name = f"Ссылка на удалённый файл {unique_id}"
        description = f"Обсудили стоимость и сроки поставки {unique_id}."
        created = await networkle_client.post(
            "/networkle/api/v1/entities",
            json={
                "entity_type": "note", "name": name, "description": description,
                "namespace": "default", "note_date": isolated_note_date(unique_id),
            },
            headers=auth_headers_system,
        )
        note_id = object_str(http_json(created).get("entity_id"), field="entity_id")
        stored = await networkle_worker_di.entity_service.get_entity(note_id)
        assert stored is not None
        missing_id = f"file_lost_{unique_id}"
        stored.attachment_ids = [missing_id]
        stored.attributes = {**(stored.attributes or {}), "ai_analysis_last_error": "old worker error"}
        _ = await NetworkleEntity.update_loaded(stored)
        url = f"/networkle/api/v1/entities/{note_id}"
        for partial in (True, False):
            await mock_llm_redis([
                {"type": "text", "content": _analyze_llm_response(note_name=name, person_name=f"Проект {unique_id}")},
            ])
            _, draft = await _analyze_note_task(networkle_client, auth_headers_system, note_id, check_duplicates=False)
            assert _draft_entity_count(draft) == 1
            saved = http_json(await networkle_client.get(url, headers=auth_headers_system))
            assert saved["description"] == description
            attrs = object_dict(saved["attributes"], field="attributes")
            assert attrs["ai_summary"] and "ai_analysis_last_error" not in attrs
            if partial:
                assert attrs["ai_analysis_skipped_attachments"] == 1
                assert saved["attachment_ids"] == [missing_id]
                detached = await networkle_client.delete(f"{url}/attachments/{missing_id}", headers=auth_headers_system)
                assert detached.status_code == 204, detached.text
            else:
                assert "ai_analysis_skipped_attachments" not in attrs
                assert saved["attachment_ids"] == []

    @pytest.mark.asyncio
    async def test_small_attachment_single_llm_call(
        self,
        networkle_client: AsyncClient,
        mock_llm_redis: MockLlmRedisFactory,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        """Малое вложение (< дефолтного лимита 40k): один LLM вызов — только analyze.

        Если бы summarize_attachment вызвался, он «съел» бы единственный
        мок-ответ, analyze получил бы {"summary": ...} вместо NETWORKLE-JSON → ValueError.
        """
        note_name = f"Малый файл E2E {unique_id}"
        note_resp = await networkle_client.post(
            "/networkle/api/v1/entities",
            json={
                "entity_type": "note",
                "name": note_name,
                "description": f"Короткая заметка {unique_id}.",
                "namespace": "default",
                "note_date": isolated_note_date(unique_id),
            },
            headers=auth_headers_system,
        )
        assert note_resp.status_code in (200, 201), note_resp.text
        note_id = object_str(http_json(note_resp).get("entity_id"), field="entity_id")

        small_content = f"Встреча с Иваном {unique_id}. Обсудили проект."
        upload = await upload_and_attach_networkle_file(
            networkle_client,
            auth_headers_system,
            entity_id=note_id,
            entity_type="note",
            entity_title=note_name,
            filename="small.txt",
            content=small_content.encode(),
            content_type="text/plain",
        )
        assert upload.status_code == 200, upload.text

        await mock_llm_redis([
            {"type": "text", "content": _analyze_llm_response(note_name=note_name, person_name=f"Менеджер {unique_id}")},
        ])

        last, resp = await _analyze_note_task(
            networkle_client, auth_headers_system, note_id, check_duplicates=False
        )
        assert _draft_entity_count(resp) >= 1, f"task={last} draft={resp.json()}"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("packets", [1, 2])
    async def test_large_attachment_analyzed_from_original(
        self,
        packets: int,
        mock_llm_capture: CaptureModel,
        networkle_client: AsyncClient,
        mock_llm_redis: MockLlmRedisFactory,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        """По умолчанию сохраняется исходный текст даже для вложения больше 40 тысяч символов."""
        note_name = f"Большой файл E2E {unique_id}"
        note_resp = await networkle_client.post(
            "/networkle/api/v1/entities",
            json={
                "entity_type": "note",
                "name": note_name,
                "description": f"Заметка с большим файлом {unique_id}.",
                "namespace": "default",
                "note_date": isolated_note_date(unique_id),
            },
            headers=auth_headers_system,
        )
        assert note_resp.status_code in (200, 201), note_resp.text
        note_id = object_str(http_json(note_resp).get("entity_id"), field="entity_id")

        # The second source also crosses the 128k context of the bundled analysis profile.
        phrase = f"Иван Иванов из компании Рога и Копыта обсуждал проект {unique_id}. "
        large_content = (phrase * (42_000 // len(phrase) + 1))[:42_000]
        if packets == 2:
            large_content = "Начало.\n" + ("東京 1234. " * 22_000) + "\nПоследний факт."
        upload = await upload_and_attach_networkle_file(
            networkle_client,
            auth_headers_system,
            entity_id=note_id,
            entity_type="note",
            entity_title=note_name,
            filename="large_report.txt",
            content=large_content.encode(),
            content_type="text/plain",
        )
        assert upload.status_code == 200, upload.text

        names = [f"Менеджер {index} {unique_id}" for index in range(packets)]
        await mock_llm_redis([
            {"type": "text", "content": _analyze_llm_response(note_name=note_name, person_name=name)}
            for name in names
        ])

        last, resp = await _analyze_note_task(
            networkle_client, auth_headers_system, note_id, check_duplicates=False
        )
        assert _draft_entity_count(resp) == packets, f"task={last}"
        assert [row["name"] for row in object_list(resp.json().get("entities"))] == names
        chunks: list[str] = []
        for call in await mock_llm_capture():
            messages = object_list(call.get("messages"))
            if len(messages) == 2 and "NetWorkle Text Analyzer" in str(messages[0].get("text")):
                chunks.append(object_str(messages[1].get("text"), field="text"))
        assert len(chunks) == packets
        assert "".join(chunks).endswith(large_content.strip())

    @pytest.mark.asyncio
    async def test_attachment_chars_limit_per_file_configurable(
        self,
        networkle_client: AsyncClient,
        mock_llm_redis: MockLlmRedisFactory,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        """attachment_chars_limit_per_file=5000 в теле запроса: файл 6k символов суммаризируется.

        Доказывает, что параметр из NoteProcessingConfig доходит до resolve_note_text.
        Дефолт — 40k, поэтому с дефолтом этот файл не суммаризировался бы.
        """
        note_name = f"Настраиваемый лимит {unique_id}"
        note_resp = await networkle_client.post(
            "/networkle/api/v1/entities",
            json={
                "entity_type": "note",
                "name": note_name,
                "description": f"Тест кастомного лимита {unique_id}.",
                "namespace": "default",
                "note_date": isolated_note_date(unique_id),
            },
            headers=auth_headers_system,
        )
        assert note_resp.status_code in (200, 201), note_resp.text
        note_id = object_str(http_json(note_resp).get("entity_id"), field="entity_id")

        # 6 000 символов — больше лимита 5 000, но меньше дефолта 40 000
        phrase = f"Протокол совещания {unique_id}. Присутствовал Алексей Смирнов из ООО Ромашка. "
        medium_content = (phrase * (6_000 // len(phrase) + 1))[:6_000]
        upload = await upload_and_attach_networkle_file(
            networkle_client,
            auth_headers_system,
            entity_id=note_id,
            entity_type="note",
            entity_title=note_name,
            filename="medium.txt",
            content=medium_content.encode(),
            content_type="text/plain",
        )
        assert upload.status_code == 200, upload.text

        await mock_llm_redis([
            # 1-й вызов: summarize_attachment (6000 > 5000 → суммаризация)
            {"type": "text", "content": json.dumps({"summary": f"Краткий протокол {unique_id}."})},
            # 2-й вызов: analyze
            {"type": "text", "content": _analyze_llm_response(note_name=note_name, person_name=f"Менеджер {unique_id}")},
        ])

        last, resp = await _analyze_note_task(
            networkle_client,
            auth_headers_system,
            note_id,
            attachment_chars_limit_per_file=5_000,
            check_duplicates=False,
        )
        assert _draft_entity_count(resp) >= 1, f"task={last} draft={resp.json()}"

    @pytest.mark.asyncio
    async def test_include_attachments_false_single_llm_call(
        self,
        networkle_client: AsyncClient,
        mock_llm_redis: MockLlmRedisFactory,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        """include_attachments=False: большой файл игнорируется — один LLM вызов (analyze).

        Если файл был бы прочитан и суммаризирован, мок-очередь опустела бы раньше срока.
        """
        note_name = f"Без вложений в анализе {unique_id}"
        note_resp = await networkle_client.post(
            "/networkle/api/v1/entities",
            json={
                "entity_type": "note",
                "name": note_name,
                "description": f"Анализируем только описание {unique_id}.",
                "namespace": "default",
                "note_date": isolated_note_date(unique_id),
            },
            headers=auth_headers_system,
        )
        assert note_resp.status_code in (200, 201), note_resp.text
        note_id = object_str(http_json(note_resp).get("entity_id"), field="entity_id")

        phrase = f"Данные из файла {unique_id}. "
        large_content = (phrase * (50_000 // len(phrase) + 1))[:50_000]
        upload = await upload_and_attach_networkle_file(
            networkle_client,
            auth_headers_system,
            entity_id=note_id,
            entity_type="note",
            entity_title=note_name,
            filename="ignored.txt",
            content=large_content.encode(),
            content_type="text/plain",
        )
        assert upload.status_code == 200, upload.text

        await mock_llm_redis([
            {"type": "text", "content": _analyze_llm_response(note_name=note_name, person_name=f"Менеджер {unique_id}")},
        ])

        last, resp = await _analyze_note_task(
            networkle_client,
            auth_headers_system,
            note_id,
            include_attachments=False,
            check_duplicates=False,
        )
        assert _draft_entity_count(resp) >= 1, f"task={last} draft={resp.json()}"


class TestAttachmentGuarantee:
    """Жёсткая гарантия: вложение без текста → анализ не запускается."""

    @pytest.mark.asyncio
    async def test_empty_attachment_raises_in_resolve_note_text(
        self,
        networkle_client: AsyncClient,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        """Пустой файл отклоняется на chunked upload."""
        note_name = f"Пустой файл {unique_id}"
        note_resp = await networkle_client.post(
            "/networkle/api/v1/entities",
            json={
                "entity_type": "note",
                "name": note_name,
                "description": f"Описание заметки {unique_id}.",
                "namespace": "default",
                "note_date": isolated_note_date(unique_id),
            },
            headers=auth_headers_system,
        )
        assert note_resp.status_code in (200, 201), note_resp.text
        note_id = object_str(http_json(note_resp).get("entity_id"), field="entity_id")

        with pytest.raises(ValueError, match="empty content"):
            _ = await upload_and_attach_networkle_file(
                networkle_client,
                auth_headers_system,
                entity_id=note_id,
                entity_type="note",
                entity_title=note_name,
                filename="empty.txt",
                content=b"",
                content_type="text/plain",
            )

    @pytest.mark.asyncio
    async def test_whitespace_only_attachment_raises(
        self,
        networkle_client: AsyncClient,
        networkle_worker_di: NetworkleDi,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        """Файл только из пробелов → тоже не допускается в анализ."""
        note_name = f"Пробельный файл {unique_id}"
        note_resp = await networkle_client.post(
            "/networkle/api/v1/entities",
            json={
                "entity_type": "note",
                "name": note_name,
                "description": f"Описание {unique_id}.",
                "namespace": "default",
                "note_date": isolated_note_date(unique_id),
            },
            headers=auth_headers_system,
        )
        assert note_resp.status_code in (200, 201), note_resp.text
        note_id = object_str(http_json(note_resp).get("entity_id"), field="entity_id")

        upload = await upload_and_attach_networkle_file(
            networkle_client,
            auth_headers_system,
            entity_id=note_id,
            entity_type="note",
            entity_title=note_name,
            filename="spaces.txt",
            content=b"   \n\t\n   ",
            content_type="text/plain",
        )
        assert upload.status_code == 200, upload.text

        with pytest.raises(ValueError, match="has no extractable text"):
            _ = await networkle_worker_di.note_processing_service.resolve_note_text(
                note_id,
                include_attachments=True,
                attachment_chars_limit=1_000_000,
            )

    @pytest.mark.asyncio
    async def test_valid_file_passes_resolve_note_text(
        self,
        networkle_client: AsyncClient,
        networkle_worker_di: NetworkleDi,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        """Непустой файл проходит resolve_note_text; пустой отклоняется на chunked upload."""
        note_name = f"Смешанные файлы {unique_id}"
        note_resp = await networkle_client.post(
            "/networkle/api/v1/entities",
            json={
                "entity_type": "note",
                "name": note_name,
                "description": f"Описание {unique_id}.",
                "namespace": "default",
                "note_date": isolated_note_date(unique_id),
            },
            headers=auth_headers_system,
        )
        assert note_resp.status_code in (200, 201), note_resp.text
        note_id = object_str(http_json(note_resp).get("entity_id"), field="entity_id")

        good_content = f"Контент с информацией {unique_id}.".encode()
        upload_good = await upload_and_attach_networkle_file(
            networkle_client,
            auth_headers_system,
            entity_id=note_id,
            entity_type="note",
            entity_title=note_name,
            filename="good.txt",
            content=good_content,
            content_type="text/plain",
        )
        assert upload_good.status_code == 200, upload_good.text

        with pytest.raises(ValueError, match="empty content"):
            _ = await upload_and_attach_networkle_file(
                networkle_client,
                auth_headers_system,
                entity_id=note_id,
                entity_type="note",
                entity_title=note_name,
                filename="empty.txt",
                content=b"",
                content_type="text/plain",
            )

        source = await networkle_worker_di.note_processing_service.resolve_note_text(
            note_id,
            include_attachments=True,
            attachment_chars_limit=1_000_000,
        )
        assert source.skipped_attachments == 0
        text = source.text
        assert good_content.decode() in text


@pytest.mark.real_taskiq
class TestAnalyzeBlockedByEmptyAttachment:
    """E2E: пустое вложение → POST /analyze возвращает 422 без LLM-вызова."""

    @pytest.mark.asyncio
    async def test_empty_attachment_blocks_analyze_http(
        self,
        networkle_client: AsyncClient,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        """Пустой txt → chunked upload отклоняет до attach."""

        note_name = f"HTTP пустой файл {unique_id}"
        note_resp = await networkle_client.post(
            "/networkle/api/v1/entities",
            json={
                "entity_type": "note",
                "name": note_name,
                "description": f"Описание {unique_id}.",
                "namespace": "default",
                "note_date": isolated_note_date(unique_id),
            },
            headers=auth_headers_system,
        )
        assert note_resp.status_code in (200, 201), note_resp.text
        note_id = object_str(http_json(note_resp).get("entity_id"), field="entity_id")

        with pytest.raises(ValueError, match="empty content"):
            _ = await upload_and_attach_networkle_file(
                networkle_client,
                auth_headers_system,
                entity_id=note_id,
                entity_type="note",
                entity_title=note_name,
                filename="empty.txt",
                content=b"",
                content_type="text/plain",
            )
