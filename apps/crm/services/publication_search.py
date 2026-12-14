"""Поиск и однократное раскрытие ссылок в ограниченном выпуске справочного банка."""

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from apps.crm.models.api import MemoryRecallItem, MemoryRecallResponse
from apps.crm.models.memory_contracts import MemoryManifest, PublicationRecallRequest
from apps.crm.models.memory_release import MemoryRelease
from core.llm_context.token_counter import SimpleTokenCounter
from core.utils.time import utcnow

_DATE = re.compile(r"\b(?:на(?: дату)?|as of)\s+(\d{2}\.\d{2}\.\d{4}|\d{4}-\d{2}-\d{2})\b", re.I)


def _terms(text: str) -> set[str]:
    words = (match.group() for match in re.finditer(r"\d+(?:\.\d+)+|[^\W_]+", text.casefold().replace("ё", "е")))
    return {word if word.isdigit() else word[:7] for word in words if word.isdigit() or len(word) > 2}


def search_release(row: MemoryRelease, request: PublicationRecallRequest) -> MemoryRecallResponse:
    """Лексический поиск внутри выпуска с однократным раскрытием явных ссылок."""
    articles = MemoryManifest.model_validate(row.manifest).articles
    day = request.as_of
    if day is None:
        dates = set(_DATE.findall(request.query))
        if len(dates) == 1:
            value = dates.pop()
            try:
                day = datetime.strptime(value, "%d.%m.%Y").date() if "." in value else date.fromisoformat(value)
            except ValueError:
                day = None
        elif not dates:
            day = utcnow().astimezone(ZoneInfo("Europe/Moscow")).date()
    eligible = {
        index for index, article in enumerate(articles, 1)
        if article.period is None or (day is not None and article.period.includes(day))
    }
    query = _terms(_DATE.sub(" ", request.query))
    scores: dict[int, int] = {}
    for index, article in enumerate(articles, 1):
        if index not in eligible:
            continue
        score = 3 * len(query & _terms(article.title)) + len(query & _terms(article.text))
        if any(token.isdigit() and token in article.source_url for token in query if len(token) >= 8):
            score += 5
        if score:
            scores[index] = score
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
        if period is not None:
            end = "" if period.valid_until is None else f" до {period.valid_until:%d.%m.%Y} (исключая)"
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
                evidence_entity_ids=[f"{row.release_id}/{target}" for target in article.related if target in eligible],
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
