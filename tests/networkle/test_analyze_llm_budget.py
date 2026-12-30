"""Production template, real schema and real compiler. Synthetic, non-sensitive data only."""

from __future__ import annotations

import json
from itertools import combinations
from pathlib import Path

import pytest
from pydantic import BaseModel

from apps.flows.src.runtime.documents import (
    DocumentContract,
    DocumentPart,
    DocumentReceipt,
    DocumentRun,
    merge_document_rows,
)
from apps.networkle.di import NetworkleDi
from apps.networkle.models.api import AIExtractedEntity
from apps.networkle.models.entity_type import EntityType
from apps.networkle.models.relationship_type import RelationshipType
from apps.networkle.services.entity_service import EntityService
from core.ai.llm_config import LLMCallConfig, router_connection_id
from core.clients.llm.client import LLMClient
from core.clients.llm.context_layer import prepare_messages_for_context_layer
from core.clients.llm.messages import messages_to_openai, normalize_messages
from core.llm_context import LLMContextBudgetError, LLMContextProfile, TiktokenTokenCounter
from core.llm_context.documents import DocumentPacket, execute_document
from core.llm_context.resolver import resolve_llm_context_policy
from core.types import JsonObject, require_json_object
from core.variables import VariableResolver
from tests.fixtures.llm_runtime import make_test_cooldowns
from tests.fixtures.openai_emulator import OpenAIEmulator, sse_text


class _AnalyzeNode(BaseModel):
    output_schema_file: str
    prompt: str
    local_variables: JsonObject
    llm_context: JsonObject


BUNDLE = Path("apps/flows/bundles/networkle")
NODE = _AnalyzeNode.model_validate(
    json.loads((BUNDLE / "flow.json").read_text())["branches"]["analyze"]["nodes"]["main"],
)
FORMAT: JsonObject = {
    "type": "json_schema",
    "json_schema": {
        "name": "structured_response", "strict": True,
        "schema": json.loads((BUNDLE / NODE.output_schema_file).read_text()),
    },
}


def _job(text: str, *, help_size: int = 30, links: int = 42) -> DocumentRun:
    types = [
        EntityType(
            company_id="budget", namespace="default", type_id=f"type_{index}", name="Type",
            prompt=f"Сохрани все даты. Маркер {index}.", extractable=True,
            required_fields={
                f"field_{k}": {
                    "type": "enum", "label": "Статус", "values": ["open", "closed"],
                    "description": "Справка " * help_size,
                } for k in range(5 if index else 4)
            },
            optional_fields={},
        ) for index in range(8)
    ]
    link_rows = [
        RelationshipType(company_id="budget", type_id=f"link_{i}", name="Link", prompt=f"A → B. Правило {i}.")
        for i in range(links)
    ]
    variables: JsonObject = {
        **EntityService.analysis_catalog(types, link_rows, None, None),
        "interface_language_name": "русском", "interface_language_code": "ru",
        "known_entities": [{"type": "member", "name": "Автор", "entity_id": "member-01"}],
    }
    template = (BUNDLE / NODE.prompt).read_text()
    system = VariableResolver.render_template(template, local_vars=variables)
    contract = DocumentContract.model_validate(NODE.local_variables["document_contract"])
    return DocumentRun("main", contract, template, variables, system, text, FORMAT)


def _policy() -> LLMContextProfile:
    return resolve_llm_context_policy(node=NODE.llm_context)


@pytest.mark.asyncio
async def test_real_analyze_contract_replans_original_for_every_candidate() -> None:
    text = ("Дата встречи 01.04.2030. " * 400)[:8052]
    job = _job(text)
    original = json.dumps(job.variables, ensure_ascii=False)
    messages = normalize_messages([{"role": "system", "content": job.instruction}, {"role": "user", "content": text}])
    with pytest.raises(LLMContextBudgetError):
        _ = await prepare_messages_for_context_layer(
            messages, response_format=FORMAT, llm_context=_policy(),
            model_context_length=12288, non_reasoning_output_cap=1024,
        )
    for window, representation in [(12288, "compact"), (128000, "full"), (12288, "compact")]:
        result = await prepare_messages_for_context_layer(
            messages, response_format=FORMAT, llm_context=_policy(),
            model_context_length=window, output_token_reserve=2400, packet_factory=job.prepare,
            candidate=LLMCallConfig(model=f"arbitrary-{window}", context_length=window),
        )
        assert job.plan and job.plan.representation == representation
        assert len(job.plan.packets) == 1
        assert job.plan.limit == window - 2400 - 256
        assert result.openai_messages[1] == {"role": "user", "content": text}
        assert result.openai_messages == messages_to_openai(result.messages)
        prompt = str(result.openai_messages[0]["content"])
        assert ("Справка" in prompt) == (representation == "full")
        assert all(f"Маркер {i}." in prompt for i in range(8))
        assert all(f"Правило {i}." in prompt for i in range(42))
        assert "member-01" in prompt and "closed" in prompt and "→" in prompt
        assert prompt.count("[обязательное]") == 39
        assert job.plan.packets[0].tokens == sum(
            TiktokenTokenCounter().count_message(row) for row in result.openai_messages
        ) + job.schema_tokens
        assert job.schema_tokens > 300
        assert json.dumps(job.variables, ensure_ascii=False) == original


