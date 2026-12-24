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
from core.ai.providers import AICapability
from core.ai.requirements import LLMSelection
from core.ai.resolver import resolve_ai_model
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


async def test_explicit_free_precedes_paid_company_and_chat_without_changing_authored_choice(di: FlowsDi) -> None:
    _set_company(_company_with_override_and_custom_provider())
    authored = NodeLLMConfig(provider=LINNEX_LLM_PROVIDER, model="free", allow_model_selection=True, temperature=0.4)
    node = _node(NodeLLMConfig.model_validate_json(authored.model_dump_json()))
    effective = await resolve_effective_llm_config_for_node(
        node, LLMSelection(provider="custom:corp", model="corp-chat"), llm_models_service=di.llm_models_service,
    )
    assert node.llm and node.llm.model_choice == "free" and node.llm.model == "free"
    assert (effective.config.provider, effective.config.model) == (LINNEX_LLM_PROVIDER, "free")
    assert effective.config.temperature == 0.4 and not effective.config.fallback_models
    assert not effective.config.has_connection_overrides and effective.billing_resource_name is None


@pytest.mark.parametrize("backup", [
    LLMCallConfig(provider="openrouter", model="paid"),
    LLMCallConfig(provider=LINNEX_LLM_PROVIDER, model="auto"),
])
@pytest.mark.parametrize("model", ["free", "openrouter:vendor/chat:free"])
async def test_free_rejects_invalid_backup_on_save_and_at_execution(di: FlowsDi, backup: LLMCallConfig, model: str) -> None:
    _set_company(_company_with_override_and_custom_provider())
    with pytest.raises(ValidationError, match="Free"):
        _ = NodeLLMConfig(provider=LINNEX_LLM_PROVIDER, model=model, fallback_models=[backup])
    node = _node(NodeLLMConfig(provider=LINNEX_LLM_PROVIDER, model=model))
    assert node.llm
    node = node.model_copy(update={"llm": node.llm.model_copy(update={"fallback_models": [backup]})})
    with pytest.raises(ValueError, match="Free"):
        _ = await resolve_effective_llm_config_for_node(node, None, llm_models_service=di.llm_models_service)


@pytest.mark.parametrize("model", ["free", "openrouter:vendor/chat:free"])
async def test_free_rejects_connection_override(di: FlowsDi, model: str) -> None:
    _set_company(_company_with_override_and_custom_provider())
    cfg = NodeLLMConfig(provider=LINNEX_LLM_PROVIDER, model=model, extra_request_body={"model": "charged"})
    with pytest.raises(ValueError, match="Free"):
        _ = await resolve_effective_llm_config_for_node(_node(cfg), None, llm_models_service=di.llm_models_service)


async def test_inheritance_uses_company_primary_without_implicit_fallbacks(di: FlowsDi) -> None:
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
    assert effective.config.fallback_models is None
    assert effective.billing_resource_name is None
    node.llm = NodeLLMConfig(fallback_models=[LLMCallConfig(provider="openrouter", model="author/backup")])
    pinned = await resolve_effective_llm_config_for_node(node, None, llm_models_service=di.llm_models_service)
    assert [item.model for item in pinned.config.fallback_models or []] == ["author/backup"]


async def test_only_authored_fallback_models_apply_to_a_pinned_node(di: FlowsDi) -> None:
    _set_company(_company_with_override_and_custom_provider())
    node = _node(
        NodeLLMConfig(
            provider="openrouter",
            model="flow/primary",
            fallback_models=[LLMCallConfig(provider="openrouter", model="flow/fallback")],
        )
    )

    effective = await resolve_effective_llm_config_for_node(node, None, llm_models_service=di.llm_models_service)
    assert [item.model for item in effective.config.fallback_models or []] == ["flow/fallback"]
    node.llm = NodeLLMConfig(provider="openrouter", model="flow/primary",
                             fallback_models=[LLMCallConfig(provider="custom:corp", model="corp-chat")])
    with pytest.raises(ValueError, match="same payer"):
        _ = await resolve_effective_llm_config_for_node(node, None, llm_models_service=di.llm_models_service)


async def test_partial_pin_is_an_error_even_when_a_company_default_exists(di: FlowsDi) -> None:
    _set_company(_company_with_override_and_custom_provider())
    node = _node(NodeLLMConfig(model="flow/model", allow_model_selection=True))

    with pytest.raises(ValueError, match="requires both llm.provider and llm.model"):
        _ = await resolve_effective_llm_config_for_node(
            node, None, llm_models_service=di.llm_models_service
        )


def test_linnex_company_override_accepts_only_pinned_free_fallback() -> None:
    pin = LLMCallConfig(provider=LINNEX_LLM_PROVIDER, model="openrouter:vendor/free-model")
    override = CompanyLLMOverride(provider=LINNEX_LLM_PROVIDER, fallback_models=[pin])
    assert override.fallback_models == [pin]


