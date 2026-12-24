"""Типизированный merge ресурсов: flow/skill/node карты, shared+patch, LLM deep-merge."""

import pytest
from pydantic import ValidationError

from apps.flows.src.models import ResourceType
from apps.flows.src.models.node_config import NodeLLMConfig
from apps.flows.src.models.resource import LLMResourceConfig, LLMResourcePatch, ResourceMapInput
from apps.flows.src.resources.merge import (
    merge_flow_skill_node_resource_maps,
    merge_shared_definition_config_with_patch,
)
from apps.flows.src.resources.merge_llm import (
    merge_llm_resource_config_with_patch,
    merge_llm_resource_into_node_config,
)
from core.ai.providers.specs import LINNEX_LLM_FREE_MODEL, LINNEX_LLM_PROVIDER
from core.ai.requirements import LLMSelection
from core.types import JsonObject


@pytest.mark.parametrize("models", [["primary"], ["backup", "backup"]])
def test_duplicate_reserves_are_rejected_after_inheritance(models: list[str]) -> None:
    base = LLMResourceConfig(provider="openai", model="primary")
    with pytest.raises(ValidationError, match="repeats an earlier route"):
        _ = merge_llm_resource_config_with_patch(base, {
            "fallback_models": [{"provider": "openai", "model": model} for model in models],
        })


@pytest.mark.parametrize(("provider", "model", "kind"), [
    (LINNEX_LLM_PROVIDER, LINNEX_LLM_FREE_MODEL, "free"),
    ("openrouter", "lab/model:free", "fixed"),
])
def test_chat_node_and_resource_preserve_the_same_explicit_choice(provider: str, model: str, kind: str) -> None:
    selection = LLMSelection(provider=provider, model=model)
    values = selection.model_dump(mode="json")
    base = LLMResourceConfig(provider="openai", model="base")
    resource = merge_llm_resource_config_with_patch(base, values)
    node = merge_llm_resource_into_node_config(base, NodeLLMConfig.model_validate(values))
    assert selection.model_choice == node.model_choice == resource.model_choice == kind
    assert (resource.provider, resource.model) == (node.provider, node.model) == (provider, model)
    assert LLMResourcePatch().model_choice == NodeLLMConfig().model_choice == "inherit"
    with pytest.raises(ValidationError):
        _ = LLMSelection.model_validate({"model": model})


@pytest.mark.parametrize(
    "flow,skill,node,key,expected_resource_id",
    [
        (
            {"a": {"resource_id": "f"}},
            {"a": {"resource_id": "s"}},
            {},
            "a",
            "s",
        ),
        (
            {"a": {"resource_id": "f"}},
            {},
            {"a": {"resource_id": "n"}},
            "a",
            "n",
        ),
        (
            {"a": {"resource_id": "f"}, "b": {"resource_id": "bf"}},
            {"a": {"resource_id": "s"}},
            {"b": {"resource_id": "bn"}},
            "a",
            "s",
        ),
    ],
)
def test_merge_flow_skill_node_resource_maps_last_layer_wins(
    flow: ResourceMapInput,
    skill: ResourceMapInput,
    node: ResourceMapInput,
    key: str,
    expected_resource_id: str,
) -> None:
    merged = merge_flow_skill_node_resource_maps(flow, skill, node)
    item = merged[key]
    assert isinstance(item, dict) and item["resource_id"] == expected_resource_id


def test_merge_llm_patch_deep_merges_extra_request_body() -> None:
    base = LLMResourceConfig(
        provider="openrouter",
        model="openai/gpt-4o-mini",
        temperature=0.2,
        extra_request_body={"metadata": {"a": 1}, "top": {"x": 1}},
    )
    out = merge_llm_resource_config_with_patch(
        base,
        {"extra_request_body": {"metadata": {"b": 2}, "other": True}},
    )
    assert out.extra_request_body == {
        "metadata": {"a": 1, "b": 2},
        "top": {"x": 1},
        "other": True,
    }


@pytest.mark.parametrize("field", ["extra_request_headers", "connection_id"])
def test_resource_patch_rejects_transport_overrides(field: str) -> None:
    with pytest.raises(ValidationError, match="extra_forbidden"):
        _ = LLMResourcePatch.model_validate({field: {"X-Test": "ignored"}})


def test_llm_resource_patch_accepts_sampling_fields() -> None:
    patch = LLMResourcePatch.model_validate({"top_p": 0.9})
    assert patch.top_p == 0.9


def test_merge_shared_llm_rejects_unknown_patch_field() -> None:
    base: JsonObject = {
        "provider": "openrouter",
        "model": "openai/gpt-4o-mini",
        "temperature": 0.2,
    }
    with pytest.raises(ValidationError):
        _ = merge_shared_definition_config_with_patch(
            ResourceType.LLM,
            base,
            {"unknown_sampling_field": 0.5},
        )


def test_merge_shared_llm_applies_typed_patch() -> None:
    base: JsonObject = {
        "provider": "openrouter",
        "model": "openai/gpt-4o-mini",
        "temperature": 0.2,
        "extra_request_body": {"a": {"x": 1}},
    }
    out = merge_shared_definition_config_with_patch(
        ResourceType.LLM,
        base,
        {"temperature": 0.4, "extra_request_body": {"a": {"y": 2}}},
    )
    assert out["temperature"] == 0.4
    assert out["extra_request_body"] == {"a": {"x": 1, "y": 2}}


