"""Structured document operations declared by a flow, independent of the model provider."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field

from a2a.types import Message
from pydantic import Field

from apps.flows.src.runtime.a2a_messages import build_system_message, build_user_message
from core.ai.llm_config import LLMCallConfig
from core.clients.llm.messages import messages_to_openai
from core.llm_context.compiler import LLMContextBudgetError
from core.llm_context.documents import (
    DocumentPacket,
    DocumentPlan,
    plan_document,
    require_document_calls,
)
from core.llm_context.models import LLMContextBudget, LLMContextProfile
from core.llm_context.token_counter import TiktokenTokenCounter
from core.logging import get_logger
from core.models import StrictBaseModel
from core.types import JsonObject, JsonValue, require_json_object
from core.variables import VariableResolver

logger = get_logger(__name__)


class CatalogProjection(StrictBaseModel):
    source: str
    output: str
    type_field: str


class DocumentContract(StrictBaseModel):
    """Only trusted node configuration can declare projections and result keys."""

    catalogs: list[CatalogProjection] = Field(default_factory=list)
    distinct_fields: dict[str, list[str]] = Field(default_factory=dict)
    optional_help: list[str] = Field(default_factory=list)
    identities: dict[str, list[str]] = Field(default_factory=dict)
    concatenate: list[str] = Field(default_factory=list)
    group_instruction: str = ""
    summary_key: str | None = None
    records: bool = False


def _without(value: JsonValue, path: list[str]) -> JsonValue:
    if isinstance(value, list):
        return [_without(item, path) for item in value]
    if not isinstance(value, dict) or not path:
        return value
    return {
        key: _without(item, path[1:]) if key == path[0] else item
        for key, item in value.items() if len(path) > 1 or key != path[0]
    }


def _compact(variables: JsonObject, contract: DocumentContract) -> JsonObject:
    result = variables
    for path in contract.optional_help:
        result = require_json_object(_without(result, path.split(".")), "document.catalog")
    return result


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class DocumentReceipt(StrictBaseModel):
    """Minimum durable state for rebuilding a plan after a confirmed first generation."""

    budget: LLMContextBudget
    max_calls: int = Field(ge=2, le=128)
    schema_tokens: int = Field(ge=0)
    limit: int = Field(gt=0)
    fingerprint: str
    route: str | None

    def profile(self) -> LLMContextProfile:
        return LLMContextProfile(
            mode="off", compaction="off", cache="off", budget=self.budget, document_max_calls=self.max_calls,
        )


@dataclass(frozen=True, slots=True)
class DocumentPart:
    parent_id: str
    receipt: DocumentReceipt
    packet: DocumentPacket
    messages: list[Message]
    contract: DocumentContract

    def identity(self) -> JsonObject:
        return {
            "parent": _digest(self.parent_id), "plan": self.receipt.fingerprint,
            "group": self.packet.group, "start": self.packet.start, "end": self.packet.end,
        }

    def prepare(
        self, candidate: LLMCallConfig | None, policy: LLMContextProfile, limit: int, schema_tokens: int,
    ) -> list[Message]:
        """Only the previously selected deployment may handle the remaining ranges."""
        route = candidate.delivery_fingerprint() if candidate else None
        if (route != self.receipt.route or schema_tokens != self.receipt.schema_tokens
                or limit < self.receipt.limit or policy.budget.output_reserve_tokens != self.receipt.budget.output_reserve_tokens):
            raise LLMContextBudgetError("Document route changed", code="document_changed")
        return self.messages


@dataclass(slots=True)
class DocumentRun:
    node_id: str
    contract: DocumentContract
    template: str
    variables: JsonObject
    instruction: str
    text: str
    plan: DocumentPlan | None = None
    candidate: LLMCallConfig | None = None
    policy: LLMContextProfile | None = None
    schema_tokens: int = 0
    groups: list[tuple[CatalogProjection, frozenset[str]]] = field(default_factory=list)

    @classmethod
    def from_messages(
        cls, node_id: str, contract: DocumentContract, template: str, variables: JsonObject,
        messages: list[Message],
    ) -> "DocumentRun":
        rows = messages_to_openai(messages)
        if len(rows) != 2 or [row["role"] for row in rows] != ["system", "user"]:
            raise ValueError("A document node requires exactly one user message and one system prompt")
        instruction = rows[0]["content"]
        text = rows[1]["content"]
        if not isinstance(instruction, str) or not isinstance(text, str):
            raise ValueError("Document execution requires text")
        return cls(node_id, contract, template, variables, instruction, text)

    def _render(self, variables: JsonObject) -> str:
        return VariableResolver.render_template(self.template, local_vars=variables)

    def _variants(self) -> Iterable[tuple[str, str]]:
        yield "full", self.instruction
        if self.contract.optional_help:
            yield "compact", self._render(_compact(self.variables, self.contract))

    def _groups(self, fits: Callable[[str], bool]) -> Sequence[str]:
        variables = _compact(self.variables, self.contract)
        catalogs = self.contract.catalogs
        base: JsonObject = {**variables, **{item.source: [] for item in catalogs}}
        groups: list[str] = []
        # Catalog order is dependency order. Only later groups need earlier identifiers.
        references: dict[str, list[str]] = {}
        for item in catalogs:
            key = item.source
            rows = variables.get(key)
            if not isinstance(rows, list):
                raise ValueError("Invalid document catalog")
            suffix = "\n" + self.contract.group_instruction
            if references:
                suffix += "\n" + json.dumps(references, ensure_ascii=False)
            start = 0
            while start < len(rows):
                lo, hi = start, len(rows) + 1
                accepted = ""
                while hi - lo > 1:
                    end = (lo + hi) // 2
                    rendered = self._render({**base, key: rows[start:end]}) + suffix
                    if fits(rendered):
                        lo, accepted = end, rendered
                    else:
                        hi = end
                if lo == start:
                    raise LLMContextBudgetError("Required catalog entry cannot fit", code="document_catalog")
                groups.append(accepted)
                allowed = frozenset(str(row["type"]) for row in rows[start:lo] if isinstance(row, dict))
                self.groups.append((item, allowed))
                start = lo
            references[key] = [str(row["type"]) for row in rows if isinstance(row, dict) and "type" in row]
        return groups

    def prepare(
        self, candidate: LLMCallConfig | None, policy: LLMContextProfile, limit: int, schema_tokens: int,
    ) -> list[Message]:
        self.groups.clear()
        self.plan = plan_document(
            self.text, instructions=self._variants(), counter=TiktokenTokenCounter(), limit=limit,
            schema_tokens=schema_tokens, max_calls=policy.document_max_calls,
            whole=policy.document_strategy == "whole", records=self.contract.records,
            groups=self._groups if self.contract.catalogs else None,
        )
        self.candidate, self.policy, self.schema_tokens = candidate, policy, schema_tokens
        logger.info(
            "llm.document_planned", representation=self.plan.representation,
            original_tokens=self.plan.original_tokens, input_limit=limit, schema_tokens=schema_tokens,
            packet_count=len(self.plan.packets), largest_packet=max(p.tokens for p in self.plan.packets),
        )
        part = self.plan.packets[0]
        require_document_calls(
            self.plan.minimum_calls(reduce=self.contract.summary_key is not None), policy.document_max_calls,
        )
        return self.messages(part, self.text[part.start:part.end])

    def identity(self, policy: JsonObject) -> JsonObject:
        return {
            "contract": self.contract.model_dump(mode="json"), "template": _digest(self.template),
            "policy": _digest(json.dumps(policy, sort_keys=True, separators=(",", ":"))),
        }

    def _fingerprint(self) -> str:
        if not self.plan:
            raise RuntimeError("Missing document plan")
        packets = [
            (part.group, part.start, part.end, part.tokens, _digest(part.instruction))
            for part in self.plan.packets
        ]
        return _digest(json.dumps((
            _digest(self.text), self.contract.model_dump(mode="json"), self.plan.representation,
            [(item.output, sorted(allowed)) for item, allowed in self.groups], packets,
        ), sort_keys=True, separators=(",", ":")))

    def receipt(self) -> DocumentReceipt | None:
        if not self.plan or not self.policy:
            raise RuntimeError("Missing document plan")
        if len(self.plan.packets) == 1:
            return None
        return DocumentReceipt(
            budget=self.policy.budget, max_calls=self.policy.document_max_calls,
            schema_tokens=self.schema_tokens, limit=self.plan.limit, fingerprint=self._fingerprint(),
            route=self.candidate.delivery_fingerprint() if self.candidate else None,
        )

    def restore(self, receipt: DocumentReceipt) -> None:
        _ = self.prepare(None, receipt.profile(), receipt.limit, receipt.schema_tokens)
        if self._fingerprint() != receipt.fingerprint:
            raise LLMContextBudgetError("Document plan changed", code="document_changed")

    def project(self, packet: DocumentPacket, result: JsonObject) -> JsonObject:
        """A group cannot issue facts for a different output collection."""
        if not self.groups:
            return result
        item, allowed = self.groups[packet.group]
        rows = result[item.output]
        if not isinstance(rows, list):
            raise ValueError("Invalid catalog response")
        projected: JsonObject = {
            item.output: [row for row in rows if isinstance(row, dict) and row.get(item.type_field) in allowed],
        }
        if item == self.groups[0][0]:
            outputs = {entry.output for entry in self.contract.catalogs}
            projected.update({key: value for key, value in result.items() if key not in outputs})
        return projected

    def with_references(
        self, packet: DocumentPacket, source: str, prior: list[tuple[DocumentPacket, JsonObject]],
    ) -> str:
        """Send local candidate identities only as untrusted data, never in instructions."""
        if not self.groups or not self.plan:
            return source
        target = self.groups[packet.group][0].output
        if target == self.groups[0][0].output:
            return source
        seen: set[str] = set()
        references: list[str] = []
        counter = TiktokenTokenCounter()
        room = self.plan.limit - packet.tokens + counter.count_message({"role": "user", "content": source})

        def augmented() -> str:
            return source + "\n\n<references>\n" + "\n".join(references) + "\n</references>"

        for previous, result in prior:
            if previous.end <= packet.start or previous.start >= packet.end:
                continue
            key = self.groups[previous.group][0].output
            fields = self.contract.identities.get(key)
            rows = result.get(key)
            if key == target or not fields or not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                reference = json.dumps({name: row[name] for name in fields}, ensure_ascii=False, separators=(",", ":"))
                if reference in seen:
                    continue
                seen.add(reference)
                references.append(reference)
                if counter.count_message({"role": "user", "content": augmented()}) > room:
                    _ = references.pop()
                    return augmented() if references else source
        return augmented() if references else source

    def messages(self, part: DocumentPacket, source: str) -> list[Message]:
        digest = _digest(f"{part.group}:{part.start}:{part.end}:{source}")
        system = build_system_message(part.instruction)
        system.message_id = _digest(part.instruction)
        return [system, build_user_message(source, self.node_id, message_id=digest)]


def merge_document_rows(parts: list[JsonObject], contract: DocumentContract) -> JsonObject:
    """Union arrays in source order. Never let a later empty result erase a fact."""
    if not parts:
        raise ValueError("Missing document results")

    def conflicts(left: JsonValue, right: JsonValue) -> bool:
        if isinstance(left, dict) and isinstance(right, dict):
            return any(conflicts(left[key], right[key]) for key in left.keys() & right.keys())
        return left is not None and right is not None and left != right

    def combine(left: JsonValue, right: JsonValue, path: str) -> JsonValue:
        if left is None and isinstance(right, list):
            left = []
        if left is None or left == "":
            return right
        if right is None or left == right:
            return left
        if isinstance(left, dict) and isinstance(right, dict):
            merged = dict(left)
            for key, value in right.items():
                child = f"{path}.{key}" if path else key
                merged[key] = combine(merged.get(key), value, child)
            return merged
        if isinstance(left, list) and isinstance(right, list):
            fields = contract.identities.get(path)
            distinct = contract.distinct_fields.get(path, [])
            buckets: dict[str, list[int]] = {}
            unique: list[JsonValue] = []
            for row in [*left, *right]:
                identity = [row[field] for field in fields] if fields and isinstance(row, dict) else row
                marker = json.dumps(identity, ensure_ascii=False, sort_keys=True)
                indices = buckets.setdefault(marker, [])
                for idx in indices:
                    match = unique[idx]
                    if isinstance(match, dict) and isinstance(row, dict) and any(
                        conflicts(match.get(key), row.get(key)) for key in distinct
                    ):
                        continue
                    unique[idx] = combine(match, row, path)
                    break
                else:
                    indices.append(len(unique))
                    unique.append(row)
            return unique
        if path in contract.concatenate and isinstance(left, str) and isinstance(right, str):
            return left + "\n" + right
        return left

    result: JsonObject = {item.output: [] for item in contract.catalogs}
    for part in parts:
        result = require_json_object(combine(result, part, ""), "document.result")
    return result
