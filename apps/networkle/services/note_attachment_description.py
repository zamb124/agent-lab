"""
Текст заметки: вставка извлечённого содержимого вложений в description.

Для анализа копия подтверждается версией импорта или полным совпадением блока.
"""

from __future__ import annotations

NOTE_ATTACHMENT_TEXT_MAX_CHARS = 100_000


def truncate_attachment_text_for_note(text: str) -> str:
    t = text.strip()
    if len(t) <= NOTE_ATTACHMENT_TEXT_MAX_CHARS:
        return t
    return t[:NOTE_ATTACHMENT_TEXT_MAX_CHARS] + "\n\n[truncated]"


def note_source_text(
    description: str, attachments: list[tuple[str, str]], *, verified_import: bool,
) -> str:
    """Remove only complete, verified copies. A heading alone proves nothing."""
    if verified_import:
        return ""
    remaining = description.strip()
    for filename, raw in attachments:
        name = filename.strip() or "file"
        body = raw.strip()
        if not body:
            continue
        for label in (f"=== {name} ===", name):
            block = f"{label}\n\n{body}"
            if remaining == block:
                return ""
            # Exact section boundaries preserve surrounding user text and nested separators.
            divider = "\n\n---\n\n"
            framed = divider + remaining + divider
            target = divider + block + divider
            if target in framed:
                remaining = framed.replace(target, divider, 1)[len(divider):-len(divider)]
                break
    return remaining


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
