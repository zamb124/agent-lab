"""Ранжирование разрешённых действий для Codegen и клиентов."""

import re
from collections import Counter
from math import log

from core.capabilities.models import CapabilityDefinition


def rank_capabilities(
    capabilities: list[CapabilityDefinition], task: str, labels: dict[str, str]
) -> list[tuple[tuple[bool, float, str], CapabilityDefinition]]:
    identifiers = re.compile(r"\w+(?:\.\w+)+")
    names = set(identifiers.findall(task.casefold()))
    words = {m.group() for m in re.finditer(r"[^\W_]{3,}", identifiers.sub(" ", task.casefold()))}
    words.difference_update(
        {"and", "the", "this", "that", "for", "with", "from", "into", "для", "или", "как", "что"}
    )
    words.update([word + "s" for word in words if word.isascii() and word.isalpha()])
    if "://" in task:
        words.add("http")

    # Weight uncommon terms in this particular authorized catalog. The same query
    # can rank differently for companies with different tools.
    frequency: Counter[str] = Counter()
    matches: dict[str, tuple[set[str], set[str]]] = {}
    for cap in capabilities:
        title = words.intersection(re.findall(r"[^\W_]+", f"{cap.name} {cap.title}".casefold()))
        description = words.intersection(re.findall(r"[^\W_]+", cap.description.casefold()))
        frequency.update(title | description)
        matches[cap.name] = title, description - title
    weights = {word: log(1 + len(matches) / count) for word, count in frequency.items()}

    def relevance(cap: CapabilityDefinition) -> tuple[bool, float, str]:
        label = labels[cap.name].casefold()
        exact = label in names or cap.name.casefold() in names
        title, description = matches[cap.name]
        score = 2 * sum(weights[w] for w in sorted(title)) + sum(
            weights[w] for w in sorted(description)
        )
        return not exact, -score, cap.name

    return sorted(((relevance(cap), cap) for cap in capabilities), key=lambda item: item[0])
