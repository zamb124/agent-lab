"""Поиск и однократное раскрытие ссылок в ограниченном выпуске справочного банка."""

import re
from datetime import date, datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

from apps.crm.models.api import MemoryRecallItem, MemoryRecallResponse
from apps.crm.models.memory_contracts import MemoryManifest, PublicationRecallRequest
from apps.crm.models.memory_document import MemoryDocument
from apps.crm.models.memory_release import MemoryRelease
from core.llm_context.token_counter import SimpleTokenCounter
from core.utils.time import utcnow

_DATE = re.compile(r"\b(?:на(?: дату)?|as of)\s+(\d{2}\.\d{2}\.\d{4}|\d{4}-\d{2}-\d{2})\b", re.I)


@lru_cache(maxsize=4096)
def _terms(text: str) -> frozenset[str]:
    words = (
        match.group()
        for match in re.finditer(
            r"\d+(?:\.\d+)+(?:-\d+)?|[^\W_]+", text.casefold().replace("ё", "е")
        )
    )
    return frozenset(
        word if word[0].isdigit() else word[:7] for word in words if word.isdigit() or len(word) > 2
    )


def _query_date(request: PublicationRecallRequest) -> date | None:
    day = request.as_of
    if day is None:
        dates = {match.group(1) for match in _DATE.finditer(request.query)}
        if len(dates) == 1:
            value = dates.pop()
            try:
                day = (
                    datetime.strptime(value, "%d.%m.%Y").date()
                    if "." in value
                    else date.fromisoformat(value)
                )
            except ValueError:
                day = None
        elif not dates:
            day = utcnow().astimezone(ZoneInfo("Europe/Moscow")).date()
    return day


async def _indexed_recall(
    row: MemoryRelease, request: PublicationRecallRequest, day: date | None
) -> MemoryRecallResponse:
    namespace = f"publication:{row.publication_id}"
    items: list[MemoryRecallItem] = []
    today = utcnow().astimezone(ZoneInfo("Europe/Moscow")).date()
    query = _DATE.sub(" ", request.query).strip()
    # У карточек есть дата просмотра статуса, но нет интервалов действия отдельных норм.
    if day == today and query:
        limit = {"narrow": 4, "standard": 8, "wide": 16}[request.budget]
        hits = await MemoryDocument.search_by_score_desc(
            row.publication_id, row.revision, query, limit
        )
        remaining = request.max_tokens
        counter = SimpleTokenCounter()
        for hit in hits:
            heading = f"{hit.title} · {hit.summary[:160]}" if hit.summary else hit.title
            text = f"Карточка ИПС от {hit.inspected_at:%d.%m.%Y} — «{hit.state}». "
            if hit.excerpt and hit.edition:
                text += (
                    f"Дата в заголовке текста — {hit.edition:%d.%m.%Y}. Фрагмент — {hit.excerpt}"
                )
            else:
                text += (
                    "Только карточка. Откройте источник для проверки текста и даты действия нормы."
                )
            cost = counter.count_text(f"{heading}\n{text}\n{hit.source_url}") + 24
            if cost > remaining:
                continue
            remaining -= cost
            items.append(
                MemoryRecallItem(
                    entity_id=hit.document_id,
                    namespace=namespace,
                    entity_type="reference",
                    name=heading,
                    content=text,
                    source_url=hit.source_url,
                    match_types=["text"],
                    score=hit.score,
                )
            )
    return MemoryRecallResponse(
        namespace=namespace,
        namespaces=[namespace],
        recall_mission=row.description,
        revision=row.revision,
        items=items,
    )


async def recall_release(
    row: MemoryRelease, request: PublicationRecallRequest
) -> MemoryRecallResponse:
    """Сессия закрепляет верхнюю границу истории. Ссылки содержат фактический выпуск."""
    day = _query_date(request)
    if row.manifest.get("index_sha256"):
        return await _indexed_recall(row, request, day)
    selected = await row.edition_on_by_revision_desc(day) if day is not None else row
    result = search_release(selected, request)
    result.revision = row.revision
    return result


def search_release(row: MemoryRelease, request: PublicationRecallRequest) -> MemoryRecallResponse:
    """Лексический поиск внутри выпуска с однократным раскрытием явных ссылок."""
    manifest = MemoryManifest.model_validate(row.manifest)
    articles = manifest.articles
    day = _query_date(request)
    eligible = {
        index
        for index, article in enumerate(articles, 1)
        if article.period is None or (day is not None and article.period.includes(day))
    }
    query = _terms(_DATE.sub(" ", request.query))
    locators = {
        match.group(1)
        for match in re.finditer(
            r"\b(?:ст(?:атья|атьи|атью|атье)?\.?|article)\s*(\d+(?:\.\d+)*(?:-\d+)?)",
            request.query,
            re.I,
        )
    }
    exact = {i for i in eligible if articles[i - 1].locator in locators}
    scores: dict[int, int] = {}
    complete: dict[int, int] = {}
    for index, article in enumerate(articles, 1):
        if index not in eligible:
            continue
        if exact and index not in exact:
            continue
        title_hits = query & _terms(article.title)
        body_hits = query & _terms(article.text)
        source_hits = {
            token
            for token in query
            if len(token) >= 8 and token.isdigit() and token in _terms(article.source_url)
        }
        score = 3 * len(title_hits) + len(body_hits) + 5 * len(source_hits)
        if article.locator in locators:
            score += 50
        if score:
            scores[index] = score
            if article.locator in locators or title_hits | body_hits | source_hits == query:
                complete[index] = score
    if complete:
        scores = complete
    limit = {"narrow": 4, "standard": 8, "wide": 16}[request.budget]
    ranked = sorted(scores, key=lambda index: -scores[index])[:limit]
    neighbors = [target for i in ranked for target in articles[i - 1].related if target in eligible]
    address = f"publication:{row.publication_id}"
    items: list[MemoryRecallItem] = []
    remaining = request.max_tokens
    counter = SimpleTokenCounter()
    for index in dict.fromkeys([*ranked, *neighbors]):
        article = articles[index - 1]
        content = article.text
        period = article.period
        if manifest.edition and article.source_sha256 == manifest.edition.source_sha256:
            content = f"Редакция от {manifest.edition.as_of:%d.%m.%Y}. {content}"
        elif period is not None:
            end = (
                ""
                if period.valid_until is None
                else f" до {period.valid_until:%d.%m.%Y} (исключая)"
            )
            content = f"С {period.valid_from:%d.%m.%Y}{end}. {content}"
        cost = counter.count_text(f"{article.title}\n{content}\n{article.source_url}") + 24
        if cost > remaining:
            continue
        remaining -= cost
        items.append(
            MemoryRecallItem(
                entity_id=f"{row.release_id}/{index}",
                namespace=address,
                entity_type="reference",
                name=article.title,
                content=content,
                source_url=article.source_url,
                match_types=["text"] if index in scores else ["graph"],
                score=float(scores.get(index, 0)),
                evidence_entity_ids=[
                    f"{row.release_id}/{target}" for target in article.related if target in eligible
                ],
            )
        )
        if len(items) == limit:
            break
    return MemoryRecallResponse(
        namespace=address,
        namespaces=[address],
        revision=row.revision,
        recall_mission=row.description,
        items=items,
    )
