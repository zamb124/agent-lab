"""
Строгая Pydantic-схема per-company AI-настроек, хранится в ``Company.metadata['ai_providers']``.

Единый источник правды для:
- LLM (chat / summarize / format_markdown / codegen / vision / image_gen) — выбор провайдера и BYOK
- Embedding (RAG) — выбор провайдера
- Rerank (RAG) — provider/model override
- Voice STT / TTS / VAD — провайдер и секреты

Кастомные OpenAI-совместимые провайдеры компании (vLLM / Ollama / прокси / шлюз) хранятся в
``custom_providers`` с уникальным slug-id; capability override может ссылаться на них как
``provider="custom:<id>"``.

Список платформенных AI-провайдеров — единственный источник правды:
``core.ai.providers``.
"""

from __future__ import annotations

from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.ai.llm_config import (
    LLMCallConfig,
    router_connection_id,
    validate_fallback_model_configs,
)
from core.ai.providers import (
    LINNEX_LLM_FREE_MODEL,
    LINNEX_LLM_PROVIDER,
    PLATFORM_LLM_PROVIDER_ORDER,
    PROVIDER_INFERENCE,
    AICapability,
    platform_provider_spec,
    provider_display_name,
    split_linnex_llms_model_ref,
    validate_platform_provider_for_capability,
)
from core.ai.providers.specs import CUSTOM_PROVIDER_REF_PREFIX, validate_provider_ref
from core.clients.speech_provider_catalog import validate_synthesis_output
from core.config.router_egress import ProviderEgress
from core.llm_context.models import CompanyContextPatch, LLMContextPatch
from core.models.billing_models import BillingCostOrigin
from core.models.identity_models.contracts import AI_PROVIDERS_METADATA_KEY as METADATA_KEY
from core.types import JsonObject, require_json_object

# Платформенные slug-и LLM-провайдеров компании (без custom_openai_compatible — он внутренний
# и не выбирается компанией напрямую, только через custom:<id>). Источник правды — model_routing.
CUSTOM_PROVIDER_SLUG = "custom_openai_compatible"
PLATFORM_LLM_PROVIDERS: tuple[str, ...] = PLATFORM_LLM_PROVIDER_ORDER
"""Дублирование запрещено: меняйте только ``PLATFORM_LLM_PROVIDER_ORDER``."""


_CAPABILITY_VALUES = tuple(c.value for c in AICapability)
CapabilityLiteral = Literal[
    "llm_chat",
    "llm_summarize",
    "llm_format_markdown",
    "llm_codegen",
    "llm_vision",
    "embedding",
    "rerank",
    "image_gen",
    "image_edit",
    "voice_stt",
    "voice_tts",
    "voice_vad",
]


def _is_custom_ref(value: str) -> bool:
    return value.startswith(CUSTOM_PROVIDER_REF_PREFIX)


def _custom_ref_id(value: str) -> str:
    if not _is_custom_ref(value):
        raise ValueError(f"Not a custom provider ref: {value!r}")
    return value[len(CUSTOM_PROVIDER_REF_PREFIX) :].strip()


def task_connection_id(task: AICapability, provider: str, encrypted: str) -> str:
    return router_connection_id(f"{task.value}/{provider}", encrypted)


