"""Поиск и однократное раскрытие ссылок в ограниченном выпуске справочного банка."""

import re

from apps.crm.models.api import MemoryRecallItem, MemoryRecallResponse
from apps.crm.models.memory_contracts import MemoryManifest, PublicationRecallRequest
from apps.crm.models.memory_release import MemoryRelease
from core.llm_context.token_counter import SimpleTokenCounter


def _terms(text: str) -> set[str]:
    words = (match.group() for match in re.finditer(r"[^\W_]+", text.casefold().replace("ё", "е")))
    return {word if word.isdigit() else word[:7] for word in words if word.isdigit() or len(word) > 2}


def search_release(row: MemoryRelease, request: PublicationRecallRequest) -> MemoryRecallResponse:
    """Лексический поиск внутри выпуска с однократным раскрытием явных ссылок."""
    articles = MemoryManifest.model_validate(row.manifest).articles
    query = _terms(request.query)
    scores: dict[int, int] = {}
    for index, article in enumerate(articles, 1):
        score = 3 * len(query & _terms(article.title)) + len(query & _terms(article.text))
        if any(token.isdigit() and token in article.source_url for token in query if len(token) >= 8):
            score += 5
        if score:
            scores[index] = score
    limit = {"narrow": 4, "standard": 8, "wide": 16}[request.budget]
    ranked = sorted(scores, key=lambda index: -scores[index])[:limit]
    neighbors = [target for i in ranked for target in articles[i - 1].related]
    address = f"publication:{row.publication_id}"
    items: list[MemoryRecallItem] = []
    remaining = request.max_tokens
    counter = SimpleTokenCounter()
    for index in dict.fromkeys([*ranked, *neighbors]):
        article = articles[index - 1]
        cost = counter.count_text(f"{article.title}\n{article.text}\n{article.source_url}") + 24
        if cost > remaining:
            continue
        remaining -= cost
        items.append(
            MemoryRecallItem(
                entity_id=f"{row.release_id}/{index}",
                namespace=address,
                entity_type="reference",
                name=article.title,
                content=article.text,
                source_url=article.source_url,
                match_types=["text"] if index in scores else ["graph"],
                score=float(scores.get(index, 0)),
                evidence_entity_ids=[f"{row.release_id}/{target}" for target in article.related],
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
