"""Чистая валидация моделей для настроек fallback LLM."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from apps.flows.realtime.code_operations import _build_node_config
from apps.flows.src.models.code_api import ExecuteRequest
from apps.flows.src.models.node_config import NodeConfig, NodeLLMConfig, NodeType
from apps.flows.src.models.resource import LLMResourceConfig, LLMResourcePatch


@pytest.mark.parametrize("config_type", [NodeLLMConfig, LLMResourceConfig, LLMResourcePatch])
@pytest.mark.parametrize(("provider", "model"), [("", ""), (" openai", "gpt-4o"), ("linnex_llm", "free ")])
def test_model_ids_are_not_normalized(config_type, provider: str, model: str) -> None:
    with pytest.raises(ValidationError):
        config_type(provider=provider, model=model)


def test_node_llm_config_accepts_and_normalizes_fallback_models() -> None:
    config = NodeLLMConfig(
        provider="openrouter", model="vendor/primary",
        fallback_models=[
            {"provider": "openrouter", "model": "vendor/fallback", "temperature": 0.3},
            {"provider": "openai", "model": "gpt-4o-mini", "seed": 42},
        ],
    )

    assert config.provider == "openrouter"
    assert config.model == "vendor/primary"
    assert config.fallback_models is not None
    assert config.fallback_models[0].model == "vendor/fallback"
    assert config.fallback_models[0].temperature == 0.3
    assert config.fallback_models[1].provider == "openai"
    assert config.fallback_models[1].model == "gpt-4o-mini"
    assert config.fallback_models[1].seed == 42


def test_node_llm_config_rejects_invalid_fallback_models() -> None:
    with pytest.raises(ValidationError, match="provider is required"):
        NodeLLMConfig(fallback_models=[{"model": "openai:gpt-4o"}])

    with pytest.raises(ValidationError):
        NodeLLMConfig(model="vendor/primary", fallback_models="vendor/fallback")

    with pytest.raises(ValidationError):
        NodeLLMConfig(model="vendor/primary", fallback_models=["vendor/fallback"])

    with pytest.raises(ValidationError):
        NodeLLMConfig(model="vendor/primary", fallback_models=[{}])


def test_llm_resource_config_accepts_fallback_models() -> None:
    config = LLMResourceConfig(
        provider="openrouter",
        model="vendor/primary",
        fallback_models=[
            {"provider": "openrouter", "model": "vendor/fallback", "top_p": 0.95},
            {"provider": "openai", "model": "gpt-4o-mini", "max_tokens": 64},
        ],
    )

    assert config.fallback_models is not None
    assert config.fallback_models[0].model == "vendor/fallback"
    assert config.fallback_models[0].top_p == 0.95
    assert config.fallback_models[1].provider == "openai"
    assert config.fallback_models[1].max_tokens == 64


def test_llm_resource_patch_accepts_null_or_normalized_fallback_models() -> None:
    assert LLMResourcePatch(fallback_models=None).fallback_models is None
    patch = LLMResourcePatch(fallback_models=[{"provider": "openrouter", "model": "vendor/fallback"}])
    assert patch.fallback_models is not None
    assert patch.fallback_models[0].model == "vendor/fallback"


def test_llm_resource_models_reject_invalid_fallback_models() -> None:
    with pytest.raises(ValidationError):
        LLMResourceConfig(
            provider="openrouter",
            model="vendor/primary",
            fallback_models=[{"model": ""}],
        )
    with pytest.raises(ValidationError):
        LLMResourcePatch(fallback_models=[123])


def test_runtime_candidate_metadata_is_not_dumped_into_authoring_config() -> None:
    config = NodeLLMConfig(
        model="vendor/primary",
        fallback_models=[{"provider": "openrouter", "model": "vendor/fallback"}],
    )

    dumped = config.model_dump(mode="json", exclude_none=True)

    assert "source" not in dumped
    assert "connection_id" not in dumped
    assert "supported_parameters" not in dumped
    assert "source" not in dumped["fallback_models"][0]
    assert "connection_id" not in dumped["fallback_models"][0]


def test_node_config_rejects_unknown_llm_extra_field() -> None:
    with pytest.raises(ValidationError):
        NodeConfig.model_validate(
            {
                "node_id": "main",
                "node_type": NodeType.LLM_NODE,
                "name": "Main",
                "description": "",
                "llm": {"provider": "openrouter", "model": "old-model"},
                "unknown_llm_config": {"provider": "linnex_llm", "model": "auto"},
            }
        )


@pytest.mark.asyncio
async def test_execute_request_rejects_unknown_llm_extra_field() -> None:
    with pytest.raises(ValidationError):
        await _build_node_config(
            ExecuteRequest(
                node_type="llm_node",
                node_config={
                    "prompt": "test",
                    "tools": [],
                    "llm": {"provider": "openrouter", "model": "old-model"},
                    "unknown_llm_config": {"provider": "linnex_llm", "model": "auto"},
                },
                state={},
            )
        )