def test_catalog_groups_are_complete_and_do_not_leak_into_each_other() -> None:
    job = _job("Документ " * 60, help_size=0)
    _ = job.prepare(None, _policy(), 2450, 411)
    assert job.plan and job.plan.representation == "groups"
    prompts = {p.group: p.instruction for p in job.plan.packets}
    for i in range(8):
        assert sum(f"Маркер {i}." in prompt for prompt in prompts.values()) == 1
    for i in range(42):
        assert sum(f"Правило {i}." in prompt for prompt in prompts.values()) == 1
    for key in prompts:
        assert "".join(
            job.text[p.start:p.end] for p in job.plan.packets if p.group == key
        ) == job.text


@pytest.mark.asyncio
async def test_large_catalog_covers_every_type_once_with_entire_source_and_explicit_limit_wins() -> None:
    source = "Первая строка.\nКонтракт 87, Анна и ООО Плюс. Последняя строка."
    job = _job(source, help_size=0, links=1024)
    profile = _policy()
    profile.budget.output_reserve_tokens = 640
    _ = job.prepare(None, profile, 3400, 411)
    receipt = job.receipt()
    assert job.plan and job.plan.representation == "groups"
    assert 24 < len(job.plan.packets) < receipt.max_calls
    restored = _job(source, help_size=0, links=1024)
    restored.restore(DocumentReceipt.model_validate_json(receipt.model_dump_json()))
    assert restored.plan == job.plan and restored.groups == job.groups
    counter = TiktokenTokenCounter()
    seen: set[str] = set()

    async def generate(part: DocumentPacket, text: str, ordinal: int) -> JsonObject:
        group = job.groups[part.group]
        assert text == source
        assert seen.isdisjoint(group.allowed)
        seen.update(group.allowed)
        if group.catalog.output == "relationships":
            assert "type_0" not in part.instruction
        assert part.tokens == part.schema_tokens + sum(
            counter.count_message(message) for message in messages_to_openai(job.messages(part, text))
        ) <= 3400
        return {group.catalog.output: [{group.catalog.type_field: name} for name in sorted(group.allowed)]}

    parts = await execute_document(
        job.text, job.plan, counter=counter, schema_tokens=411, max_calls=receipt.max_calls, generate=generate,
    )
    assert seen == {f"type_{i}" for i in range(8)} | {f"link_{i}" for i in range(1024)}
    assert len(parts) == len(job.groups)
    with pytest.raises(LLMContextBudgetError) as err:
        _ = job.prepare(None, profile.model_copy(update={"document_max_calls": 24}), 3400, 411)
    assert err.value.code == "document_calls"


def test_references_cover_cross_page_pairs_without_losing_source_or_leaking_attributes() -> None:
    job = _job("Анна заключила договор с компанией X.", help_size=0)
    _ = job.prepare(None, _policy(), 2450, 411)
    assert job.plan
    first, last = job.plan.packets[0], job.plan.packets[-1]
    names = [f"Компания {index:03d}" for index in range(100)]
    prior: JsonObject = {
        "note": {"name": "Договор", "entity_type": "note"},
        "entities": [{"entity_type": "type_0", "name": name, "private": "do not send"} for name in names],
    }
    packets = job.reference_packets(last, job.text, [(first, prior)], 100)
    assert len(packets) > 1
    together: set[tuple[str, str]] = set()
    counter = TiktokenTokenCounter()
    for part in packets:
        assert part.start == 0 and part.end == len(job.text)
        assert "do not send" not in part.suffix
        assert part.tokens == part.schema_tokens + sum(
            counter.count_message(message) for message in messages_to_openai(job.messages(part, job.text + part.suffix))
        ) <= 2450
        group = [json.loads(row)["name"] for row in part.suffix.strip().splitlines()[1:-1]]
        together.update(combinations(group, 2))
    assert together == set(combinations(["Договор", *names], 2))
    with pytest.raises(LLMContextBudgetError) as err:
        _ = job.reference_packets(last, job.text, [(first, prior)], 1)
    assert err.value.code == "document_calls"


