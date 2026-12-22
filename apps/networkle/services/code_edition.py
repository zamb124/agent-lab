"""Перенос сводного текста в неизменяемый выпуск без генерации текста моделью."""

from apps.networkle.models.memory_contracts import MemoryArticle, MemoryPeriod
from core.clients.pravo_code import CodeArticle, CodeEdition

_FRAGMENT_SIZE = 2400


def _fragments(article: CodeArticle) -> list[str]:
    """Абзацы и указания об отмене остаются дословными, длинный заголовок сохраняется."""
    blocks: list[str] = []
    block = article.title if len(article.title) > 140 else ""
    for paragraph in article.paragraphs:
        if block and len(block) + len(paragraph) + 1 > _FRAGMENT_SIZE:
            blocks.append(block)
            block = ""
        block = f"{block}\n{paragraph}" if block else paragraph
    if block:
        blocks.append(block)
    return blocks


def code_articles(edition: CodeEdition, abbreviation: str, offset: int) -> list[MemoryArticle]:
    """Ссылки ИПС на статьи становятся рёбрами графа внутри этого же выпуска."""
    positions: dict[str, int] = {}
    articles: list[MemoryArticle] = []
    for row in edition.articles:
        blocks = _fragments(row)
        positions[row.number] = offset + len(articles) + 1
        heading = f"Статья {row.number} {abbreviation}"
        if row.repealed:
            heading += " · Утратила силу"
        elif len(row.title) <= 140:
            heading += f" · {row.title}"
        for part, block in enumerate(blocks, 1):
            suffix = f" · {part}/{len(blocks)}" if len(blocks) > 1 else ""
            articles.append(
                MemoryArticle(
                    title=heading + suffix,
                    text=block,
                    locator=row.number,
                    source_url=f"{edition.url}#{row.anchor}",
                    source_sha256=edition.digest,
                    period=MemoryPeriod(
                        key=f"{abbreviation}/{row.number}/{part}", valid_from=edition.as_of
                    ),
                )
            )
    active = {row.number for row in edition.articles if not row.repealed}
    for index, row in enumerate(edition.articles):
        first = positions[row.number]
        stop = (
            positions[edition.articles[index + 1].number]
            if index + 1 < len(edition.articles)
            else offset + len(articles) + 1
        )
        references = sorted(positions[number] for number in row.references & active - {row.number})
        for position in range(first, stop):
            neighbors = [n for n in (position - 1, position + 1) if first <= n < stop]
            articles[position - offset - 1].related = [*neighbors, *references][:32]
    return articles
