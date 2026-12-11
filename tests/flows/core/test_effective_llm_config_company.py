from __future__ import annotations

import pytest
from pydantic import ValidationError

from apps.flows.di import FlowsDi
from apps.flows.src.models.enums import NodeType
from apps.flows.src.models.node_config import LLMCapability, NodeConfig, NodeLLMConfig
from apps.flows.src.runtime.effective_llm_config import resolve_effective_llm_config_for_node
from core.ai.company_settings import (
    LINNEX_LLM_PROVIDER,
    METADATA_KEY,
    CompanyAIProviders,
    CompanyCustomOpenAICompatibleProvider,
    CompanyLLMOverride,
    encrypt_secret,
)
from core.ai.llm_config import LLMCallConfig
from core.ai.requirements import LLMSelection
from core.context import clear_context, set_context
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.types import JsonObject


@pytest.fixture(autouse=True)
def _clear_context():
    clear_context()
    try:
        yield
    finally:
        clear_context()


def _set_company(metadata: JsonObject | None = None, *, company_id: str = "c1") -> None:
    company = Company(company_id=company_id, name="Company", metadata=metadata or {})
    user = User(user_id="u1", name="User", active_company_id=company_id)
    _ = set_context(Context(user=user, active_company=company, channel="test"))


def _node(llm: NodeLLMConfig, *, capability: LLMCapability | None = None) -> NodeConfig:
    return NodeConfig(
        node_id="main",
        node_type=NodeType.LLM_NODE,
        name="Main",
        description="",
        llm=llm,
        llm_capability=capability,
    )


def _corp_custom_provider() -> CompanyCustomOpenAICompatibleProvider:
    return CompanyCustomOpenAICompatibleProvider(
        id="corp",
        label="Corp LLM",
        base_url="https://llm.example.test/v1",
        api_key_encrypted=encrypt_secret("sk-corp"),
        capabilities=["llm_chat"],
        model_by_capability={"llm_chat": "corp-chat"},
    )


def _company_with_override_and_custom_provider() -> JsonObject:
    return {
        METADATA_KEY: CompanyAIProviders(
            custom_providers=[_corp_custom_provider()],
            llm_chat=CompanyLLMOverride(provider="openrouter", model="company/primary"),
            image_gen=CompanyLLMOverride(provider="google", model="gemini-2.5-flash-image"),
        ).to_metadata_dict()
    }


async def test_company_capability_override_wins_over_flow_primary_and_fallbacks(di: FlowsDi) -> None:
    _set_company(
        {
            METADATA_KEY: CompanyAIProviders(
                llm_chat=CompanyLLMOverride(
                    provider="openrouter",
                    model="company/primary",
                    fallback_models=[
                        LLMCallConfig(provider="openrouter", model="company/fallback"),
                    ],
                )
            ).to_metadata_dict()
        }
    )
    node = _node(
        NodeLLMConfig(
            provider=LINNEX_LLM_PROVIDER,
            model="auto",
            temperature=0.4,
        )
    )

    effective = await resolve_effective_llm_config_for_node(
        node, None, llm_models_service=di.llm_models_service
    )

    assert effective.source == "company_capability"
    assert effective.config.provider == "openrouter"
    assert effective.config.model == "company/primary"
    assert effective.config.temperature == 0.4
    assert effective.config.fallback_models is not None
    assert effective.config.fallback_models[0].model == "company/fallback"


async def test_flow_node_fallback_models_are_rejected_without_company_policy(di: FlowsDi) -> None:
    _set_company()
    node = _node(
        NodeLLMConfig(
            provider="openrouter",
            model="flow/primary",
            fallback_models=[LLMCallConfig(provider="openrouter", model="flow/fallback")],
        )
    )

    with pytest.raises(ValueError, match="fallback policy"):
        _ = await resolve_effective_llm_config_for_node(
            node, None, llm_models_service=di.llm_models_service
        )


async def test_missing_company_override_requires_explicit_provider_and_model(di: FlowsDi) -> None:
    _set_company()
    node = _node(NodeLLMConfig(model="flow/model"))

    with pytest.raises(ValueError, match="settings.llm.default_model"):
        _ = await resolve_effective_llm_config_for_node(
            node, None, llm_models_service=di.llm_models_service
        )


def test_linnex_company_override_accepts_configured_fallback_policy() -> None:
    override = CompanyLLMOverride(
        provider=LINNEX_LLM_PROVIDER,
        fallback_models=[LLMCallConfig(provider="openrouter", model="fallback")],
    )

    assert override.fallback_models is not None
    assert override.fallback_models[0].provider == "openrouter"
    assert override.fallback_models[0].model == "fallback"