def test_output_capacity_alone_can_partition_an_otherwise_small_request() -> None:
    job = _job("Договор с компанией X.", help_size=0)
    profile = _policy()
    profile.budget.output_reserve_tokens = 512
    _ = job.prepare(None, profile, 128000, 411)
    assert job.plan and job.plan.original_tokens < job.plan.limit
    assert job.split_output and job.plan.representation == "groups"
    assert len(job.plan.packets) > 2
    assert all(packet.start == 0 and packet.end == len(job.text) for packet in job.plan.packets)
    assert sum(group.header for group in job.groups) == 1
    assert job.max_calls == profile.after_attempts(3).catalog_call_limit(50) + 3
    _ = job.prepare(None, _policy(), 128000, 411)
    assert job.plan and len(job.plan.packets) == 1 and not job.split_output


def test_catalog_filters_are_the_real_projection() -> None:
    rows = [EntityType(
        company_id="budget", namespace="default", type_id=name, name=name, prompt=name, extractable=True,
        required_fields={}, optional_fields={},
    ) for name in ("lead", "deal")]
    links = [RelationshipType(company_id="budget", type_id=name, name=name, prompt=name) for name in ("a", "b")]
    catalog = EntityService.analysis_catalog(rows, links, ["lead"], ["b"])
    assert catalog["relationship_types"] == [{"type": "b", "prompt": "b"}]
    assert "lead" in str(catalog) and "deal" not in str(catalog)
    assert EntityService.analysis_catalog(rows, links, [], []) == {"entity_types": [], "relationship_types": []}
    rows[0].prompt = None
    rows[1].extractable = False
    allowed = EntityService.analysis_catalog(rows, links, None, [])
    assert "lead" in str(allowed) and "deal" not in str(allowed)


def test_merge_unions_facts_and_does_not_duplicate_edges_or_mutate_source() -> None:
    contract = DocumentContract.model_validate(NODE.local_variables["document_contract"])
    entity = {"entity_type": "person", "name": "Анна"}
    edge = {"source_type": "person", "source_name": "Анна", "target_type": "company", "target_name": "Б", "relationship_type": "works_for"}
    parts = [require_json_object({
        "note": {"description": key}, "entities": [{**entity, "attributes": {key: key}}],
        "relationships": [edge], "metadata": {"key_topics": [key]},
    }, "test") for key in ["a", "b"]]
    before = json.dumps(parts)
    joined = merge_document_rows(parts, contract)
    assert joined["entities"] == [{**entity, "attributes": {"a": "a", "b": "b"}}]
    assert joined["relationships"] == [edge]
    assert joined["note"] == {"description": "a\nb"}
    assert joined["metadata"] == {"key_topics": ["a", "b"]}
    assert before == json.dumps(parts)


def test_catalog_dependency_order_and_evidence_stay_in_user_data() -> None:
    job = _job("Анна работает в компании X.", help_size=0)
    _ = job.prepare(None, _policy(), 2450, 411)
    assert job.plan and job.plan.representation == "groups"
    first = job.plan.packets[0]
    last = job.plan.packets[-1]
    assert job.groups[first.group].catalog.output == "entities"
    assert job.groups[last.group].catalog.output == "relationships"
    my_type = sorted(job.groups[first.group].allowed)[0]
    other_type = sorted(set(f"type_{i}" for i in range(8)) - job.groups[first.group].allowed)[0]
    item: JsonObject = {"entity_type": my_type, "name": "Анна", "description": "private text"}
    result = job.project(first, {
        "entities": [item, {**item, "entity_type": other_type}], "relationships": ["unexpected"],
    })
    assert result == {"entities": [item]}
    assert job.project(last, {"entities": [item], "relationships": []}) == {"relationships": []}
    page, = job.reference_packets(last, job.text, [(first, result)], 1)
    augmented = job.text + page.suffix
    assert augmented.startswith(job.text + "\n\n<references>")
    assert "Анна" in augmented and "private text" not in augmented
    wire = messages_to_openai(job.messages(last, augmented))
    assert "Анна" not in str(wire[0]["content"])
    assert last.schema_tokens + sum(TiktokenTokenCounter().count_message(row) for row in wire) <= job.plan.limit
    _ = job.prepare(None, _policy(), 128000, 411)
    assert not job.groups
    assert job.project(first, {"entities": [item]}) == {"entities": [item]}


