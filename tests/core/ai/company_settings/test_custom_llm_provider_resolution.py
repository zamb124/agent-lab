from __future__ import annotations

import pytest

from core.ai.company_settings import (
    LINNEX_LLM_FREE_MODEL,
    LINNEX_LLM_PROVIDER,
    METADATA_KEY,
    CompanyAIProviders,
    CompanyCustomOpenAICompatibleProvider,
    CompanyLLMOverride,
)
from core.ai.llm_config import LLMCallConfig, router_connection_id
from core.ai.models import ResolvedAIModel
from core.ai.providers import AICapability
from core.ai.requirements import AISelection
from core.ai.resolver import resolve_ai_model
from core.ai.runtime import require_llm_model
from core.clients.llm.client import LLMClient
from core.config import get_settings, set_settings
from core.config.models import LLMConfig, OpenAIProviderConfig
from core.context import clear_context, set_context
from core.models.context_models import Context
from core.models.identity_models import Company, User
from tests.fixtures.llm_runtime import make_test_llm_runtime, production_llm_env
from tests.fixtures.messages import text_message
from tests.fixtures.openai_emulator import OpenAIEmulator, sse_text


@pytest.fixture(autouse=True)
def _context():
    company = Company(
        company_id="c1",
        name="Company",
        metadata={
            METADATA_KEY: CompanyAIProviders(
                custom_providers=[
                    CompanyCustomOpenAICompatibleProvider(
                        id="corp",
                        label="Corp LLM",
                        base_url="https://llm.example.test/v1",
                        api_key_encrypted="encrypted-token",
                        capabilities=["llm_chat", "llm_summarize", "llm_format_markdown"],
                        model_by_capability={
                            "llm_chat": "chat-model",
                            "llm_summarize": "summary-model",
                            "llm_format_markdown": "markdown-model",
                        },
                        extra_request_headers={"X-Tenant": "c1"},
                        extra_request_body={"metadata": {"tenant": "c1"}},
                    )
                ]
            ).to_metadata_dict()
        },
    )
    user = User(user_id="u1", name="User", active_company_id="c1")
    _ = set_context(Context(user=user, active_company=company, channel="test"))
    try:
        yield
    finally:
        clear_context()


def _reject_decryption(_token: str) -> str:
    pytest.fail("Unexpected decryption")


def test_resolve_custom_llm_provider_ref_expands_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("core.ai.company_settings.resolver.decrypt_secret", _reject_decryption)

    resolved = resolve_ai_model(
        AICapability.LLM_CHAT,
        selection=AISelection(provider="custom:corp", model="chat-model"),
        include_platform_default=False,
    )

    assert resolved is not None
    assert resolved.provider == "custom_openai_compatible"
    assert resolved.model == "chat-model"
    assert resolved.api_key is None
    assert resolved.connection_id == router_connection_id("custom:corp", "encrypted-token")
    assert resolved.base_url == "https://llm.example.test/v1"
    assert resolved.headers == {"X-Tenant": "c1"}
    assert resolved.body == {"metadata": {"tenant": "c1"}}
    assert resolved.metadata["custom_provider_id"] == "corp"


def test_resolve_linnex_llm_company_override_is_platform_virtual_provider():
    company = Company(
        company_id="c2",
        name="Company 2",
        metadata={
            METADATA_KEY: CompanyAIProviders(
                llm_chat=CompanyLLMOverride(provider=LINNEX_LLM_PROVIDER)
            ).to_metadata_dict()
        },
    )
    user = User(user_id="u2", name="User 2", active_company_id="c2")
    _ = set_context(Context(user=user, active_company=company, channel="test"))

    resolved = resolve_ai_model(AICapability.LLM_CHAT, include_platform_default=False)

    assert resolved is not None
    assert resolved.provider == LINNEX_LLM_PROVIDER
    assert resolved.model == LINNEX_LLM_FREE_MODEL
    assert resolved.api_key is None
    assert resolved.base_url is None
    assert resolved.cost_origin == "platform"