class ProviderConnection(BaseModel):
    """Company credential pinned to its original recipient, independently of task defaults."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", hide_input_in_errors=True, frozen=True)
    provider: str
    label: str = Field(min_length=1, max_length=128)
    api_key_encrypted: str = Field(min_length=1, repr=False)
    base_url: str | None = None

    @model_validator(mode="after")
    def check_provider(self) -> "ProviderConnection":
        spec = platform_provider_spec(self.provider)
        if not spec or spec.provider != self.provider or not spec.byok_allowed:
            raise ValueError("This provider does not accept a company key")
        return self

    @property
    def version(self) -> str:
        return router_connection_id(f"edit/{self.provider}/{self.base_url or ''}/{self.label}", self.api_key_encrypted)


class _TaskConnection(BaseModel):
    connection_ref: str | None = None
    api_key_encrypted: str | None = Field(default=None, repr=False)


class CompanyLLMOverride(_TaskConnection):
    """Override LLM-провайдера для одной capability компании.

    - ``provider`` платформенный (см. ``PLATFORM_LLM_PROVIDERS``) или ``custom:<id>``.
    - ``api_key_encrypted`` / ``base_url`` имеют смысл только
      для платформенных провайдеров (BYOK). Для ``custom:<id>`` эти поля игнорируются —
      URL и ключ берутся из ``custom_providers[id]``.
    - ``model`` опционален и используется только для capability без жёстко фиксированной
      платформенной модели; иначе берётся ``platform_defaults`` или alias custom-провайдера.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    provider: str
    base_url: str | None = None
    folder_id: str | None = None
    extra_request_headers: dict[str, str] | None = None
    model: str | None = None
    fallback_models: list[LLMCallConfig] | None = Field(
        default=None,
        description=(
            "Явная company-level fallback policy для capability. Транспортные секреты "
            "внутри fallback запрещены, используйте custom:<id> для BYOK fallback."
        ),
    )

    def connection_id(self, task: AICapability) -> str | None:
        """Router grants remain bound to the task and current credential generation."""
        if not self.api_key_encrypted:
            return None
        return task_connection_id(task, self.provider, self.api_key_encrypted)

    @field_validator("provider")
    @classmethod
    def _v_provider(cls, v: str) -> str:
        return validate_provider_ref(v, allow_custom=True)

    @field_validator("base_url")
    @classmethod
    def _v_base_url(cls, v: str | None) -> str | None:
        if v is None:
            return None
        s = v.strip()
        if not s:
            return None
        if not (s.startswith("http://") or s.startswith("https://")):
            raise ValueError('base_url must start with http:// or https://')
        return s

    @model_validator(mode="after")
    def _v_byok_only_for_platform(self) -> "CompanyLLMOverride":
        if _is_custom_ref(self.provider):
            if (
                self.api_key_encrypted
                or self.base_url
                or self.extra_request_headers
            ):
                raise ValueError(
                    'For provider=custom:<id> fields api_key_encrypted/base_url/'
                    + 'extra_request_headers are unused — set them on custom_providers'
                )
        if self.provider == LINNEX_LLM_PROVIDER:
            if (
                self.api_key_encrypted
                or self.base_url
                or self.folder_id
                or self.extra_request_headers
            ):
                raise ValueError(
                    'provider=linnex_llm is a virtual platform provider; '
                    + "api_key_encrypted/base_url/folder_id/"
                    + 'extra_request_headers must not be set'
                )
            if (
                self.model
                and self.model != LINNEX_LLM_FREE_MODEL
                and split_linnex_llms_model_ref(self.model) is None
            ):
                raise ValueError(
                    "provider=linnex_llm supports model='free' or "
                    + "provider-prefixed free-pool model '<provider>:<model_id>'"
                )
        _ = validate_fallback_model_configs(self.fallback_models, primary=(self.provider, self.model))
        for idx, fallback in enumerate(self.fallback_models or []):
            if fallback.provider is None:
                raise ValueError(f"fallback_models[{idx}].provider is required")
            _ = validate_provider_ref(fallback.provider, allow_custom=True)
            secret_fields = {
                "connection_id": fallback.connection_id,
                "base_url": fallback.base_url,
                "folder_id": fallback.folder_id,
            }
            present_secret_fields = [
                name for name, value in secret_fields.items() if value is not None
            ]
            if present_secret_fields:
                raise ValueError(
                    f"fallback_models[{idx}]: fields {present_secret_fields} are forbidden in "
                    + 'company metadata; use a platform provider without a secret or custom:<id>'
                )
        return self


def _validate_local_transport(
    override: "CompanyEmbeddingOverride | CompanyRerankOverride",
) -> None:
    if override.provider == PROVIDER_INFERENCE and (
        override.base_url or override.api_key_encrypted or override.extra_request_headers
    ):
        raise ValueError("Local model transport and credentials belong to Router")


