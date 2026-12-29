"""
Текст заметки: вставка извлечённого содержимого вложений в description.

Формат блоков совместим с resolve_note_text в note_processing_service (заголовок === ... ===).
"""

from __future__ import annotations

NOTE_ATTACHMENT_TEXT_MAX_CHARS = 100_000


def truncate_attachment_text_for_note(text: str) -> str:
    t = text.strip()
    if len(t) <= NOTE_ATTACHMENT_TEXT_MAX_CHARS:
        return t
    return t[:NOTE_ATTACHMENT_TEXT_MAX_CHARS] + "\n\n[truncated]"


def strip_auto_merged_attachment_blocks_from_note_description(description: str) -> str:
    """Убирает блоки ``=== filename ===`` и следующее за ними тело, добавленные merge_attachment_extracted_into_description.

    Разделитель между сегментами — двойной перевод строки, ``---``, снова двойной перевод строки.
    Сегменты после первого, у которых первая строка вида ``=== ... ===``, отбрасываются.
    Остальные сегменты (продолжение текста пользователя после разделителя) сохраняются.
    """
    if not description or not str(description).strip():
        return ""
    parts = str(description).split("\n\n---\n\n")
    if len(parts) <= 1:
        return str(description).strip()
    kept: list[str] = []
    for idx, part in enumerate(parts):
        chunk = part.strip()
        if not chunk:
            continue
        first_line = chunk.split("\n", 1)[0].strip()
        if idx > 0 and first_line.startswith("=== ") and first_line.endswith(" ==="):
            continue
        kept.append(chunk)
    if not kept:
        return ""
    return "\n\n---\n\n".join(kept)


def merge_attachment_extracted_into_description(
    current: str | None,
    display_name: str,
    extracted: str,
) -> str | None:
    safe_name = display_name.strip()
    if not safe_name:
        safe_name = "file"
    body = truncate_attachment_text_for_note(extracted)
    if not body:
        return current
    block = f"=== {safe_name} ===\n\n{body}"
    cur = (current or "").strip()
    if not cur:
        return block
    return f"{cur}\n\n---\n\n{block}"
