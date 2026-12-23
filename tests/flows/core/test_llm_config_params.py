"""Параметры NodeLLMConfig для billing / stream."""

import pytest
from pydantic import ValidationError

from apps.flows.src.models.node_config import NodeLLMConfig
from apps.flows.src.models.resource import LLMResourceConfig, LLMResourcePatch
from tests.fixtures.llm_runtime import make_test_llm_runtime, production_llm_env


def test_node_sampling_reaches_real_candidate_without_key():
    config = NodeLLMConfig(
        provider="openai", model="example", top_p=0.9, seed=42, reasoning_effort="low",
        extra_request_body={"temperature": 0.01, "custom": True},
    ).with_connection("a" * 64, base_url="https://company.example.test/v1")
    with production_llm_env():
        client = make_test_llm_runtime().client_from_call_config(config, cost_origin="company")
    candidate, = client.static_candidates
    assert candidate.top_p == 0.9 and candidate.seed == 42
    assert candidate.reasoning_effort == "low"
    assert candidate.extra_request_body == config.extra_request_body
    assert candidate.connection_id == config.connection_id and candidate.base_url == config.base_url
    assert not {"api_key", "base_url", "folder_id", "connection_id"}.intersection(config.model_dump())
    restored = NodeLLMConfig.model_validate_json(config.model_dump_json())
    assert restored.connection_id is None and restored.base_url is None


def test_node_llm_config_extra_must_be_object():
    with pytest.raises(ValidationError):
        NodeLLMConfig(extra_request_body=[])


def test_node_llm_config_does_not_infer_a_provider():
    ov = NodeLLMConfig.model_validate({"model": "openrouter:openai/gpt-4o"})
    assert ov.provider is None
    assert ov.model == "openrouter:openai/gpt-4o"
    assert ov.model_choice == "incomplete"


def test_node_llm_config_no_split_vendor_slash():
    ov = NodeLLMConfig.model_validate({"model": "openai/gpt-4o"})
    assert ov.provider is None
    assert ov.model == "openai/gpt-4o"


@pytest.mark.parametrize("schema", [NodeLLMConfig, LLMResourceConfig, LLMResourcePatch])
@pytest.mark.parametrize("field", ["api_key", "base_url", "folder_id", "extra_request_headers", "connection_id"])
def test_graph_rejects_transport_overrides(schema, field):
    choice = {"provider": "openai", "model": "example"}
    supplied = {**choice, field: "@var:ref"}
    for invalid in (supplied, {**choice, "fallback_models": [supplied]}):
        with pytest.raises(ValidationError, match="extra_forbidden"):
            schema.model_validate(invalid)
