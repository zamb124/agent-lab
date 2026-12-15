"""Классификация входного содержимого для режима content_mode=auto."""

from __future__ import annotations

import re

from core.files.writer.models import ContentKind

_MD_HINT = re.compile(r"(?m)(^\s{0,3}(#{1,6}\s|[-*+]\s|\d+\.\s|```|>\s|\|.+\|)|!\[)")


def classify_content(text: str) -> ContentKind:
    """A string is text. Decoding arbitrary user input as bytes requires explicit base64 mode."""
    return ContentKind.MARKDOWN if _MD_HINT.search(text) else ContentKind.RAW


SourceContent = str | bytes


def normalize_str_content(content: SourceContent, encoding: str) -> tuple[str, bool]:
    """Возвращает (строка, was_bytes)."""
    if isinstance(content, bytes):
        return content.decode(encoding), True
    return content, False