def test_namesakes_with_distinct_attributes_remain_separate() -> None:
    contract = DocumentContract.model_validate(NODE.local_variables["document_contract"])
    rows: list[JsonObject] = [
        {"entity_type": "person", "name": "Анна", "attributes": {"email": value}}
        for value in ("one@example.org", "two@example.org")
    ]
    parts: list[JsonObject] = [{"entities": [row]} for row in [*rows, rows[1]]]
    assert merge_document_rows(parts, contract)["entities"] == rows


@pytest.mark.asyncio
async def test_untrusted_subtypes_enum_and_merge_targets_cannot_override_catalog(networkle_di: NetworkleDi) -> None:
    service = networkle_di.entity_service
    definition = EntityType(
        company_id="budget", namespace="default", type_id="lead", name="Lead", extractable=True,
        required_fields={}, optional_fields={"stage": {"type": "enum", "values": ["open", "closed"]}},
    )
    entity = AIExtractedEntity.model_validate(service._normalize_entity_payload({
        "entity_type": "lead", "name": "Customer", "attributes": {"stage": "invented", "amount": "7"},
        "dedup_existing_id": "untrusted", "dedup_action": "merge", "draft_entity_id": "untrusted",
    }))
    assert entity.draft_entity_id is None and entity.dedup_action is None and entity.dedup_existing_id is None
    assert service._admit_extraction(entity, {"lead": definition})
    assert entity.attributes == {"amount": "7"}
    entity.entity_subtype = "hidden"
    assert not service._admit_extraction(entity, {"lead": definition})


@pytest.mark.parametrize("change", ["text", "template", "contract", "instruction"])
def test_resume_requires_identical_document_and_group_boundaries(change: str) -> None:
    job = _job("План 2030. " * 90, help_size=0)
    _ = job.prepare(None, _policy(), 2450, 411)
    receipt = job.receipt()
    assert receipt is not None
    wire = receipt.model_dump_json()
    assert "План 2030" not in wire and "Маркер" not in wire
    copy = _job(job.text, help_size=0)
    copy.restore(DocumentReceipt.model_validate_json(wire))
    assert copy.groups == job.groups and copy.plan == job.plan
    if change == "text":
        copy.text = copy.text.replace("2030", "2031", 1)
    elif change == "template":
        copy.template += "!"
    elif change == "contract":
        copy.contract.group_instruction += "A"
    else:
        copy.variables["interface_language_name"] = "english"
    with pytest.raises(LLMContextBudgetError) as error:
        copy.restore(receipt)
    assert error.value.code == "document_changed"


@pytest.mark.parametrize("change", ["key", "url", "window", "input", "output", "schema", "limit", "missing"])
def test_resume_is_bound_to_deployment_and_budget(change: str) -> None:
    candidate = LLMCallConfig(provider="example", model="chat", context_length=4096).with_connection(
        "opaque-test-generation", base_url="https://example.invalid",
    )
    job = _job("Данные " * 200, help_size=0)
    policy = _policy()
    _ = job.prepare(candidate, policy, 2450, 411)
    receipt = job.receipt()
    assert receipt and job.plan
    assert "opaque-test-generation" not in receipt.model_dump_json()
    assert "example.invalid" not in receipt.model_dump_json()
    packet = job.plan.packets[1]
    part = DocumentPart("parent", receipt, packet, job.messages(packet, job.text[packet.start:packet.end]))
    assert part.prepare(candidate.model_copy(), receipt.profile(), 2450, packet.schema_tokens) == part.messages
    altered = {
        "key": candidate.with_connection("rotated", base_url=candidate.base_url),
        "url": candidate.with_connection(candidate.connection_id, base_url="https://other.invalid"),
        "window": candidate.model_copy(update={"context_length": 8192}),
        "input": candidate.model_copy(update={"input_token_limit": 3200}),
        "output": candidate.model_copy(update={"output_token_limit": 2048}),
        "missing": None,
    }.get(change, candidate)
    with pytest.raises(LLMContextBudgetError) as error:
        _ = part.prepare(altered, receipt.profile(), 2449 if change == "limit" else 2450, packet.schema_tokens - int(change == "schema"))
    assert error.value.code == "document_changed"



