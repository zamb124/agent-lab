"""Structured document operations declared by a flow, independent of the model provider."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from itertools import combinations

from a2a.types import Message
from pydantic import Field

from apps.flows.src.runtime.a2a_messages import build_system_message, build_user_message
from core.ai.llm_config import LLMCallConfig
from core.clients.llm.context_layer import ProjectedPacket, estimate_tools_schema_tokens
from core.clients.llm.messages import messages_to_openai
from core.llm_context.compiler import LLMContextBudgetError
from core.llm_context.documents import (
    DocumentPacket,
    DocumentPlan,
    document_ranges,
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
    """Replay the negotiated plan, including a first packet that exhausted its output."""

    budget: LLMContextBudget
    max_calls: int = Field(ge=1)
    whole: bool = False
    output_ceiling: int = Field(default=0, ge=0)
    schema_tokens: int = Field(ge=0)
    limit: int = Field(gt=0)
    fingerprint: str
    route: str | None

    def profile(self) -> LLMContextProfile:
        return LLMContextProfile(
            mode="off", compaction="off", cache="off", budget=self.budget, document_max_calls=self.max_calls,
            document_strategy="whole" if self.whole else "auto",
        )


@dataclass(frozen=True, slots=True)
class DocumentPart:
    parent_id: str
    receipt: DocumentReceipt
    packet: DocumentPacket
    messages: list[Message]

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
        original = self.receipt.budget.output_reserve_tokens
        output = self.packet.output or original
        if (route != self.receipt.route or schema_tokens != self.packet.schema_tokens
                or limit < self.receipt.limit - (output - original) or policy.budget.output_reserve_tokens != output
                or (output > original and output > self.receipt.output_ceiling)):
            raise LLMContextBudgetError("Document route changed", code="document_changed")
        return self.messages


@dataclass(frozen=True, slots=True)
class CatalogGroup:
    catalog: CatalogProjection
    allowed: frozenset[str]
    rows: list[JsonValue]
    header: bool
    response_format: JsonObject
    schema_tokens: int


@dataclass(slots=True)
class DocumentRun:
    node_id: str
    contract: DocumentContract
    template: str
    variables: JsonObject
    instruction: str
    text: str
    response_format: JsonObject
    plan: DocumentPlan | None = None
    candidate: LLMCallConfig | None = None
    policy: LLMContextProfile | None = None
    schema_tokens: int = 0
    groups: list[CatalogGroup] = field(default_factory=list)
    max_calls: int = 0
    split_output: bool = False

    @classmethod
    def from_messages(
        cls, node_id: str, contract: DocumentContract, template: str, variables: JsonObject,
        messages: list[Message], response_format: JsonObject,
    ) -> "DocumentRun":
        rows = messages_to_openai(messages)
        if len(rows) != 2 or [row["role"] for row in rows] != ["system", "user"]:
            raise ValueError("A document node requires exactly one user message and one system prompt")
        instruction = rows[0]["content"]
        text = rows[1]["content"]
        if not isinstance(instruction, str) or not isinstance(text, str):
            raise ValueError("Document execution requires text")
        return cls(node_id, contract, template, variables, instruction, text, response_format)

    def _render(self, variables: JsonObject) -> str:
        return VariableResolver.render_template(self.template, local_vars=variables)

    def _variants(self) -> Iterable[tuple[str, str]]:
        yield "full", self.instruction
        if self.contract.optional_help:
            yield "compact", self._render(_compact(self.variables, self.contract))

    def _catalogs(self, group: int = -1) -> Iterable[tuple[CatalogProjection, list[JsonValue]]]:
        if group >= 0:
            selected = self.groups[group]
            yield selected.catalog, selected.rows
            return
        if not self.contract.catalogs:
            return
        variables = _compact(self.variables, self.contract)
        for item in self.contract.catalogs:
            rows = variables.get(item.source)
            if not isinstance(rows, list) or not all(
                isinstance(row, dict) and isinstance(row.get("type"), str) for row in rows
            ):
                raise ValueError("Invalid document catalog")
            if rows:
                yield item, rows

    def _projection(self, item: CatalogProjection, rows: list[JsonValue]) -> str:
        # Compact only once per projection. All catalog values are replaced, so avoid copying
        # their optional help when rendering individual ranges.
        variables: JsonObject = {**self.variables, **{c.source: [] for c in self.contract.catalogs}}
        return self._render({**_compact(variables, self.contract), item.source: rows}) + "\n" + self.contract.group_instruction

    def _schema(self) -> tuple[JsonObject, JsonObject, JsonObject]:
        spec = require_json_object(self.response_format["json_schema"], "document.format")
        schema = require_json_object(spec["schema"], "document.schema")
        props = require_json_object(schema["properties"], "document.properties")
        return spec, schema, props

    @staticmethod
    def _columns(value: JsonValue) -> tuple[JsonObject, JsonObject, JsonObject]:
        collection = require_json_object(value, "document.collection")
        row = require_json_object(collection["items"], "document.row")
        columns = require_json_object(row["properties"], "document.columns")
        return collection, row, columns

    def _output_costs(self, item: CatalogProjection, rows: list[JsonValue]) -> list[int]:
        """Estimate one result per type from this deployment's actual JSON contract."""
        _, _, props = self._schema()
        _, _, columns = self._columns(props[item.output])
        sample: JsonObject = dict.fromkeys(columns, "")
        counter = TiktokenTokenCounter()
        costs = [0]
        for entry in rows:
            sample[item.type_field] = require_json_object(entry, "document.type")["type"]
            costs.append(costs[-1] + counter.count_text(json.dumps(sample, ensure_ascii=False, separators=(",", ":"))))
        return costs

    def _groups(
        self, fits: Callable[[str, int, bool], bool],
        work: list[tuple[CatalogProjection, list[JsonValue], list[int]]], output: int,
    ) -> Sequence[tuple[str, int]]:
        groups: list[tuple[str, int]] = []
        for item, rows, costs in work:
            start = 0
            while start < len(rows):
                lo, hi = start, len(rows) + 1
                end = start + 1
                accepted: tuple[str, CatalogGroup] | None = None
                while hi - lo > 1:
                    if end > start + 1 and costs[end] - costs[start] > output:
                        hi = end
                    else:
                        subset = rows[start:end]
                        rendered = self._projection(item, subset)
                        group = self._group(item, subset, header=not groups)
                        if fits(rendered, group.schema_tokens, end == start + 1):
                            lo, accepted = end, (rendered, group)
                        else:
                            hi = end
                    if hi == len(rows) + 1:
                        end = min(len(rows), start + (lo - start) * 2)
                    else:
                        end = (lo + hi) // 2
                if not accepted:
                    raise LLMContextBudgetError("Required catalog entry cannot fit", code="document_catalog")
                require_document_calls(len(groups) + 1, self.max_calls)
                prompt, group = accepted
                groups.append((prompt, group.schema_tokens))
                self.groups.append(group)
                start = lo
        return groups

    def prepare(
        self, candidate: LLMCallConfig | None, policy: LLMContextProfile, limit: int, schema_tokens: int,
    ) -> list[Message] | ProjectedPacket:
        self.groups.clear()
        work = [(item, rows, self._output_costs(item, rows)) for item, rows in self._catalogs()]
        types = sum(len(rows) for _, rows, _ in work)
        self.max_calls = policy.catalog_call_limit(types)
        output = policy.budget.output_reserve_tokens
        self.split_output = types > 1 and sum(costs[-1] for _, _, costs in work) > output
        self.plan = plan_document(
            self.text, instructions=self._variants(), counter=TiktokenTokenCounter(), limit=limit,
            schema_tokens=schema_tokens, max_calls=self.max_calls,
            whole=policy.document_strategy == "whole", records=self.contract.records,
            split_output=self.split_output,
            groups=(lambda fits: self._groups(fits, work, output)) if work else None,
        )
        self.candidate, self.policy, self.schema_tokens = candidate, policy, schema_tokens
        logger.info(
            "llm.document_planned", representation=self.plan.representation,
            original_tokens=self.plan.original_tokens, input_limit=limit, schema_tokens=schema_tokens,
            packet_count=len(self.plan.packets), largest_packet=max(p.tokens for p in self.plan.packets),
        )
        part = self.plan.packets[0]
        require_document_calls(
            self.plan.minimum_calls(reduce=self.contract.summary_key is not None), self.max_calls,
        )
        messages = self.messages(part, self.text[part.start:part.end])
        if part.group >= 0:
            return ProjectedPacket(messages, self.packet_format(part))
        return messages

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
            self.response_format, [(g.catalog.output, sorted(g.allowed)) for g in self.groups], packets,
        ), sort_keys=True, separators=(",", ":")))

    def receipt(self) -> DocumentReceipt:
        if not self.plan or not self.policy:
            raise RuntimeError("Missing document plan")
        return DocumentReceipt(
            budget=self.policy.budget, max_calls=self.max_calls,
            whole=self.policy.document_strategy == "whole",
            output_ceiling=self.policy.budget.output_ceiling,
            schema_tokens=self.schema_tokens, limit=self.plan.limit, fingerprint=self._fingerprint(),
            route=self.candidate.delivery_fingerprint() if self.candidate else None,
        )

    def restore(self, receipt: DocumentReceipt) -> None:
        _ = self.prepare(None, receipt.profile(), receipt.limit, receipt.schema_tokens)
        if self._fingerprint() != receipt.fingerprint:
            raise LLMContextBudgetError("Document plan changed", code="document_changed")

    def refine(self, packet: DocumentPacket, text: str) -> list[DocumentPacket]:
        """Partition output obligations in dependency order before shortening the evidence."""
        if not self.contract.catalogs or not self.plan:
            return []
        work = list(self._catalogs(packet.group))
        if len(work) == 1:
            item, subset = work[0]
            mid = len(subset) // 2
            if not mid:
                return []
            work = [(item, subset[:mid]), (item, subset[mid:])]
        if not work:
            return []
        counter = TiktokenTokenCounter()
        source_cost = counter.count_message({"role": "user", "content": text + packet.suffix})
        children: list[DocumentPacket] = []
        groups: list[CatalogGroup] = []
        header = packet.group < 0 or self.groups[packet.group].header
        for item, subset in work:
            instruction = self._projection(item, subset)
            group = self._group(item, subset, header=header and not groups)
            tokens = counter.count_message({"role": "system", "content": instruction}) + source_cost + group.schema_tokens
            if tokens > self.plan.limit:
                return []
            children.append(DocumentPacket(
                instruction, packet.start, packet.end, len(self.groups) + len(groups), tokens, group.schema_tokens,
                suffix=packet.suffix,
            ))
            groups.append(group)
        self.groups.extend(groups)
        return children

    def packet_format(self, packet: DocumentPacket) -> JsonObject:
        return self.response_format if packet.group < 0 else self.groups[packet.group].response_format

    def _group(self, item: CatalogProjection, rows: list[JsonValue], *, header: bool) -> CatalogGroup:
        """Size the exact schema sent on the wire, including any newly restricted enum."""
        response_format = self.response_format
        allowed = frozenset(str(row["type"]) for row in rows if isinstance(row, dict))
        spec, schema, props = self._schema()
        catalogs = {c.output for c in self.contract.catalogs}
        keep = {item.output}
        if header:
            keep.update(props.keys() - catalogs)
        fields: JsonObject = {k: v for k, v in props.items() if k in keep}
        collection, row, columns = self._columns(fields[item.output])
        kind = require_json_object(columns[item.type_field], "document.type")
        column: JsonObject = {**kind, "enum": sorted(allowed)}
        fields[item.output] = {**collection, "items": {**row, "properties": {**columns, item.type_field: column}}}
        projected: JsonObject = {**schema, "properties": fields}
        required = schema.get("required")
        if isinstance(required, list):
            projected["required"] = [key for key in required if isinstance(key, str) and key in keep]
        fmt: JsonObject = {**response_format, "json_schema": {**spec, "schema": projected}}
        return CatalogGroup(item, allowed, rows, header, fmt, estimate_tools_schema_tokens(None, fmt))

    def project(self, packet: DocumentPacket, result: JsonObject) -> JsonObject:
        """A group cannot issue facts for a different output collection."""
        if not self.groups or packet.group < 0:
            return result
        group = self.groups[packet.group]
        item, allowed = group.catalog, group.allowed
        rows = result[item.output]
        if not isinstance(rows, list):
            raise ValueError("Invalid catalog response")
        projected: JsonObject = {
            item.output: [row for row in rows if isinstance(row, dict) and row.get(item.type_field) in allowed],
        }
        if group.header:
            outputs = {entry.output for entry in self.contract.catalogs}
            projected.update({key: value for key, value in result.items() if key not in outputs})
        return projected

    def reference_packets(
        self, packet: DocumentPacket, source: str, prior: list[tuple[DocumentPacket, JsonObject]], available: int,
    ) -> list[DocumentPacket]:
        """Every pair of candidate endpoints must be visible together, even across catalog pages."""
        if not self.plan or packet.group < 0:
            return []
        target = self.groups[packet.group].catalog
        if target == self.contract.catalogs[0]:
            return []
        # Identities are data, never instructions. A relationship may join different source ranges.
        seen: dict[str, None] = {}
        for previous, result in prior:
            if previous.group < 0 or self.groups[previous.group].catalog == target:
                continue
            for key, fields in self.contract.identities.items():
                rows = result.get(key)
                if isinstance(rows, dict):
                    rows = [rows]
                elif key != self.groups[previous.group].catalog.output or not isinstance(rows, list):
                    continue
                for row in rows:
                    if isinstance(row, dict):
                        ref = {name: row[name] for name in fields}
                        seen[json.dumps(ref, ensure_ascii=False, separators=(",", ":"))] = None
        if not seen:
            return []
        counter = TiktokenTokenCounter()
        fixed = packet.schema_tokens + counter.count_message({"role": "system", "content": packet.instruction})
        room = self.plan.limit - fixed

        def cost(body: str, suffix: str) -> int:
            return counter.count_message({"role": "user", "content": body + suffix})

        def wrap(items: Iterable[str]) -> str:
            return "\n\n<references>\n" + "\n".join(items) + "\n</references>"

        all_refs = wrap(seen)
        total = cost(source, all_refs)
        if total <= room:
            return [replace(packet, tokens=fixed + total, suffix=all_refs)]

        # Size pages for two sets of endpoints and the original source. If a pair alone
        # needs more space, re-partition the source exactly for that pair below.
        overhead = cost("", wrap([]))
        lengths = [counter.count_text(json.dumps(ref, ensure_ascii=False)) + 1 for ref in seen]
        target_size = max(max(lengths), (room - cost(source, wrap([]))) // 2, (room - overhead) // 4)
        pages: list[list[str]] = [[]]
        size = 0
        for line, length in zip(seen, lengths, strict=True):
            if size + length > target_size:
                pages.append([])
                size = 0
            pages[-1].append(line)
            size += length
        require_document_calls(max(1, len(pages) * (len(pages) - 1) // 2), available)
        packets: list[DocumentPacket] = []
        batches = (wrap([*a, *b]) for a, b in combinations(pages, 2)) if len(pages) > 1 else (all_refs,)
        for suffix in batches:
            def fits(text: str, extra: str = suffix) -> bool:
                return cost(text, extra) <= room

            for start, end in document_ranges(source, fits, available - len(packets), records=self.contract.records):
                packets.append(replace(
                    packet, start=packet.start + start, end=packet.start + end, suffix=suffix,
                    tokens=fixed + cost(source[start:end], suffix),
                ))
        return packets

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

    catalogs = {item.output for item in contract.catalogs}
    result: JsonObject = {item.output: [] for item in contract.catalogs}
    # Fold catalog arrays once. Re-indexing every preceding batch is quadratic.
    for key in result:
        values = [row for part in parts if isinstance(rows := part.get(key), list) for row in rows]
        result[key] = combine([], values, key)
    for part in parts:
        for key, value in part.items():
            if key in catalogs:
                continue
            result[key] = combine(result.get(key), value, key)
    return result