class CompanyEmbeddingOverride(_TaskConnection):
    """Override embedding-провайдера компании с явной моделью и storage dimension."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    provider: str
    base_url: str | None = None
    extra_request_headers: dict[str, str] | None = None
    model: str
    dimension: int = Field(gt=0)
    mrl_output_dimension: int | None = Field(default=None, gt=0)

    @field_validator("provider")
    @classmethod
    def _v_provider(cls, v: str) -> str:
        s = v.strip()
        if _is_custom_ref(s):
            return validate_provider_ref(s, allow_custom=True)
        return validate_platform_provider_for_capability(s, AICapability.EMBEDDING)

    @field_validator("model")
    @classmethod
    def _v_model(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError('embedding.model cannot be empty')
        return s

    @model_validator(mode="after")
    def _v_byok_only_for_platform(self) -> "CompanyEmbeddingOverride":
        _validate_local_transport(self)
        if self.provider == LINNEX_LLM_PROVIDER:
            raise ValueError('provider=linnex_llm does not support embedding')
        if self.mrl_output_dimension is not None and self.mrl_output_dimension > self.dimension:
            raise ValueError('embedding.mrl_output_dimension cannot exceed embedding.dimension')
        if _is_custom_ref(self.provider):
            if self.api_key_encrypted or self.base_url or self.extra_request_headers:
                raise ValueError(
                    'BYOK fields are unused for embedding provider=custom:<id>'
                )
        return self


class CompanyRerankOverride(_TaskConnection):
    """Override rerank capability компании.

    ``enabled=false`` disables rerank explicitly. Enabled rerank is always a
    real provider/model selection; no pseudo-provider is allowed.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    enabled: bool = True
    provider: str | None = None
    model: str | None = None
    base_url: str | None = None
    extra_request_headers: dict[str, str] | None = None

    @field_validator("provider")
    @classmethod
    def _v_provider(cls, v: str | None) -> str | None:
        if v is None:
            return None
        s = v.strip()
        if _is_custom_ref(s):
            return validate_provider_ref(s, allow_custom=True)
        return validate_platform_provider_for_capability(s, AICapability.RERANK)

    @field_validator("model")
    @classmethod
    def _v_model(cls, v: str | None) -> str | None:
        if v is None:
            return None
        s = v.strip()
        return s or None

    @field_validator("base_url")
    @classmethod
    def _v_base_url(cls, v: str | None) -> str | None:
        if v is None:
            return None
        s = v.strip()
        if not s:
            return None
        if not (s.startswith("http://") or s.startswith("https://")):
            raise ValueError('rerank.base_url must start with http:// or https://')
        return s

    @model_validator(mode="after")
    def _v_consistency(self) -> "CompanyRerankOverride":
        _validate_local_transport(self)
        if not self.enabled:
            if self.model or self.api_key_encrypted or self.base_url or self.extra_request_headers:
                raise ValueError('rerank enabled=false does not accept model/api_key/base_url/headers')
            if self.provider is not None:
                raise ValueError('rerank enabled=false does not accept provider')
            return self
        if self.provider is None:
            raise ValueError('rerank.provider is required when enabled=true')
        if not self.model:
            raise ValueError('rerank.model is required for an enabled provider')
        if _is_custom_ref(self.provider):
            if self.api_key_encrypted or self.base_url or self.extra_request_headers:
                raise ValueError('BYOK fields are unused for rerank provider=custom:<id>')
        return self