def test_company_fallback_models_require_explicit_provider() -> None:
    with pytest.raises(ValidationError, match=r"fallback_models\[0\]\.provider"):
        _ = CompanyLLMOverride(
            provider="openrouter",
            model="company/primary",
            fallback_models=[LLMCallConfig(model="company/fallback")],
        )


async def test_byok_company_primary_rejects_platform_cost_fallback(di: FlowsDi) -> None:
    _set_company(
        {
            METADATA_KEY: CompanyAIProviders(
                llm_chat=CompanyLLMOverride(
                    provider="openrouter",
                    model="company/primary",
                    base_url="https://openrouter.ai/api/v1",
                    fallback_models=[
                        LLMCallConfig(provider="openrouter", model="platform/fallback"),
                    ],
                )
            ).to_metadata_dict()
        }
    )
    node = _node(NodeLLMConfig(provider=LINNEX_LLM_PROVIDER, model="auto"))

    with pytest.raises(ValueError, match="mixes company-cost and platform-cost"):
        _ = await resolve_effective_llm_config_for_node(
            node, None, llm_models_service=di.llm_models_service
        )


async def test_user_selection_wins_over_company_override_for_chat(
    di: FlowsDi, unique_id: str
) -> None:
    """Модель из каталога компании, выбранная в чате, перекрывает company override и ноду."""
    _set_company(_company_with_override_and_custom_provider(), company_id=f"llm-sel-{unique_id}")
    node = _node(NodeLLMConfig(provider="mock", model="mock-gpt-4", temperature=0.3))

    effective = await resolve_effective_llm_config_for_node(
        node,
        LLMSelection(provider="custom:corp", model="corp-chat"),
        llm_models_service=di.llm_models_service,
    )

    assert {
        "source": effective.source,
        "provider": effective.config.provider,
        "model": effective.config.model,
        "base_url": effective.config.base_url,
        "api_key": effective.config.api_key,
        "temperature": effective.config.temperature,
        "fallback_models": effective.config.fallback_models,
        "cost_origin": effective.cost_origin,
        "billing_resource_name": effective.billing_resource_name,
    } == {
        "source": "user_selection",
        "provider": "custom_openai_compatible",
        "model": "corp-chat",
        "base_url": "https://llm.example.test/v1",
        "api_key": "sk-corp",
        "temperature": 0.3,
        "fallback_models": None,
        "cost_origin": "company",
        "billing_resource_name": "llm:byok",
    }


@pytest.mark.parametrize(
    ("selection", "message"),
    [
        (LLMSelection(provider="custom:corp", model="corp-other"), "LLM model 'corp-other'"),
        (LLMSelection(provider="custom:absent", model="corp-chat"), "LLM provider 'custom:absent'"),
        (LLMSelection(provider="no-such-provider", model="m"), "LLM provider 'no-such-provider'"),
    ],
)
async def test_user_selection_outside_company_catalog_raises(
    di: FlowsDi,
    unique_id: str,
    selection: LLMSelection,
    message: str,
) -> None:
    """Пара вне каталога компании не исполняется и не подменяется другой моделью."""
    _set_company(_company_with_override_and_custom_provider(), company_id=f"llm-sel-{unique_id}")
    node = _node(NodeLLMConfig(provider="mock", model="mock-gpt-4"))

    with pytest.raises(ValueError, match=f"{message}.*company catalog"):
        _ = await resolve_effective_llm_config_for_node(
            node, selection, llm_models_service=di.llm_models_service
        )


async def test_user_selection_outside_capability_catalog_raises(
    di: FlowsDi, unique_id: str
) -> None:
    """Каталог берётся по capability ноды: custom-провайдер только для llm_chat не годится для vision."""
    _set_company(_company_with_override_and_custom_provider(), company_id=f"llm-sel-{unique_id}")
    node = _node(NodeLLMConfig(provider="mock", model="mock-gpt-4"), capability="llm_vision")

    with pytest.raises(ValueError, match="for capability llm_vision"):
        _ = await resolve_effective_llm_config_for_node(
            node,
            LLMSelection(provider="custom:corp", model="corp-chat"),
            llm_models_service=di.llm_models_service,
        )


async def test_image_capability_ignores_user_selection(di: FlowsDi, unique_id: str) -> None:
    """image_gen выбирает модель консолью компании, выбор пользователя в чате не читает."""
    _set_company(_company_with_override_and_custom_provider(), company_id=f"llm-sel-{unique_id}")
    node = _node(NodeLLMConfig(), capability="image_gen")

    effective = await resolve_effective_llm_config_for_node(
        node,
        LLMSelection(provider="custom:corp", model="corp-chat"),
        llm_models_service=di.llm_models_service,
    )

    assert (effective.source, effective.config.provider, effective.config.model) == (
        "company_capability",
        "google",
        "gemini-2.5-flash-image",
    )