@pytest.mark.parametrize("provider", ["openrouter", "custom:corp"])
def test_free_company_fallback_cannot_switch_payer_at_save(provider: str) -> None:
    with pytest.raises(ValidationError, match="pinned free fallback"):
        _ = CompanyLLMOverride(
            provider=LINNEX_LLM_PROVIDER, model="free",
            fallback_models=[LLMCallConfig(provider=provider, model="company/fallback")],
        )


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
                    model="company/primary",
                    fallback_models=[LLMCallConfig(provider=fallback, model="company/fallback")],
                ),
            ).to_metadata_dict()
        }
    )
    node = _node(NodeLLMConfig())

    with pytest.raises(ValueError, match="mixes company-cost and platform-cost"):
        _ = resolve_ai_model(AICapability.LLM_CHAT)
    effective = await resolve_effective_llm_config_for_node(node, None, llm_models_service=di.llm_models_service)
    assert effective.config.fallback_models is None


async def test_user_selection_wins_over_company_override_for_chat(
    di: FlowsDi, unique_id: str
) -> None:
    """Разрешённый выбор чата важнее модели компании на автоматическом шаге."""
    _set_company(_company_with_override_and_custom_provider(), company_id=f"llm-sel-{unique_id}")
    node = _node(NodeLLMConfig(allow_model_selection=True, temperature=0.3))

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
        "bound": bool(effective.config.connection_id),
        "temperature": effective.config.temperature,
        "fallback_models": effective.config.fallback_models,
        "cost_origin": effective.cost_origin,
        "billing_resource_name": effective.billing_resource_name,
    } == {
        "source": "user_selection",
        "provider": "custom_openai_compatible",
        "model": "corp-chat",
        "base_url": "https://llm.example.test/v1",
        "bound": True,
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
    assert (effective.config.provider, effective.config.model) == (LINNEX_LLM_PROVIDER, "free")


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
        _node(NodeLLMConfig(provider="custom:corp", model="corp-chat", allow_model_selection=True,
                            extra_request_body={"metadata": {"step": "writer"}})),
        LLMSelection(provider="unknown", model="other"),
        llm_models_service=di.llm_models_service,
    )
    assert effective.source == "flow_custom_provider_ref"
    assert effective.config.extra_request_body == {"metadata": {"step": "writer"}}
    assert effective.config.model == "corp-chat"
    assert effective.config.base_url == "https://llm.example.test/v1"
    assert effective.billing_resource_name == "llm:byok"


async def test_custom_primary_and_backup_bind_the_same_connection_contract(di: FlowsDi) -> None:
    primary = _corp_custom_provider()
    backup = primary.model_copy(update={
        "id": "second", "base_url": "https://second.example.test/v1",
        "api_key_encrypted": encrypt_secret("second-key"), "model_by_capability": {"llm_chat": "backup"},
    })
    node = _node(NodeLLMConfig(
        provider="custom:corp", model="corp-chat",
        fallback_models=[LLMCallConfig(
            provider="custom:second", model="backup", extra_request_body={"metadata": {"step": "writer"}},
        )],
    ))
    _set_company({METADATA_KEY: CompanyAIProviders(custom_providers=[primary, backup]).to_metadata_dict()})
    result = await resolve_effective_llm_config_for_node(node, None, llm_models_service=di.llm_models_service)
    assert result.cost_origin == "company" and result.config.connection_id == primary.connection_id
    fallback, = result.config.fallback_models or []
    assert fallback.connection_id == backup.connection_id and fallback.base_url == backup.base_url
    assert fallback.extra_request_body == {"metadata": {"step": "writer"}}
    assert fallback.provider == result.config.provider and fallback.model == "backup"
    for index, field in ((0, "extra_request_headers"), (1, "extra_request_headers"), (0, "extra_request_body"), (1, "extra_request_body")):
        changed = [primary, backup]
        changed[index] = changed[index].model_copy(update={field: {"X-Tenant": "corp"}})
        _set_company({METADATA_KEY: CompanyAIProviders(custom_providers=changed).to_metadata_dict()})
        with pytest.raises(ValueError, match="Router does not accept"):
            _ = await resolve_effective_llm_config_for_node(node, None, llm_models_service=di.llm_models_service)


async def test_unbound_extensions_do_not_follow_a_company_provider(di: FlowsDi) -> None:
    _set_company(_company_with_override_and_custom_provider())
    with pytest.raises(ValueError, match="Select a provider"):
        _ = await resolve_effective_llm_config_for_node(
            _node(NodeLLMConfig(extra_request_body={"metadata": {"step": "writer"}})), None,
            llm_models_service=di.llm_models_service,
        )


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


async def test_unpublished_pool_id_is_not_an_alias_for_inheritance(di: FlowsDi) -> None:
    _set_company(_company_with_override_and_custom_provider())
    with pytest.raises(ValueError, match="catalog"):
        _ = await resolve_effective_llm_config_for_node(
            _node(NodeLLMConfig(allow_model_selection=True)),
            LLMSelection(provider=LINNEX_LLM_PROVIDER, model="auto"),
            llm_models_service=di.llm_models_service,
        )
    with pytest.raises(ValueError, match="verified"):
        _ = await resolve_effective_llm_config_for_node(
            _node(NodeLLMConfig(provider=LINNEX_LLM_PROVIDER, model="auto")), None,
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