def test_resolve_linnex_llms_concrete_free_model_and_fallback_policy():
    with pytest.raises(ValueError, match="specific verified model"):
        _ = CompanyLLMOverride(
            provider=LINNEX_LLM_PROVIDER, model="openrouter:qwen/qwen3-coder:free",
            fallback_models=[LLMCallConfig(provider=LINNEX_LLM_PROVIDER, model=LINNEX_LLM_FREE_MODEL)],
        )
    backup = "openrouter:vendor/backup:free"
    company = Company(
        company_id="c2",
        name="Company 2",
        metadata={
            METADATA_KEY: CompanyAIProviders(
                llm_chat=CompanyLLMOverride(
                    provider=LINNEX_LLM_PROVIDER,
                    model="openrouter:qwen/qwen3-coder:free",
                    fallback_models=[
                        LLMCallConfig(provider=LINNEX_LLM_PROVIDER, model=backup),
                    ],
                )
            ).to_metadata_dict()
        },
    )
    user = User(user_id="u2", name="User 2", active_company_id="c2")
    _ = set_context(Context(user=user, active_company=company, channel="test"))

    resolved = resolve_ai_model(AICapability.LLM_CHAT, include_platform_default=False)

    assert resolved is not None
    assert resolved.provider == LINNEX_LLM_PROVIDER
    assert resolved.model == "openrouter:qwen/qwen3-coder:free"
    assert resolved.fallback_models[0].provider == LINNEX_LLM_PROVIDER
    assert resolved.fallback_models[0].model == backup


def test_resolve_llm_platform_default_is_linnex_auto():
    resolved = resolve_ai_model(
        AICapability.LLM_VISION,
        include_platform_default=True,
    )

    assert resolved is not None
    assert resolved.provider == LINNEX_LLM_PROVIDER
    assert resolved.model == LINNEX_LLM_FREE_MODEL
    assert resolved.cost_origin == "platform"


def test_linnex_llm_company_override_supports_vision_capability():
    company = Company(
        company_id="c3",
        name="Company 3",
        metadata={
            METADATA_KEY: CompanyAIProviders(
                llm_vision=CompanyLLMOverride(provider=LINNEX_LLM_PROVIDER)
            ).to_metadata_dict()
        },
    )
    user = User(user_id="u3", name="User 3", active_company_id="c3")
    _ = set_context(Context(user=user, active_company=company, channel="test"))

    resolved = resolve_ai_model(AICapability.LLM_VISION, include_platform_default=False)

    assert resolved is not None
    assert resolved.provider == LINNEX_LLM_PROVIDER
    assert resolved.model == LINNEX_LLM_FREE_MODEL


@pytest.mark.parametrize("provider", ["openai", "custom:corp"])
def test_incomplete_selection_cannot_pick_a_company_model(provider: str) -> None:
    with pytest.raises(ValueError):
        _ = AISelection.from_fields(provider, None)
    with pytest.raises(ValueError):
        _ = AISelection.model_validate({"provider": provider})
    with pytest.raises(ValueError, match="fallback_models"):
        _ = AISelection.model_validate({"provider": provider, "model": "chat", "fallback_models": []})
    assert AISelection.from_fields(None, None) is None


def test_text_transform_resolves_explicit_custom_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("core.ai.company_settings.resolver.decrypt_secret", _reject_decryption)

    resolved = require_llm_model(
        AICapability.LLM_SUMMARIZE,
        provider="custom:corp",
        model="summary-model",
    )

    assert resolved.provider == "custom_openai_compatible"
    assert resolved.model == "summary-model"
    assert resolved.api_key is None
    assert resolved.connection_id == router_connection_id("custom:corp", "encrypted-token")
    assert resolved.base_url == "https://llm.example.test/v1"
    assert resolved.headers == {"X-Tenant": "c1"}
    assert resolved.body == {"metadata": {"tenant": "c1"}}
    assert resolved.fallback_models == ()
    assert resolved.cost_origin == "company"


def test_text_transform_uses_linnex_default_without_company_override():
    resolved = require_llm_model(
        AICapability.LLM_SUMMARIZE,
        provider=None,
        model=None,
    )

    assert resolved.provider == LINNEX_LLM_PROVIDER
    assert resolved.model == LINNEX_LLM_FREE_MODEL
    assert resolved.api_key is None
    assert resolved.base_url is None
    assert resolved.headers == {}
    assert resolved.body == {}
    assert resolved.fallback_models == ()
    assert resolved.cost_origin == "platform"


