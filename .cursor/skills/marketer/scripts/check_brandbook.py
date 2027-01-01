"""Сверка редакционных материалов с публичным реестром из корня проекта."""

import re
from collections import Counter
from pathlib import Path

from apps.frontend.seo.pages import PUBLIC_PAGES

BOOK = Path(__file__).resolve().parents[4] / "docs/publications/kit/brandbook.md"
HEADING = re.compile(r"^### \[[^\n]+?\]\((https://linnex\.io/[^)]+)\)$", re.MULTILINE)


def check_cards(text: str, folder: Path) -> list[str]:
    """Проверяет полноту. Пригодность кадра и факты проверяет редактор."""
    expected = {
        f"https://linnex.io/{page.path}"
        for page in PUBLIC_PAGES
        if page.kind in {"product", "solution"}
    }
    expected.add("https://linnex.io/documentation/mcp/")
    cards = Counter(HEADING.findall(text))
    errors = [f"Нет карточки {url}" for url in sorted(expected - cards.keys())]
    for url, count in cards.items():
        if count > 1:
            errors.append(f"Повтор карточки {url}")
        if url not in expected:
            errors.append(f"Проверьте адрес {url}")
    for section in re.split(r"(?=^#{2,3} )", text, flags=re.MULTILINE):
        match = HEADING.match(section)
        if not match:
            continue
        url = match[1]
        parts = section.strip().split("\n\n")
        if len(parts) < 6 or not re.fullmatch(r"\*\*.+\*\*", parts[1]):
            errors.append(f"Проверьте заголовок и оба описания {url}")
        step = re.search(r"^\*\*Первый шаг\.\*\* (.+)$", section, re.MULTILINE)
        if not step or not re.search(
            r"(?=.*бесплатно)(?=.*создайте компанию).+?\. \S+", step[1], re.IGNORECASE
        ):
            errors.append(f"Добавьте бесплатный старт и действие {url}")
        frames = re.findall(r"^\[Кадр\]\(([^)]+)\) — \S.+$", section, re.MULTILINE)
        if len(frames) != 1 or not (folder / frames[0]).is_file():
            errors.append(f"Проверьте кадр и подпись {url}")
    return errors


if __name__ == "__main__":
    content = BOOK.read_text(encoding="utf-8")
    problems = check_cards(content, BOOK.parent)
    if problems:
        raise SystemExit("\n".join(problems))
    print(f"Проверено карточек — {len(HEADING.findall(content))}")
