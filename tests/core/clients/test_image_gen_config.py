"""Секция image_gen: gate, default-route и один клиент без имени модели."""

from __future__ import annotations

from pathlib import Path
from typing import override

import pytest
from a2a.helpers.proto_helpers import get_message_text
from a2a.types import Message, Part, Role

from apps.flows.src.models.enums import NodeType
from apps.flows.src.models.node_config import LLMCapability, NodeConfig, NodeLLMConfig
from apps.flows.src.runtime.effective_llm_config import (
    image_node_call,
    resolve_effective_llm_config_for_node,
)
from core.ai.adapters.openai_compatible import google_image_model_seeds
from core.ai.company_settings import METADATA_KEY, CompanyAIProviders, CompanyLLMOverride
from core.ai.company_settings.platform_defaults import (
    platform_default_model,
    platform_default_provider_for_capability,
)
from core.ai.company_settings.resolver import resolve_company_llm
from core.ai.models import ResolvedAIModel
from core.ai.platform_config import ai_platform_config, install_ai_platform
from core.ai.providers import LINNEX_LLM_PROVIDER, AICapability
from core.ai.router_flow import RouterTurn
from core.clients.image_gen import (
    ImageGenClient,
    ImageGenResult,
    ImageGenSpec,
    pick_image_gen_transport,
    require_image_gen_enabled,
)
from core.clients.llm.messages import build_a2a_message
from core.config import get_settings
from core.config.models import (
    GoogleLLMProviderConfig,
    ImageGenConfig,
    OpenAIProviderConfig,
    parse_image_gen_model,
)
from core.context import reset_context, set_context
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.types import JsonObject
from tests.fixtures.llm_runtime import (
    capability_turn,
    make_test_llm_models_service,
    make_test_llm_runtime,
)

_REPO = Path(__file__).resolve().parents[3]
_NAME_ROOTS = (
    _REPO / "apps",
    _REPO / "core",
    _REPO / "conf.json",
    _REPO / "conf.local.json",
    _REPO / "conf.local.json.example",
    _REPO / "deploy" / "helm" / "agent-lab" / "files" / "app-conf.json",
    _REPO / ".cursor" / "rules",
    _REPO / "tests" / "core" / "ai" / "fixtures" / "scoring" / "catalog_google.json",
)
_FORBIDDEN_NAME_PARTS = (
    "nano_banana",
    "nanobanana",
    "nano-banana",
    "nano banana",
)


def test_require_image_gen_enabled_names_the_caller() -> None:
    with pytest.raises(ValueError, match="usage is required."):
        require_image_gen_enabled(ImageGenConfig(enabled=False), usage="")
    with pytest.raises(
        ValueError,
        match="files.locate_image_regions: image_gen.enabled is required",
    ):
        require_image_gen_enabled(
            ImageGenConfig(enabled=False),
            usage="files.locate_image_regions",
        )
    with pytest.raises(ValueError, match=r"images\.\*: image_gen.enabled is required"):
        require_image_gen_enabled(ImageGenConfig(enabled=False), usage="images.*")
    require_image_gen_enabled(ImageGenConfig(enabled=True), usage="images.*")


def test_image_gen_client_rejects_non_positive_timeout() -> None:
    runtime = make_test_llm_runtime()
    with pytest.raises(ValueError, match="image_gen.timeout must be greater than 0."):
        _ = ImageGenClient(runtime, ImageGenConfig(timeout=0))
    with pytest.raises(ValueError, match="image_gen.timeout must be greater than 0."):
        _ = ImageGenClient(runtime, ImageGenConfig(timeout=-5))
    _ = ImageGenClient(runtime, ImageGenConfig(timeout=12, enabled=True))


