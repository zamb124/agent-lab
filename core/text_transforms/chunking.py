"""Разбиение длинного текста на чанки по границам абзацев/строк."""

from __future__ import annotations

from collections.abc import Callable


def split_text_into_markdown_chunks(
    text: str, max_chunk_chars: int, *, fits: Callable[[str], bool] | None = None,
) -> list[str]:
    if max_chunk_chars <= 0:
        raise ValueError('max_chunk_chars must be positive')
    t = text.strip()
    if not t:
        return []

    parts: list[str] = []
    start = 0
    n = len(t)
    while start < n:
        end = min(start + max_chunk_chars, n)
        if fits and not fits(t[start:end]):
            low, high = start, end
            while low + 1 < high:
                mid = (low + high) // 2
                if fits(t[start:mid]):
                    low = mid
                else:
                    high = mid
            if low <= start:
                raise ValueError("Markdown request has no room for source text")
            end = low
        if end < n:
            window = t[start:end]
            minimum = max(1, len(window) // 4)
            cut_pp = window.rfind("\n\n")
            if cut_pp != -1 and cut_pp >= minimum:
                end = start + cut_pp
            else:
                cut_nl = window.rfind("\n")
                if cut_nl != -1 and cut_nl >= minimum:
                    end = start + cut_nl + 1
        chunk = t[start:end].strip()
        if chunk:
            parts.append(chunk)
        start = end
    return parts