@pytest.mark.asyncio
async def test_real_transport_keeps_admitted_route_after_reranking_and_stops_on_drift(
    openai_api: OpenAIEmulator,
) -> None:
    def choice(name: str) -> LLMCallConfig:
        return LLMCallConfig(
            provider="openai", model=name, context_length=8192, supported_parameters=frozenset({"json_schema"}),
        ).with_connection(router_connection_id("openai", "test-key"), base_url=openai_api.base_url)

    original = choice("first-deployment")
    other = choice("other-deployment")
    client = LLMClient(
        model="auto", llm_provider="openai", base_url=openai_api.base_url, candidates=[original],
        connection_id=original.connection_id, cooldowns=make_test_cooldowns(),
    )
    job = _job("Документ " * 4500, help_size=0)
    messages = normalize_messages([{"role": "system", "content": job.instruction}, {"role": "user", "content": job.text}])
    openai_api.models["first-deployment"] = sse_text('{"n":1}')
    _ = [e async for e in client.stream(
        messages, max_tokens=1024, llm_context=_policy(), response_format=FORMAT,
        packet_factory=job.prepare, flow_turn=openai_api.turn(),
    )]
    receipt = job.receipt()
    assert receipt and job.plan
    packet = job.plan.packets[1]
    part = DocumentPart("parent", receipt, packet, job.messages(packet, job.text[packet.start:packet.end]))

    async def resume() -> None:
        _ = [event async for event in client.stream(
            part.messages, max_tokens=1024, llm_context=receipt.profile(), response_format=job.packet_format(packet),
            packet_factory=part.prepare, flow_turn=openai_api.turn(),
        )]

    client.static_candidates = (other, original)
    await resume()
    client.static_candidates = (other, original.model_copy(update={"context_length": 10000}))
    with pytest.raises(LLMContextBudgetError) as error:
        await resume()
    assert error.value.code == "document_changed"
    assert [row.model for row in openai_api.requests] == ["first-deployment", "first-deployment"]
    assert openai_api.requests[1].body["messages"] == messages_to_openai(part.messages)


def test_output_refinement_survives_restart_and_partitions_only_the_exhausted_catalog() -> None:
    job = _job("Документ " * 60, help_size=0)
    _ = job.prepare(None, _policy(), 11008, 411)
    receipt = job.receipt()

    def refine(job: DocumentRun) -> list[JsonObject]:
        assert job.plan and len(job.plan.packets) == 1
        root, = job.plan.packets
        left, right = job.refine(root, job.text)
        assert job.groups[left.group].catalog.output == "entities"
        assert job.groups[right.group].catalog.output == "relationships"
        link_a, link_b = job.refine(right, job.text)
        a = job.groups[link_a.group].allowed
        b = job.groups[link_b.group].allowed
        assert a.isdisjoint(b) and a | b == job.groups[right.group].allowed
        assert len(a) == len(b) == 21
        formats = [job.packet_format(part) for part in (left, link_a, link_b)]
        for idx, fmt in enumerate(formats):
            schema = require_json_object(require_json_object(fmt["json_schema"])["schema"])
            properties = require_json_object(schema["properties"])
            if idx == 0:
                assert "entities" in properties and "note" in properties and "relationships" not in properties
            else:
                assert set(properties) == {"relationships"}
        return formats

    original = json.dumps(FORMAT, sort_keys=True)
    formats = refine(job)
    restored = _job(job.text, help_size=0)
    restored.restore(receipt)
    assert refine(restored) == formats
    assert json.dumps(FORMAT, sort_keys=True) == original


@pytest.mark.asyncio
async def test_first_input_group_uses_its_own_output_schema_on_the_wire(openai_api: OpenAIEmulator) -> None:
    candidate = LLMCallConfig(
        provider="openai", model="grouped", context_length=3220, supported_parameters=frozenset({"json_schema"}),
        output_token_limit=512,
    ).with_connection(router_connection_id("openai", "test-key"), base_url=openai_api.base_url)
    client = LLMClient(
        model="auto", llm_provider="openai", base_url=openai_api.base_url, candidates=[candidate],
        connection_id=candidate.connection_id, cooldowns=make_test_cooldowns(),
    )
    job = _job("Документ " * 60, help_size=0)
    messages = normalize_messages([{"role": "system", "content": job.instruction}, {"role": "user", "content": job.text}])
    openai_api.models["grouped"] = sse_text('{"entities":[]}')
    _ = [e async for e in client.stream(
        messages, llm_context=_policy(), response_format=FORMAT,
        packet_factory=job.prepare, flow_turn=openai_api.turn(),
    )]
    assert job.plan and job.plan.representation == "groups"
    request, = openai_api.requests
    assert request.body["max_tokens"] == 512
    assert request.body["response_format"] == job.packet_format(job.plan.packets[0])
    assert request.body["response_format"] != FORMAT
