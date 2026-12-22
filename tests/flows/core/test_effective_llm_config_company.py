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


async def test_auto_uses_company_model_and_its_fallbacks(di: FlowsDi) -> None:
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
            allow_model_selection=True,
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


async def test_partial_pin_is_an_error_even_when_a_company_default_exists(di: FlowsDi) -> None:
    _set_company(_company_with_override_and_custom_provider())
    node = _node(NodeLLMConfig(model="flow/model", allow_model_selection=True))

    with pytest.raises(ValueError, match="requires both llm.provider and llm.model"):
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


@pytest.mark.parametrize(
    ("primary", "base_url", "fallback"),
    [
        ("openrouter", "https://openrouter.ai/api/v1", "openrouter"),
        ("custom:corp", None, "openrouter"),
        ("openrouter", None, "custom:corp"),
        (LINNEX_LLM_PROVIDER, None, "custom:corp"),
    ],
)
async def test_company_fallback_cannot_switch_payer(
    di: FlowsDi, primary: str, base_url: str | None, fallback: str,
) -> None:
    _set_company(
        {
            METADATA_KEY: CompanyAIProviders(
                custom_providers=[_corp_custom_provider()],
                llm_chat=CompanyLLMOverride(
                    provider=primary,
                    base_url=base_url,
                    model="auto" if primary == LINNEX_LLM_PROVIDER else "company/primary",
                    fallback_models=[LLMCallConfig(provider=fallback, model="company/fallback")],
                ),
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
    """Разрешённый выбор чата важнее модели компании на автоматическом шаге."""
    _set_company(_company_with_override_and_custom_provider(), company_id=f"llm-sel-{unique_id}")
    node = _node(NodeLLMConfig(provider=LINNEX_LLM_PROVIDER, model="auto", allow_model_selection=True, temperature=0.3))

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
    node = _node(NodeLLMConfig(allow_model_selection=True))

    with pytest.raises(ValueError, match=f"{message}.*company catalog"):
        _ = await resolve_effective_llm_config_for_node(
            node, selection, llm_models_service=di.llm_models_service
        )


@pytest.mark.parametrize(
    ("capability", "permission"),
    [
        (None, None), ("llm_chat", False), ("llm_vision", True), ("llm_summarize", True),
        ("llm_format_markdown", True), ("llm_codegen", True),
    ],
)
async def test_locked_and_specialized_steps_keep_their_automatic_route(
    di: FlowsDi, capability: LLMCapability | None, permission: bool | None
) -> None:
    _set_company()
    node = _node(
        NodeLLMConfig(allow_model_selection=permission),
        capability=capability,
    )
    effective = await resolve_effective_llm_config_for_node(
        node,
        LLMSelection(provider="custom:corp", model="corp-chat"),
        llm_models_service=di.llm_models_service,
    )
    assert effective.source == "platform_default"
    assert (effective.config.provider, effective.config.model) == (LINNEX_LLM_PROVIDER, "auto")


@pytest.mark.parametrize(
    ("provider", "model", "capability"),
    [
        ("openrouter", "author/model", "llm_chat"),
        (LINNEX_LLM_PROVIDER, "google:gemini-test", None),
        ("google", "author/vision", "llm_vision"),
        ("google", "author/image", "image_gen"),
        ("google", "author/edit", "image_edit"),
    ],
)
async def test_pin_wins_over_chat_and_company(
    di: FlowsDi, provider: str, model: str, capability: LLMCapability | None,
) -> None:
    _set_company(_company_with_override_and_custom_provider())
    llm = NodeLLMConfig(provider=provider, model=model, temperature=0.23, allow_model_selection=True)
    effective = await resolve_effective_llm_config_for_node(
        _node(llm, capability=capability),
        LLMSelection(provider="unknown", model="not-in-catalog"),
        llm_models_service=di.llm_models_service,
    )
    assert effective.source == "flow_explicit_primary"
    assert effective.config == llm
    assert effective.config.fallback_models is None


async def test_custom_pin_resolves_its_own_transport_and_billing(di: FlowsDi) -> None:
    _set_company(_company_with_override_and_custom_provider())
    effective = await resolve_effective_llm_config_for_node(
        _node(NodeLLMConfig(provider="custom:corp", model="corp-chat", allow_model_selection=True)),
        LLMSelection(provider="unknown", model="other"),
        llm_models_service=di.llm_models_service,
    )
    assert effective.source == "flow_custom_provider_ref"
    assert effective.config.model == "corp-chat"
    assert effective.config.base_url == "https://llm.example.test/v1"
    assert effective.billing_resource_name == "llm:byok"


async def test_missing_pinned_provider_cannot_fall_back_to_company(di: FlowsDi) -> None:
    _set_company(_company_with_override_and_custom_provider())
    with pytest.raises(ValueError, match="absent"):
        _ = await resolve_effective_llm_config_for_node(
            _node(NodeLLMConfig(provider="custom:absent", model="missing")),
            None, llm_models_service=di.llm_models_service,
        )


async def test_one_turn_can_use_fixed_chat_and_company_models(di: FlowsDi, unique_id: str) -> None:
    _set_company(_company_with_override_and_custom_provider(), company_id=f"llm-sel-{unique_id}")
    selection = LLMSelection(provider="custom:corp", model="corp-chat")
    steps = [
        NodeLLMConfig(provider="mock", model="pinned", allow_model_selection=True),
        NodeLLMConfig(allow_model_selection=True),
        NodeLLMConfig(allow_model_selection=False),
    ]
    routes = [
        await resolve_effective_llm_config_for_node(_node(step), selection, llm_models_service=di.llm_models_service)
        for step in steps
    ]
    assert [route.config.model for route in routes] == ["pinned", "corp-chat", "company/primary"]
    assert [step.model for step in steps] == ["pinned", None, None]


async def test_auto_in_chat_preserves_company_default(di: FlowsDi) -> None:
    _set_company(_company_with_override_and_custom_provider())
    effective = await resolve_effective_llm_config_for_node(
        _node(NodeLLMConfig(allow_model_selection=True)),
        LLMSelection(provider=LINNEX_LLM_PROVIDER, model="auto"),
        llm_models_service=di.llm_models_service,
    )
    assert effective.source == "company_capability"
    assert effective.config.model == "company/primary"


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