def test_node_inherits_model_and_merges_request_without_changing_resource() -> None:
    base = LLMResourceConfig(
        provider="mock",
        model="mock-gpt-4",
        temperature=0.1,
        extra_request_body={"k": {"a": 1, "b": 2}},
    )
    node = NodeLLMConfig(
        llm_resource_key="shared",
        temperature=0.0,
        extra_request_body={"k": {"b": None, "node_id": "id"}},
    )
    out = merge_llm_resource_into_node_config(base, node)
    assert (out.provider, out.model) == (base.provider, base.model)
    assert out.llm_resource_key is None
    assert out.temperature == 0.0
    assert out.extra_request_body == {"k": {"a": 1, "b": None, "node_id": "id"}}
    assert base.extra_request_body == {"k": {"a": 1, "b": 2}}


def test_merge_shared_files_shallow_then_validates() -> None:
    base: JsonObject = {
        "bucket": "my-bucket",
        "prefix": "p1",
        "region": "us-east-1",
    }
    out = merge_shared_definition_config_with_patch(
        ResourceType.FILES,
        base,
        {"prefix": "p2"},
    )
    assert out["prefix"] == "p2"
    assert out["bucket"] == "my-bucket"


def test_merge_shared_llm_context_deep_merges_nested_patch() -> None:
    out = merge_shared_definition_config_with_patch(
        ResourceType.LLM_CONTEXT,
        {"profile": "agent", "retrieval": {"top_k": 24, "rerank": True}},
        {"retrieval": {"rerank": False}, "cache": "provider_hints"},
    )

    assert out == {
        "profile": "agent",
        "retrieval": {"top_k": 24, "rerank": False},
        "cache": "provider_hints",
    }


def test_merge_shared_rag_resource_deep_merges_filters_and_search_options() -> None:
    out = merge_shared_definition_config_with_patch(
        ResourceType.RAG,
        {
            "namespace": "kb",
            "default_top_k": 8,
            "filters": {"tenant": "acme"},
            "search_options": {
                "channels": {"semantic": True, "lexical": False},
                "rerank": False,
            },
        },
        {
            "filters": {"collection_id": "support"},
            "search_options": {"rerank": True},
        },
    )

    assert out == {
        "namespace": "kb",
        "provider": "pgvector",
        "default_top_k": 8,
        "filters": {"tenant": "acme", "collection_id": "support"},
        "search_options": {
            "channels": {"semantic": True, "lexical": False},
            "rerank": True,
        },
    }


def test_merge_shared_data_table_is_shallow() -> None:
    out = merge_shared_definition_config_with_patch(
        ResourceType.DATA_TABLE,
        {"file_id": "file-a"},
        {"file_id": "file-b"},
    )
    assert out == {"file_id": "file-b"}


def test_unrelated_patch_preserves_explicit_null_temperature() -> None:
    base = LLMResourceConfig(provider="mock", model="mock-gpt-4", temperature=None)
    merged = merge_llm_resource_config_with_patch(base, {"max_tokens": 25})
    assert merged.temperature is None
    assert merged.max_tokens == 25


@pytest.mark.parametrize("provider, model", [
    ("linnex_llm", None), (None, "auto"), ("openrouter", None), (None, "incomplete"),
])
def test_partial_identity_cannot_borrow_the_missing_field_from_a_resource(
    provider: str | None, model: str | None,
) -> None:
    base = LLMResourceConfig(provider="openrouter", model="approved")
    node = NodeLLMConfig(provider=provider, model=model, allow_model_selection=True)
    assert node.model_choice == "incomplete"
    with pytest.raises(ValueError, match="requires both"):
        _ = merge_llm_resource_into_node_config(base, node)
    with pytest.raises(ValueError, match="requires both"):
        _ = merge_llm_resource_config_with_patch(base, {"provider": provider, "model": model})


def test_resource_connection_stays_bound_to_its_destination() -> None:
    base = LLMResourceConfig(provider="openai", model="first", extra_request_body={"vendor_option": True})
    with pytest.raises(ValueError, match="separate LLM resource"):
        _ = merge_llm_resource_into_node_config(base, NodeLLMConfig(provider="openrouter", model="second"))
    with pytest.raises(ValueError, match="extra_forbidden"):
        _ = merge_llm_resource_config_with_patch(base, {"base_url": "https://another.example.test/v1"})
    switched = merge_llm_resource_config_with_patch(base, {"provider": "openai", "model": "second"})
    assert switched.extra_request_body == base.extra_request_body and switched.model == "second"
    plain = LLMResourceConfig(provider="openai", model="first", temperature=0.25)
    other = merge_llm_resource_into_node_config(plain, NodeLLMConfig(provider="openrouter", model="second"))
    assert other.provider == "openrouter" and other.model == "second" and other.temperature == 0.25


def test_only_unset_choice_delegates_to_the_pinned_resource() -> None:
    base = LLMResourceConfig(provider="openrouter", model="approved")
    node = NodeLLMConfig()
    assert node.model_choice == "inherit"
    merged = merge_llm_resource_into_node_config(base, node)
    assert merged.model_choice == "fixed" and merged.model == "approved"
    free = merge_llm_resource_into_node_config(base, NodeLLMConfig(provider="linnex_llm", model="free"))
    assert free.model_choice == "free"
