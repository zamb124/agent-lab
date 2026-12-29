"""
Единый конвейер обработки заметки: analyze (AI-извлечение) + apply (создание entities/relationships).

Заметка — единственный источник данных: текст берётся из note.description + attachment_ids.
Вызывается из воркера; статусы пишутся через ``patch_networkle_task_progress``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from apps.networkle.models.api import (
    AIAnalysisDraftApplyResult,
    AIAnalyzeRequest,
    AIAnalyzeResponse,
    NoteProcessingConfig,
    NoteProcessingResult,
)
from apps.networkle.services.attachment_service import attachment_records
from apps.networkle.services.entity_service import EntityService
from apps.networkle.services.file_text_reader import load_attachment_text
from apps.networkle.services.note_attachment_description import (
    strip_auto_merged_attachment_blocks_from_note_description,
)
from core.context import resolve_namespace_or_raise
from core.errors.boundary import PlatformConflictError
from core.files.reader.exceptions import StoredFileNotFound
from core.i18n.service import t

ProgressCb = Callable[[str, int, str], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class NoteAnalysisInput:
    text: str
    namespace: str
    skipped_attachments: int
    revision: str


class NoteProcessingService:
    def __init__(self, entity_service: EntityService) -> None:
        self._entity_service: EntityService = entity_service

    async def resolve_note_text(
        self,
        note_id: str,
        *,
        include_attachments: bool = True,
        attachment_chars_limit: int | None = None,
        progress_cb: ProgressCb | None = None,
        expected_revision: str | None = None,
    ) -> NoteAnalysisInput:
        """Собрать текст из пользовательского description + текстового содержимого вложений.

        Если явно задан порог и текст вложения длиннее attachment_chars_limit символов,
        он суммаризируется LLM перед добавлением в общий контекст.
        Пропускаем только недоступные ссылки. Ошибки чтения и извлечения не скрываем.
        Блоки, автоматически добавленные в description при чтении вложений,
        не являются пользовательским текстом заметки: источник содержимого
        вложений — note.attachment_ids.
        """
        note = await self._entity_service.get_entity(note_id)
        if note is None:
            raise ValueError(f"Note not found: {note_id}")

        revision = note.analysis_revision()
        if expected_revision is not None and revision != expected_revision:
            raise PlatformConflictError(t("networkle.note_view.analysis_source_changed"))
        description = strip_auto_merged_attachment_blocks_from_note_description(note.description or "")
        parts = [description] if description else []
        skipped = 0
        if include_attachments and note.attachment_ids:
            if progress_cb:
                await progress_cb("reading_attachments", 15, "Чтение вложений")
            files = await attachment_records(note.company_id, note.attachment_ids)
            for i, file_id in enumerate(note.attachment_ids):
                record = files.get(file_id)
                if record is None:
                    skipped += 1
                    continue
                filename = record.original_name
                try:
                    text = await load_attachment_text(record)
                except StoredFileNotFound:
                    skipped += 1
                    continue
                stripped = text.strip()
                if not stripped:
                    raise ValueError(
                        f"Attachment '{filename}' (file_id={file_id}) has no extractable text. Analysis without the full content of all attachments is not possible."
                    )
                if attachment_chars_limit is not None and len(stripped) > attachment_chars_limit:
                    if progress_cb:
                        await progress_cb("summarizing", 35, "Суммаризация вложений")
                    stripped = await self._entity_service.call_summarize_attachment(
                        stripped, filename
                    )
                    stripped = stripped.strip()
                    if not stripped:
                        raise ValueError(
                            f"Attachment summarization '{filename}' (file_id={file_id}) returned no text."
                        )
                parts.append(f"=== Вложение {i + 1}: {filename} ===\n{stripped}")

        combined = "\n\n---\n\n".join(parts)
        if not combined.strip():
            raise ValueError(t("networkle.note_view.analysis_no_source"))
        return NoteAnalysisInput(combined, resolve_namespace_or_raise(note.namespace), skipped, revision)

    async def analyze(
        self,
        note_id: str,
        config: NoteProcessingConfig,
        *,
        progress_cb: ProgressCb | None = None,
        expected_revision: str | None = None,
    ) -> AIAnalyzeResponse:
        """Шаг 1: AI-анализ текста заметки, сохранение черновика."""
        source = await self.resolve_note_text(
            note_id,
            include_attachments=config.include_attachments,
            expected_revision=expected_revision,
            attachment_chars_limit=config.attachment_chars_limit_per_file,
            progress_cb=progress_cb,
        )
        if progress_cb:
            await progress_cb("preparing", 50, "Подготовка анализа")

        req = AIAnalyzeRequest(
            text=source.text,
            extract_entity_types=config.extract_entity_types,
            extract_relationship_types=config.extract_relationship_types,
            mentioned_entity_ids=config.mentioned_entity_ids,
            namespace=source.namespace,
        )

        return await self._entity_service.analyze_text_with_ai(
            req,
            check_duplicates=config.check_duplicates,
            skipped_attachments=source.skipped_attachments,
            source_revision=source.revision,
            note_id=note_id,
            progress_cb=progress_cb,
        )

    async def apply(
        self,
        note_id: str,
        *,
        progress_cb: ProgressCb | None = None,
    ) -> AIAnalysisDraftApplyResult:
        """Шаг 2: применение черновика анализа (создание entities + relationships)."""
        result = await self._entity_service.apply_analysis_draft(note_id)
        all_entity_ids = result.created_entity_ids + result.updated_entity_ids

        note_voice_id = await self._entity_service.get_note_voice_entity_id(note_id)
        sync_entity_ids = list(all_entity_ids)
        if note_voice_id and note_voice_id not in sync_entity_ids:
            sync_entity_ids.append(note_voice_id)

        if progress_cb:
            await progress_cb("linking", 94, "Связывание упоминаний")
        await self._entity_service.sync_note_mentions_from_applied_entities(
            note_id, sync_entity_ids
        )
        await self._entity_service.enrich_note_description_with_mention_tokens(note_id)
        return result

    async def process(
        self,
        note_id: str,
        config: NoteProcessingConfig,
        *,
        progress_cb: ProgressCb | None = None,
        expected_revision: str | None = None,
    ) -> NoteProcessingResult:
        """Полный конвейер: analyze + apply."""
        analysis = await self.analyze(note_id, config, progress_cb=progress_cb, expected_revision=expected_revision)
        if progress_cb:
            extracted_count = len(analysis.entities)
            await progress_cb("applying", 88, f"Применение результатов ({extracted_count})")
        apply_result = await self.apply(note_id, progress_cb=progress_cb)
        return NoteProcessingResult(
            note_id=note_id,
            created_entity_ids=apply_result.created_entity_ids,
            updated_entity_ids=apply_result.updated_entity_ids,
            created_relationship_ids=apply_result.created_relationship_ids,
        )