class CompanyVoiceOverride(_TaskConnection):
    """Override провайдера речи компании (один из stt/tts/vad)."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", hide_input_in_errors=True)

    provider: str
    model: str | None = None
    voice: str | None = None
    language: str | None = None
    sample_rate: int | None = Field(default=None, gt=0)
    response_format: Literal["wav", "mp3", "ogg", "pcm", "lpcm"] | None = None

    @field_validator("provider")
    @classmethod
    def _v_provider(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError('voice provider cannot be empty')
        if _is_custom_ref(s):
            return validate_provider_ref(s, allow_custom=True)
        if not all(c.isalnum() or c in ("-", "_") for c in s) or len(s) > 32:
            raise ValueError(f"voice provider {v!r} is invalid")
        return s

    @model_validator(mode="after")
    def _check_transport(self) -> "CompanyVoiceOverride":
        if self.api_key_encrypted and self.provider != "cloud_ru":
            raise ValueError("Router accepts a key on the speech profile only for Cloud.ru")
        return self

    @property
    def uses_company_key(self) -> bool:
        return override_cost_origin(self) == "company"


def override_cost_origin(
    override: CompanyLLMOverride | CompanyEmbeddingOverride | CompanyRerankOverride | CompanyVoiceOverride,
) -> BillingCostOrigin:
    """Payer of a saved task override. Reading the catalog never requires a plaintext key."""
    if _is_custom_ref(override.provider or "") or (override.api_key_encrypted or "").strip():
        return "company"
    if not isinstance(override, CompanyVoiceOverride) and override.base_url:
        return "company"
    return "platform"


class CompanyCustomOpenAICompatibleProvider(BaseModel):
    """OpenAI-совместимый endpoint компании (vLLM / Ollama / прокси / корпоративный шлюз)."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    supported_capabilities: ClassVar[tuple[str, ...]] = tuple(
        cap.value for cap in AICapability if cap != AICapability.VOICE_VAD
    )

    id: Annotated[str, Field(min_length=1, max_length=32)]
    label: Annotated[str, Field(min_length=1, max_length=128)]
    base_url: str
    api_key_encrypted: str
    extra_request_headers: dict[str, str] | None = None
    extra_request_body: JsonObject | None = None
    rerank_path: str | None = None
    capabilities: list[CapabilityLiteral] = Field(default_factory=list)
    model_by_capability: dict[str, str] = Field(default_factory=dict)

    @field_validator("id")
    @classmethod
    def _v_id(cls, v: str) -> str:
        s = v.strip()
        if not all(c.isalnum() or c in ("-", "_") for c in s):
            raise ValueError(f"custom provider id {v!r} is invalid (a-z A-Z 0-9 _ -)")
        return s

    @field_validator("base_url")
    @classmethod
    def _v_base_url(cls, v: str) -> str:
        s = v.strip()
        if not (s.startswith("http://") or s.startswith("https://")):
            raise ValueError('base_url must start with http:// or https://')
        return s

    @field_validator("rerank_path")
    @classmethod
    def _v_rerank_path(cls, v: str | None) -> str | None:
        if v is None:
            return None
        s = v.strip()
        if not s:
            return None
        if not s.startswith("/"):
            raise ValueError('rerank_path must start with /')
        return s

    @property
    def connection_id(self) -> str:
        return router_connection_id(f"{CUSTOM_PROVIDER_REF_PREFIX}{self.id}", self.api_key_encrypted)

    def validate_connection(self) -> None:
        """Проверки нового подключения и правок без блокировки чтения метаданных компании."""
        if not self.capabilities or not set(self.capabilities).issubset(self.supported_capabilities):
            raise ValueError("Select supported custom provider capabilities")
        if len(set(self.capabilities)) != len(self.capabilities):
            raise ValueError("Duplicate provider capabilities")
        if not self.model_by_capability.keys() <= set(self.capabilities):
            raise ValueError("Models must belong to selected capabilities")
        if any(not value.strip() for value in self.model_by_capability.values()):
            raise ValueError("Model ID cannot be blank")

    @model_validator(mode="after")
    def _v_consistency(self) -> "CompanyCustomOpenAICompatibleProvider":
        if "rerank" in self.capabilities and not self.rerank_path:
            raise ValueError("capabilities contains 'rerank' but rerank_path is not set")
        for cap in self.model_by_capability.keys():
            if cap not in _CAPABILITY_VALUES:
                raise ValueError(f"model_by_capability: unknown capability {cap!r}")
        return self


