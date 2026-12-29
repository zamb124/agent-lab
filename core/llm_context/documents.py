"""Plan isolated, structured text jobs from the final rendered request, before dispatch."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass

from core.llm_context.compiler import LLMContextBudgetError
from core.llm_context.token_counter import TokenCounter


@dataclass(frozen=True, slots=True)
class DocumentPacket:
    instruction: str
    start: int
    end: int
    group: int
    tokens: int


@dataclass(frozen=True, slots=True)
class DocumentPlan:
    packets: tuple[DocumentPacket, ...]
    representation: str
    original_tokens: int
    limit: int

    def minimum_calls(self, *, reduce: bool) -> int:
        """Any multi-packet reduction needs at least one additional generation."""
        return len(self.packets) + int(reduce and len(self.packets) > 1)


def require_document_calls(needed: int, available: int) -> None:
    if needed <= 0 or needed > available:
        raise LLMContextBudgetError("Document call limit exceeded", code="document_calls")


def document_ranges(
    text: str, fits: Callable[[str], bool], remaining: int, *, records: bool = False,
) -> Iterable[tuple[int, int]]:
    """Contiguous Python string offsets. Count escaped content again after every cut."""
    start = 0
    while start < len(text):
        require_document_calls(1, remaining)
        # Exponential probing bounds the cost of splitting very long unbroken input.
        size = min(256, len(text) - start)
        lo, hi = start, start + size
        while fits(text[start:hi]):
            lo = hi
            if hi == len(text):
                break
            hi = min(len(text), start + (hi - start) * 2)
        while hi - lo > 1:
            mid = (hi + lo) // 2
            if fits(text[start:mid]):
                lo = mid
            else:
                hi = mid
        if lo == start:
            raise LLMContextBudgetError("Document has no room for source data", code="document_catalog")
        if records and lo < len(text):
            # JSON Lines records are atomic. Never serialize half a key, number or quoted value.
            lo = text.rfind("\n", start, lo) + 1
            if lo <= start or not fits(text[start:lo]):
                raise LLMContextBudgetError("A document record does not fit", code="document_record")
        elif lo < len(text):
            # Prefer an intact paragraph, line, sentence or word in the final third.
            for separator in ("\n\n", "\n", ". ", " "):
                cut = text.rfind(separator, lo - (lo - start) // 3, lo)
                if cut >= start and fits(text[start:cut + len(separator)]):
                    lo = cut + len(separator)
                    break
        yield start, lo
        start = lo
        remaining -= 1


def plan_document(
    text: str, *, instructions: Iterable[tuple[str, str]], counter: TokenCounter,
    limit: int, schema_tokens: int, max_calls: int, whole: bool, records: bool = False,
    groups: Callable[[Callable[[str], bool]], Sequence[str]] | None = None,
) -> DocumentPlan:
    """No mutation, no I/O, no generated tokens until every required range fits."""
    require_document_calls(1, max_calls)
    if not text:
        raise ValueError("A document must contain text")

    def source_cost(source: str) -> int:
        return counter.count_message({"role": "user", "content": source})

    def overhead(prompt: str) -> int:
        return schema_tokens + counter.count_message({"role": "system", "content": prompt})

    full = source_cost(text)
    best = ""
    lowest: int | None = None
    original = 0
    for name, instruction in instructions:
        cost = overhead(instruction)
        if lowest is None:
            original = cost + full
        if lowest is not None and cost >= lowest:
            continue
        if cost + full <= limit:
            packet = DocumentPacket(instruction, 0, len(text), 0, cost + full)
            return DocumentPlan((packet,), name, original, limit)
        best, lowest = instruction, cost
    if lowest is None:
        raise ValueError("Missing document instructions")
    if whole:
        raise LLMContextBudgetError("Whole document does not fit", code="document_whole")

    packets: list[DocumentPacket] = []

    def add_group(index: int, instruction: str) -> None:
        fixed = overhead(instruction)

        def fits(source: str) -> bool:
            return fixed + source_cost(source) <= limit

        for start, end in document_ranges(text, fits, max_calls - len(packets), records=records):
            tokens = fixed + source_cost(text[start:end])
            if not start < end or tokens > limit:
                raise LLMContextBudgetError("Invalid document range", code="document_catalog")
            packets.append(DocumentPacket(instruction, start, end, index, tokens))

    try:
        # Splitting only the source is cheaper and preserves all relationships per call.
        if lowest + source_cost(text[:min(64, len(text))]) > limit and groups:
            raise LLMContextBudgetError("Catalog leaves no useful source room", code="document_catalog")
        add_group(0, best)
        return DocumentPlan(tuple(packets), "ranges", original, limit)
    except LLMContextBudgetError:
        if not groups:
            raise
        packets.clear()

    def fits_group(prompt: str) -> bool:
        return overhead(prompt) + source_cost(text[:min(64, len(text))]) <= limit

    subsets = groups(fits_group)
    if not subsets:
        raise LLMContextBudgetError("Catalog cannot be partitioned", code="document_catalog")
    require_document_calls(len(subsets), max_calls)
    for group, prompt in enumerate(subsets):
        add_group(group, prompt)
    return DocumentPlan(tuple(packets), "groups", original, limit)


async def execute_document[T](
    source: str, plan: DocumentPlan, *, counter: TokenCounter, schema_tokens: int,
    max_calls: int, generate: Callable[[DocumentPacket, str, int], Awaitable[T]],
    reduce: Callable[[list[T]], str] | None = None, records: bool = False,
) -> list[T]:
    """Run ordered packets, optionally reducing summaries under the same cumulative cap."""
    calls = 0
    while True:
        needed = len(plan.packets)
        require_document_calls(plan.minimum_calls(reduce=reduce is not None), max_calls - calls)
        parts: list[T] = []
        for packet in plan.packets:
            calls += 1
            parts.append(await generate(packet, source[packet.start:packet.end], calls))
        if reduce is None or needed == 1:
            return parts
        combined = reduce(parts)
        if not combined.strip() or counter.count_text(combined) >= counter.count_text(source):
            raise LLMContextBudgetError("Summary did not shrink", code="document_progress")
        source = combined
        plan = plan_document(
            source, instructions=[("reduce", plan.packets[0].instruction)],
            limit=plan.limit, schema_tokens=schema_tokens, max_calls=max_calls - calls,
            whole=False, records=records, counter=counter,
        )