@pytest.mark.parametrize(
    ("model_cfg", "message"),
    [
        ("google:", "image_gen.model must be 'free' or 'provider:model', got 'google:'"),
        (":gemini", "image_gen.model must be 'free' or 'provider:model', got ':gemini'"),
        ("openai", "image_gen.model must be 'free' or 'provider:model', got 'openai'"),
        ("", "image_gen.model must be 'free' or 'provider:model', got ''"),
    ],
)
def test_image_gen_model_rejects_a_broken_route(model_cfg: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _ = ImageGenConfig(model=model_cfg)


def test_free_route_is_not_rewritten_to_a_gemini_id() -> None:
    assert parse_image_gen_model("free") == (LINNEX_LLM_PROVIDER, "free")
    assert parse_image_gen_model("  free  ") == (LINNEX_LLM_PROVIDER, "free")
    assert ImageGenConfig(model="  free  ").model == "free"
    settings = get_settings()
    install_ai_platform(
        ai_platform_config(
            settings.llm,
            settings.rag,
            settings.server,
            ImageGenConfig(model="free", enabled=True, timeout=30),
        )
    )
    try:
        assert (
            platform_default_provider_for_capability(AICapability.IMAGE_GEN) == LINNEX_LLM_PROVIDER
        )
        assert platform_default_model(AICapability.IMAGE_GEN) == "free"
        assert (
            platform_default_provider_for_capability(AICapability.IMAGE_EDIT) == LINNEX_LLM_PROVIDER
        )
        assert platform_default_model(AICapability.IMAGE_EDIT) == "free"
    finally:
        install_ai_platform(
            ai_platform_config(settings.llm, settings.rag, settings.server, settings.image_gen)
        )


@pytest.mark.parametrize(
    "model_id",
    ["gemini-2.5-flash-image", "gemini-3-pro-image-preview", "gemini-3.1-flash-image"],
)
def test_google_image_model_is_a_native_route(model_id: str) -> None:
    parsed = parse_image_gen_model(f"google:{model_id}")
    assert parsed == ("google", model_id)
    resolved = ResolvedAIModel(
        capability=AICapability.IMAGE_EDIT,
        provider="google",
        model=model_id,
    )
    assert pick_image_gen_transport(resolved, ImageGenSpec(prompt="crop")) == "google_native"


@pytest.mark.asyncio
@pytest.mark.parametrize("model", ["other:generateContent", "../test", "a/b", ".."])
async def test_native_google_rejects_ambiguous_paths(model: str) -> None:
    client = ImageGenClient(make_test_llm_runtime(), ImageGenConfig(enabled=True))
    selected = ResolvedAIModel(capability=AICapability.IMAGE_GEN, provider="google", model=model)
    with pytest.raises(ValueError, match="exact model ID"):
        _ = await client.generate(ImageGenSpec(prompt="draw"), turn=capability_turn("image_transform"), resolved=selected)


def test_openrouter_image_model_uses_images_api() -> None:
    resolved = ResolvedAIModel(
        capability=AICapability.IMAGE_GEN,
        provider="openrouter",
        model="sourceful/riverflow-v2-fast",
    )
    assert pick_image_gen_transport(resolved, ImageGenSpec(prompt="draw")) == "images"


def test_platform_image_default_applies_when_the_company_has_no_override() -> None:
    settings = get_settings()
    install_ai_platform(
        ai_platform_config(
            settings.llm,
            settings.rag,
            settings.server,
            ImageGenConfig(model="google:gemini-2.5-flash-image", enabled=True, timeout=30),
        )
    )
    company = Company(
        company_id="image-gen-plain",
        name="Plain",
        metadata={METADATA_KEY: CompanyAIProviders().to_metadata_dict()},
    )
    user = User(user_id="image-gen-user", name="User", active_company_id="image-gen-plain")
    token = set_context(Context(user=user, active_company=company, channel="test"))
    try:
        assert resolve_company_llm(AICapability.IMAGE_GEN, include_platform_default=False) is None
        platform_only = resolve_company_llm(AICapability.IMAGE_GEN, include_platform_default=True)
        assert platform_only is not None
        assert platform_only.provider == "google"
        assert platform_only.model == "gemini-2.5-flash-image"
        assert "gemini-3.1-flash-image" not in platform_only.model
    finally:
        reset_context(token)
        install_ai_platform(
            ai_platform_config(settings.llm, settings.rag, settings.server, settings.image_gen)
        )


def test_company_image_override_wins_over_platform_model() -> None:
    """Company override is read only while the company context is active."""
    settings = get_settings()
    install_ai_platform(
        ai_platform_config(
            settings.llm,
            settings.rag,
            settings.server,
            ImageGenConfig(model="google:gemini-2.5-flash-image", enabled=True, timeout=30),
        )
    )
    company = Company(
        company_id="image-gen-co",
        name="Image Gen Co",
        metadata={
            METADATA_KEY: CompanyAIProviders(
                image_gen=CompanyLLMOverride(
                    provider="openrouter",
                    model="sourceful/riverflow-v2-fast",
                ),
                image_edit=CompanyLLMOverride(
                    provider="google",
                    model="gemini-3-pro-image-preview",
                ),
            ).to_metadata_dict()
        },
    )
    user = User(user_id="image-gen-user", name="User", active_company_id="image-gen-co")
    token = set_context(Context(user=user, active_company=company, channel="test"))
    try:
        overridden = resolve_company_llm(AICapability.IMAGE_GEN, include_platform_default=True)
        assert overridden is not None
        assert overridden.provider == "openrouter"
        assert overridden.model == "sourceful/riverflow-v2-fast"
        edited = resolve_company_llm(AICapability.IMAGE_EDIT, include_platform_default=True)
        assert edited is not None
        assert edited.provider == "google"
        assert edited.model == "gemini-3-pro-image-preview"
    finally:
        reset_context(token)
        install_ai_platform(
            ai_platform_config(settings.llm, settings.rag, settings.server, settings.image_gen)
        )


def _image_node(llm: NodeLLMConfig, capability: LLMCapability) -> NodeConfig:
    return NodeConfig(
        node_id="draw",
        node_type=NodeType.LLM_NODE,
        name="Draw",
        description="",
        llm=llm,
        llm_capability=capability,
    )


async def test_image_node_model_overrides_company_console() -> None:
    company = Company(
        company_id="image-node-override",
        name="Override",
        metadata={
            METADATA_KEY: CompanyAIProviders(
                image_gen=CompanyLLMOverride(provider="google", model="gemini-2.5-flash-image")
            ).to_metadata_dict()
        },
    )
    user = User(user_id="image-gen-user", name="User", active_company_id="image-node-override")
    token = set_context(Context(user=user, active_company=company, channel="test"))
    try:
        effective = await resolve_effective_llm_config_for_node(
            _image_node(
                NodeLLMConfig(provider="openrouter", model="sourceful/riverflow-v2-fast"),
                "image_gen",
            ),
            None,
            llm_models_service=make_test_llm_models_service(),
        )
        assert effective.source == "flow_explicit_primary"
        assert effective.config.provider == "openrouter"
        assert effective.config.model == "sourceful/riverflow-v2-fast"
    finally:
        reset_context(token)


async def test_empty_image_node_uses_company_console() -> None:
    company = Company(
        company_id="image-node-company",
        name="Company",
        metadata={
            METADATA_KEY: CompanyAIProviders(
                image_edit=CompanyLLMOverride(
                    provider="google",
                    model="gemini-3-pro-image-preview",
                )
            ).to_metadata_dict()
        },
    )
    user = User(user_id="image-gen-user", name="User", active_company_id="image-node-company")
    token = set_context(Context(user=user, active_company=company, channel="test"))
    try:
        effective = await resolve_effective_llm_config_for_node(
            _image_node(NodeLLMConfig(), "image_edit"),
            None,
            llm_models_service=make_test_llm_models_service(),
        )
        assert effective.source == "company_capability"
        assert effective.config.provider == "google"
        assert effective.config.model == "gemini-3-pro-image-preview"
    finally:
        reset_context(token)


async def test_partial_image_node_override_requires_both_fields() -> None:
    company = Company(
        company_id="image-node-partial",
        name="Partial",
        metadata={METADATA_KEY: CompanyAIProviders().to_metadata_dict()},
    )
    user = User(user_id="image-gen-user", name="User", active_company_id="image-node-partial")
    token = set_context(Context(user=user, active_company=company, channel="test"))
    try:
        with pytest.raises(ValueError, match="requires both llm.provider and llm.model"):
            _ = await resolve_effective_llm_config_for_node(
                _image_node(NodeLLMConfig(provider="google"), "image_gen"),
                None,
                llm_models_service=make_test_llm_models_service(),
            )
    finally:
        reset_context(token)


async def test_empty_image_node_uses_platform_default() -> None:
    settings = get_settings()
    install_ai_platform(
        ai_platform_config(
            settings.llm,
            settings.rag,
            settings.server,
            ImageGenConfig(model="google:gemini-2.5-flash-image", enabled=True, timeout=30),
        )
    )
    company = Company(
        company_id="image-gen-empty-node",
        name="Empty",
        metadata={METADATA_KEY: CompanyAIProviders().to_metadata_dict()},
    )
    user = User(user_id="image-gen-user", name="User", active_company_id="image-gen-empty-node")
    token = set_context(Context(user=user, active_company=company, channel="test"))
    try:
        effective = await resolve_effective_llm_config_for_node(
            _image_node(NodeLLMConfig(), "image_gen"),
            None,
            llm_models_service=make_test_llm_models_service(),
        )
        assert effective.source == "platform_default"
        assert effective.config.provider == "google"
        assert effective.config.model == "gemini-2.5-flash-image"
    finally:
        reset_context(token)
        install_ai_platform(
            ai_platform_config(settings.llm, settings.rag, settings.server, settings.image_gen)
        )


def test_loaded_settings_keep_the_configured_model_id() -> None:
    image_gen = get_settings().image_gen
    assert image_gen.model == "google:gemini-3.1-flash-image"


@pytest.mark.asyncio
async def test_edit_without_references_fails_before_model_resolution() -> None:
    client = ImageGenClient(
        make_test_llm_runtime(),
        ImageGenConfig(model="openai:gpt-4", enabled=True, timeout=12),
    )
    with pytest.raises(ValueError, match=r"image_gen\.edit: references are required"):
        _ = await client.edit(ImageGenSpec(prompt="crop the dish"), turn=capability_turn("image_transform"))


@pytest.mark.asyncio
@pytest.mark.usefixtures("app")
async def test_accepted_model_reports_a_missing_reference_file() -> None:
    client = ImageGenClient(
        make_test_llm_runtime(),
        ImageGenConfig(model="google:gemini-3.1-flash-image", enabled=True, timeout=12),
    )
    resolved = ResolvedAIModel(
        capability=AICapability.IMAGE_EDIT,
        provider="google",
        model="gemini-3.1-flash-image",
    )
    with pytest.raises(ValueError, match="ImageGenClient: reference file not found: missing-file"):
        _ = await client.edit(
            ImageGenSpec(prompt="crop the dish", references=("missing-file",)), turn=capability_turn("image_transform"),
            resolved=resolved,
        )


class _RecordingChat:
    def __init__(self) -> None:
        self.texts: list[str] = []

    async def chat(
        self,
        messages: list[Message],
        *,
        flow_turn: RouterTurn,
        extra_body: JsonObject | None = None,
    ) -> Message:
        _ = extra_body
        assert flow_turn == capability_turn("image_transform")
        self.texts.append(get_message_text(messages[0]))
        return build_a2a_message(
            role=Role.ROLE_AGENT,
            parts=[Part(text="file_0123456789ab")],
        )


class _PromptClient(ImageGenClient):
    def __init__(self, chat: _RecordingChat, model: str | None = None) -> None:
        super().__init__(
            make_test_llm_runtime(),
            ImageGenConfig(enabled=True, model="openrouter:image-test", timeout=12),
            model=model,
        )
        self.routes: list[tuple[str | None, str | None]] = []
        self._chat: _RecordingChat = chat

    @override
    def _image_llm(self, resolved: ResolvedAIModel) -> _RecordingChat:
        self.routes.append((resolved.provider, resolved.model))
        return self._chat

    @override
    async def _load_reference_bytes(
        self,
        reference_file_ids: tuple[str, ...], *, company_id: str,
    ) -> list[tuple[bytes, str]]:
        return [(b"\xff\xd8", "image/jpeg") for _file_id in reference_file_ids]


@pytest.mark.asyncio
async def test_prompt_reaches_the_model_without_a_product_placement_preamble() -> None:
    chat = _RecordingChat()
    client = _PromptClient(chat)
    generated = await client.generate(
        ImageGenSpec(prompt="draw a red cup", transport="openai_chat"), turn=capability_turn("image_transform"),
        resolved=ResolvedAIModel(
            capability=AICapability.IMAGE_GEN,
            provider="openrouter",
            model="image-test",
        ),
    )
    edited = await client.edit(
        ImageGenSpec(prompt="crop the dish only", references=("page-1",)), turn=capability_turn("image_transform"),
        resolved=ResolvedAIModel(
            capability=AICapability.IMAGE_EDIT,
            provider="openrouter",
            model="image-test",
        ),
    )
    assert generated == ImageGenResult(file_ids=["file_0123456789ab"], text="file_0123456789ab")
    assert edited.file_ids == ["file_0123456789ab"]
    assert chat.texts == ["draw a red cup", "crop the dish only"]
    for text in chat.texts:
        assert "FORBIDDEN" not in text
        assert "BASE IMAGE" not in text


def test_google_adapter_owns_image_model_seeds() -> None:
    google = GoogleLLMProviderConfig(
        image_models=["gemini-2.5-flash-image", " gemini-3-pro-image-preview "]
    )
    assert google_image_model_seeds("google", google) == [
        "gemini-2.5-flash-image",
        "gemini-3-pro-image-preview",
    ]
    assert google_image_model_seeds("openrouter", google) == []
    with pytest.raises(
        TypeError,
        match="google model catalog requires GoogleLLMProviderConfig, got OpenAIProviderConfig",
    ):
        _ = google_image_model_seeds("google", OpenAIProviderConfig())
    with pytest.raises(ValueError, match="llm.google.image_models entries must be non-empty"):
        _ = google_image_model_seeds("google", GoogleLLMProviderConfig(image_models=[" "]))


def test_image_node_call_follows_capability() -> None:
    assert image_node_call(AICapability.IMAGE_GEN) == "generate"
    assert image_node_call(AICapability.IMAGE_EDIT) == "edit"
    with pytest.raises(ValueError, match="capability llm_chat is not an image node call"):
        _ = image_node_call(AICapability.LLM_CHAT)


def test_platform_sources_do_not_name_nano_banana() -> None:
    offenders: list[str] = []
    for root in _NAME_ROOTS:
        paths = [root] if root.is_file() else list(root.rglob("*"))
        for path in paths:
            if not path.is_file():
                continue
            if path.suffix not in {".py", ".json", ".mdc", ".yaml", ".yml", ".ts", ".md"}:
                continue
            text = path.read_text(encoding="utf-8")
            lowered = text.lower()
            if any(part in lowered for part in _FORBIDDEN_NAME_PARTS):
                offenders.append(str(path.relative_to(_REPO)))
    assert offenders == []


@pytest.mark.asyncio
async def test_image_tool_model_applies_to_generation_and_editing() -> None:
    client = _PromptClient(_RecordingChat(), model="openrouter:selected-model")
    _ = await client.generate(ImageGenSpec(prompt="a circle", transport="openai_chat"), turn=capability_turn("image_transform"))
    _ = await client.edit(ImageGenSpec(prompt="fill it", references=("source",)), turn=capability_turn("image_transform"))
    assert client.routes == [("openrouter", "selected-model")] * 2
    with pytest.raises(ValueError, match="provider:model"):
        _ = _PromptClient(_RecordingChat(), model="invalid")