class CompanyAIProviders(BaseModel):
    """Корневая схема ``Company.metadata['ai_providers']``."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", hide_input_in_errors=True)

    egress: dict[str, ProviderEgress] | None = None
    connections: dict[str, ProviderConnection] = Field(default_factory=dict)
    custom_providers: list[CompanyCustomOpenAICompatibleProvider] = Field(default_factory=list)

    llm_chat: CompanyLLMOverride | None = None
    llm_summarize: CompanyLLMOverride | None = None
    llm_format_markdown: CompanyLLMOverride | None = None
    llm_codegen: CompanyLLMOverride | None = None
    llm_vision: CompanyLLMOverride | None = None
    embedding: CompanyEmbeddingOverride | None = None
    rerank: CompanyRerankOverride | None = None
    llm_context: CompanyContextPatch | None = None
    image_gen: CompanyLLMOverride | None = None
    image_edit: CompanyLLMOverride | None = None
    voice_stt: CompanyVoiceOverride | None = None
    voice_tts: CompanyVoiceOverride | None = None
    voice_vad: CompanyVoiceOverride | None = None

    @field_validator("llm_context", mode="before")
    @classmethod
    def company_context(cls, value: LLMContextPatch | JsonObject | None) -> JsonObject | None:
        return value.model_dump(exclude_none=True) if isinstance(value, LLMContextPatch) else value

    @model_validator(mode="after")
    def _bind_connections(self) -> "CompanyAIProviders":
        # Old per-task keys get stable, distinct references on read. No plaintext or
        # comparison of masked keys. Persist only the reference on the next write.
        for task in AICapability:
            current = self.get_capability_override(task)
            if current is None or not current.provider:
                if current is not None and current.connection_ref is not None:
                    raise ValueError("A connection requires a provider")
                continue
            ref = current.connection_ref
            target = None if isinstance(current, CompanyVoiceOverride) else current.base_url
            if ref is None:
                if not current.api_key_encrypted:
                    continue
                ref = router_connection_id(f"import/{task.value}/{current.provider}", current.api_key_encrypted)
                name = provider_display_name(current.provider)
                names = {item.label.casefold() for item in self.connections.values() if item.provider == current.provider}
                label = name
                suffix = 1
                while label.casefold() in names:
                    suffix += 1
                    label = f"{name} {suffix}"
                self.connections[ref] = ProviderConnection(
                    provider=current.provider, label=label, base_url=target, api_key_encrypted=current.api_key_encrypted,
                )
            connection = self.connections.get(ref)
            if not connection or connection.provider != current.provider or connection.base_url != target:
                raise ValueError("Unknown connection or provider address mismatch")
            bound = current.model_copy(update={"connection_ref": ref, "api_key_encrypted": connection.api_key_encrypted})
            setattr(self, task.value, type(current).model_validate(bound.model_dump()))
        return self

    def connection_tasks(self, ref: str) -> list[str]:
        return [
            task.value for task in AICapability
            if (item := self.get_capability_override(task)) and item.connection_ref == ref
        ]

    @model_validator(mode="after")
    def _v_unique_custom_ids_and_refs(self) -> "CompanyAIProviders":
        ids = [p.id for p in self.custom_providers]
        if len(ids) != len(set(ids)):
            dups = sorted({i for i in ids if ids.count(i) > 1})
            raise ValueError(f"custom_providers: duplicate ids {dups}")
        custom_index = {p.id: p for p in self.custom_providers}

        for cap, ov in (
            ("llm_chat", self.llm_chat),
            ("llm_summarize", self.llm_summarize),
            ("llm_format_markdown", self.llm_format_markdown),
            ("llm_codegen", self.llm_codegen),
            ("llm_vision", self.llm_vision),
            ("image_gen", self.image_gen),
            ("image_edit", self.image_edit),
        ):
            if ov is None:
                continue
            self._check_provider_ref(ov.provider, capability=cap, custom_index=custom_index)
            for fallback in ov.fallback_models or []:
                if fallback.provider and _is_custom_ref(fallback.provider):
                    self._check_provider_ref(
                        fallback.provider,
                        capability=cap,
                        custom_index=custom_index,
                    )

        if self.embedding is not None:
            self._check_provider_ref(
                self.embedding.provider, capability="embedding", custom_index=custom_index
            )
        if self.rerank is not None:
            ref = self.rerank.provider
            if ref is not None and _is_custom_ref(ref):
                self._check_provider_ref(ref, capability="rerank", custom_index=custom_index)
        for cap, voice in (
            ("voice_stt", self.voice_stt),
            ("voice_tts", self.voice_tts),
            ("voice_vad", self.voice_vad),
        ):
            if voice is not None:
                if cap != "voice_tts" and (voice.voice or voice.response_format):
                    raise ValueError("voice and response_format apply only to TTS")
                if cap == "voice_stt" and voice.sample_rate is not None:
                    raise ValueError("STT sample rate is determined by the input")
                if cap == "voice_tts":
                    validate_synthesis_output(voice.provider, voice.response_format, voice.sample_rate)
                if cap == "voice_vad" and _is_custom_ref(voice.provider):
                    raise ValueError("voice_vad: custom providers are not supported")
                self._check_provider_ref(voice.provider, capability=cap, custom_index=custom_index)

        return self

    @staticmethod
    def _check_provider_ref(
        ref: str,
        *,
        capability: str,
        custom_index: dict[str, CompanyCustomOpenAICompatibleProvider],
    ) -> None:
        if not _is_custom_ref(ref):
            _ = validate_platform_provider_for_capability(ref, AICapability(capability))
            return
        cid = _custom_ref_id(ref)
        if cid not in custom_index:
            raise ValueError(
                f"capability={capability}: ref {ref!r} not found in custom_providers"
            )
        prov = custom_index[cid]
        if capability not in prov.capabilities:
            raise ValueError(
                f"capability={capability}: custom_provider {cid!r} does not support it "
                + f"(capabilities={prov.capabilities})"
            )

    @classmethod
    def from_metadata(cls, metadata: JsonObject) -> "CompanyAIProviders":
        """Парсит ``metadata['ai_providers']``; пустой/отсутствующий → пустая модель."""
        raw = metadata.get(METADATA_KEY)
        if raw is None:
            return cls()
        return cls.model_validate(
            require_json_object(raw, f"company.metadata[{METADATA_KEY!r}]")
        )

    def speech_profile(self, kind: Literal["stt", "tts", "vad"]) -> CompanyVoiceOverride | None:
        match kind:
            case "stt":
                return self.voice_stt
            case "tts":
                return self.voice_tts
            case "vad":
                return self.voice_vad

    def with_speech_profile(
        self, kind: Literal["stt", "tts", "vad"], profile: CompanyVoiceOverride | None,
    ) -> "CompanyAIProviders":
        previous = self.speech_profile(kind)
        if (previous and profile and previous.connection_ref and previous.provider == profile.provider
                and previous.api_key_encrypted == profile.api_key_encrypted):
            profile = profile.model_copy(update={"connection_ref": previous.connection_ref})
        updated = self.model_copy(update={f"voice_{kind}": profile})
        return CompanyAIProviders.model_validate(updated.to_metadata_dict())

    def to_metadata_dict(self) -> JsonObject:
        """Сериализация для записи в ``Company.metadata[METADATA_KEY]``."""
        excluded: dict[str, set[str]] = {
            task.value: {"api_key_encrypted"} for task in AICapability
            if (item := self.get_capability_override(task)) and item.connection_ref
        }
        data = require_json_object(self.model_dump(mode="json", exclude_none=True, exclude=excluded))
        if not self.connections:
            _ = data.pop("connections", None)
        return data

    def find_custom(self, custom_id: str) -> CompanyCustomOpenAICompatibleProvider:
        for p in self.custom_providers:
            if p.id == custom_id:
                return p
        raise KeyError(f"custom provider {custom_id!r} not found")

    def get_capability_override(
        self, capability: AICapability
    ) -> CompanyLLMOverride | CompanyEmbeddingOverride | CompanyRerankOverride | CompanyVoiceOverride | None:
        match capability:
            case AICapability.LLM_CHAT:
                return self.llm_chat
            case AICapability.LLM_SUMMARIZE:
                return self.llm_summarize
            case AICapability.LLM_FORMAT_MARKDOWN:
                return self.llm_format_markdown
            case AICapability.LLM_CODEGEN:
                return self.llm_codegen
            case AICapability.LLM_VISION:
                return self.llm_vision
            case AICapability.EMBEDDING:
                return self.embedding
            case AICapability.RERANK:
                return self.rerank
            case AICapability.IMAGE_GEN:
                return self.image_gen
            case AICapability.IMAGE_EDIT:
                return self.image_edit
            case AICapability.VOICE_STT:
                return self.voice_stt
            case AICapability.VOICE_TTS:
                return self.voice_tts
            case AICapability.VOICE_VAD:
                return self.voice_vad


__all__ = [
    "AICapability",
    "CapabilityLiteral",
    "CompanyAIProviders",
    "ProviderConnection",
    "CompanyCustomOpenAICompatibleProvider",
    "CompanyEmbeddingOverride",
    "CompanyLLMOverride",
    "LLMContextPatch",
    "CompanyRerankOverride",
    "CompanyVoiceOverride",
    "CUSTOM_PROVIDER_REF_PREFIX",
    "CUSTOM_PROVIDER_SLUG",
    "LINNEX_LLM_FREE_MODEL",
    "LINNEX_LLM_PROVIDER",
    "METADATA_KEY",
    "PLATFORM_LLM_PROVIDERS",
]
