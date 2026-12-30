"""Plan isolated, structured text jobs from the final rendered request, before dispatch."""

from __future__ import annotations

from collections import deque
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, replace

from core.llm_context.compiler import LLMContextBudgetError
from core.llm_context.token_counter import TokenCounter


@dataclass(frozen=True, slots=True)
class DocumentPacket:
    instruction: str
    start: int
    end: int
    group: int
    tokens: int
    schema_tokens: int = 0
    output: int | None = None
    suffix: str = ""


@dataclass(frozen=True, slots=True)
class DocumentPlan:
    packets: tuple[DocumentPacket, ...]
    representation: str
    original_tokens: int
    limit: int
    whole: bool = False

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
    split_output: bool = False,
    groups: Callable[[Callable[[str, int, bool], bool]], Sequence[tuple[str, int]]] | None = None,
) -> DocumentPlan:
    """No mutation, no I/O, no generated tokens until every required range fits."""
    require_document_calls(1, max_calls)
    if not text:
        raise ValueError("A document must contain text")

    def source_cost(source: str) -> int:
        return counter.count_message({"role": "user", "content": source})

    def overhead(prompt: str, schema: int) -> int:
        return schema + counter.count_message({"role": "system", "content": prompt})

    full = source_cost(text)
    best = ""
    lowest: int | None = None
    original = 0
    for name, instruction in instructions:
        cost = overhead(instruction, schema_tokens)
        if lowest is None:
            original = cost + full
        if lowest is not None and cost >= lowest:
            continue
        if cost + full <= limit and not (groups and split_output and not whole):
            packet = DocumentPacket(instruction, 0, len(text), -1, cost + full, schema_tokens)
            return DocumentPlan((packet,), name, original, limit, whole)
        best, lowest = instruction, cost
    if lowest is None:
        raise ValueError("Missing document instructions")
    if whole:
        raise LLMContextBudgetError("Whole document does not fit", code="document_whole")

    packets: list[DocumentPacket] = []

    def add_group(index: int, instruction: str, schema: int) -> None:
        fixed = overhead(instruction, schema)

        def fits(source: str) -> bool:
            return fixed + source_cost(source) <= limit

        for start, end in document_ranges(text, fits, max_calls - len(packets), records=records):
            tokens = fixed + source_cost(text[start:end])
            if not start < end or tokens > limit:
                raise LLMContextBudgetError("Invalid document range", code="document_catalog")
            packets.append(DocumentPacket(instruction, start, end, index, tokens, schema))

    if not groups or (not split_output and lowest <= limit // 2):
        add_group(-1, best, schema_tokens)
        return DocumentPlan(tuple(packets), "ranges", original, limit)

    # Keep short documents intact. For long documents reserve most of the packet
    # for evidence rather than repeating the catalog for a few lines at a time.
    minimum_source = source_cost(text[:64])
    preferred_source = min(full, max(minimum_source, limit * 2 // 3))

    def fits_group(prompt: str, schema: int, single: bool) -> bool:
        return overhead(prompt, schema) + (minimum_source if single else preferred_source) <= limit

    subsets = groups(fits_group)
    if not subsets:
        raise LLMContextBudgetError("Catalog cannot be partitioned", code="document_catalog")
    require_document_calls(len(subsets), max_calls)
    for group, (prompt, schema) in enumerate(subsets):
        add_group(group, prompt, schema)
    return DocumentPlan(tuple(packets), "groups", original, limit)


@dataclass(frozen=True, slots=True)
class DocumentOverflow:
    """A confirmed output stop. Never carry the partial text into reduction or replay."""


def split_document_text(text: str, *, records: bool = False) -> int:
    """Prefer a balanced semantic boundary, retaining every separator exactly once."""
    middle = len(text) // 2
    if not middle:
        raise LLMContextBudgetError("Indivisible document output", code="document_output_record")
    for separator in (("\n",) if records else ("\n\n", "\n", ". ", " ")):
        left = text.rfind(separator, 0, middle)
        right = text.find(separator, middle)
        cuts = [i + len(separator) for i in (left, right) if i >= 0 and i + len(separator) < len(text)]
        if cuts:
            cut = min(cuts, key=lambda offset: abs(middle - offset))
            if records or abs(middle - cut) <= len(text) // 4:
                return cut
    if records:
        raise LLMContextBudgetError("Indivisible document record", code="document_output_record")
    return middle


def split_document_packet(
    part: DocumentPacket, text: str, *, records: bool, counter: TokenCounter,
) -> tuple[DocumentPacket, DocumentPacket]:
    cut = split_document_text(text, records=records)
    fixed = part.schema_tokens + counter.count_message({"role": "system", "content": part.instruction})

    def child(start: int, end: int) -> DocumentPacket:
        cost = fixed + counter.count_message({"role": "user", "content": text[start:end] + part.suffix})
        return replace(part, start=part.start + start, end=part.start + end, tokens=cost, output=None)

    return child(0, cut), child(cut, len(text))


async def execute_document[T](
    source: str, plan: DocumentPlan, *, counter: TokenCounter, schema_tokens: int,
    max_calls: int, generate: Callable[[DocumentPacket, str, int], Awaitable[T | DocumentOverflow]],
    reduce: Callable[[list[T]], str] | None = None, records: bool = False,
    refine: Callable[[DocumentPacket, str], Sequence[DocumentPacket]] | None = None,
    expand: Callable[[DocumentPacket, str, int], Sequence[DocumentPacket]] | None = None,
    first: T | DocumentOverflow | None = None,
    output: int = 0, output_ceiling: int = 0,
) -> list[T]:
    """Run and replay the same ordered work list. Only a confirmed output stop may refine it."""
    calls = 0
    while True:
        require_document_calls(plan.minimum_calls(reduce=reduce is not None), max_calls - calls)
        parts: list[T] = []
        pending = deque(plan.packets)
        while pending:
            packet = pending.popleft()
            body = source[packet.start:packet.end]
            if expand and calls and not packet.suffix:
                available = max_calls - calls - len(pending)
                pages = expand(packet, body, available)
                if pages:
                    require_document_calls(len(pages), available)
                    if any(not p.suffix or p.tokens > plan.limit for p in pages):
                        raise LLMContextBudgetError("Invalid reference page", code="document_catalog")
                    pending.extendleft(reversed(pages))
                    continue
            calls += 1
            result = first if calls == 1 and first is not None else await generate(packet, body + packet.suffix, calls)
            if not isinstance(result, DocumentOverflow):
                parts.append(result)
                continue
            larger = min(output_ceiling, output + plan.limit - packet.tokens)
            if packet.output is None and packet.group < 0 and output and larger > output:
                pending.appendleft(replace(packet, output=larger))
                if calls + len(pending) + int(reduce is not None and len(pending) + len(parts) > 1) > max_calls:
                    raise LLMContextBudgetError("Document recovery budget spent", code="document_output_calls")
                continue
            if plan.whole:
                raise LLMContextBudgetError("Whole document output limit", code="document_output_whole")
            children = refine(packet, body) if refine else ()
            if not children:
                children = split_document_packet(packet, body, records=records, counter=counter)
            if len(children) < 2 or any(
                p.tokens > plan.limit or not packet.start <= p.start < p.end <= packet.end
                or (p.group, p.start, p.end) == (packet.group, packet.start, packet.end)
                for p in children
            ):
                raise LLMContextBudgetError("No smaller document projection", code="document_output_progress")
            pending.extendleft(reversed(children))
            if calls + len(pending) + int(reduce is not None) > max_calls:
                raise LLMContextBudgetError("Document recovery budget spent", code="document_output_calls")
        if reduce is None or len(parts) == 1:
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