def test_explicit_transform_model_with_company_default() -> None:
    company = Company(
        company_id="configured", name="Configured",
        metadata={METADATA_KEY: CompanyAIProviders(
            llm_chat=CompanyLLMOverride(provider=LINNEX_LLM_PROVIDER)
        ).to_metadata_dict()},
    )
    user = User(user_id="reader", name="Reader", active_company_id="configured")
    _ = set_context(Context(user=user, active_company=company, channel="test"))
    explicit = require_llm_model(
        AICapability.LLM_CHAT, provider=None, model="openai:comparison-model"
    )
    assert (explicit.provider, explicit.model) == ("openai", "comparison-model")
    default = require_llm_model(AICapability.LLM_CHAT, provider=None, model=None)
    assert default.provider == LINNEX_LLM_PROVIDER


def test_company_llm_requires_key_before_resolving_platform_credentials() -> None:
    runtime = make_test_llm_runtime()
    model = ResolvedAIModel(
        capability=AICapability.LLM_CHAT,
        provider="openrouter",
        model="primary",
        cost_origin="company",
        base_url="https://customer.example.test/v1",
    )
    with pytest.raises(ValueError, match="payer does not match"):
        _ = runtime.client_from_ai_model(model)
    with pytest.raises(ValueError, match="payer does not match"):
        _ = runtime.client_from_call_config(None, cost_origin="company")


def test_company_llm_rejects_fallback_without_its_own_key() -> None:
    runtime = make_test_llm_runtime()
    with pytest.raises(ValueError, match="same payer"):
        _ = runtime.client_from_call_config(
            LLMCallConfig(provider="openrouter", model="primary").with_connection("a" * 64),
            cost_origin="company",
            fallback_models=[LLMCallConfig(provider="openrouter", model="secondary")],
        )


async def test_same_model_routes_company_and_platform_keys_separately(openai_api: OpenAIEmulator) -> None:
    model = "same-model"
    openai_api.models[model] = sse_text("ok")
    original = get_settings()
    llm = LLMConfig(
        provider="openai",
        default_strategy="configured",
        default_model=model,
        openai=OpenAIProviderConfig(api_key="platform-key", base_url=openai_api.base_url),
    )
    managed = ResolvedAIModel(
        capability=AICapability.LLM_CHAT,
        model=model,
        provider="openai",
        cost_origin="platform",
    )
    byok = managed.model_copy(update={
        "connection_id": router_connection_id("llm_chat/openai", "ciphertext"), "cost_origin": "company",
        "base_url": openai_api.base_url,
    })
    try:
        set_settings(original.model_copy(update={"testing": False, "llm": llm}))
        with production_llm_env():
            runtime = make_test_llm_runtime()
            clients = [runtime.client_from_ai_model(route) for route in (byok, managed, byok)]
    finally:
        set_settings(original)
    for client, origin in zip(clients, ("company", "platform", "company"), strict=True):
        assert isinstance(client, LLMClient)
        assert client.base_url == openai_api.base_url
        assert client.billing.cost_origin == origin
        _ = await client.chat([text_message("same input")], flow_turn=openai_api.turn())
    assert [request.model for request in openai_api.requests] == [model] * 3
    assert [request.route.cost_origin for request in openai_api.requests] == ["company", "platform", "company"]
    for request in openai_api.requests:
        assert "company-key" not in str(request.headers) and "platform-key" not in str(request.headers)


def test_company_binding_cannot_be_charged_to_platform() -> None:
    config = LLMCallConfig(provider="openai", model="chat").with_connection(
        "a" * 64, base_url="https://company.example.test/v1",
    )
    runtime = make_test_llm_runtime()
    with pytest.raises(ValueError, match="payer does not match"):
        _ = runtime.client_from_call_config(config)
    with pytest.raises(ValueError, match="same payer"):
        _ = runtime.client_from_call_config(LLMCallConfig(provider="openai", model="chat"), fallback_models=[config])


def test_inline_key_cannot_be_used_as_a_company_connection() -> None:
    model = ResolvedAIModel(
        capability=AICapability.LLM_CHAT, model="chat", provider="openai", api_key="@var:key", cost_origin="company",
    )
    with pytest.raises(ValueError, match="inline API keys"):
        _ = make_test_llm_runtime().client_from_ai_model(model)
