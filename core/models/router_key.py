"""Least-privilege grant for an application using the Router data plane."""

from decimal import Decimal
from typing import TYPE_CHECKING, Annotated, ClassVar, Literal, Self

from pydantic import ConfigDict, Field, model_validator

from core.models.base import StrictBaseModel
from core.models.billing_models import BillingCostOrigin
from core.utils.time import Instant

if TYPE_CHECKING:
    from core.ai.company_settings.schema import CapabilityLiteral

ROUTER_METHOD_CAPABILITIES: dict[str, "CapabilityLiteral"] = {
    "chat/completions": "llm_chat", "responses": "llm_chat", "embeddings": "embedding",
    "images/generations": "image_gen", "images/edits": "image_edit", "rerank": "rerank",
    "audio/transcriptions": "voice_stt", "audio/speech": "voice_tts",
    "messages": "llm_chat", "generateContent": "llm_chat", "streamGenerateContent": "llm_chat",
}

MAX_ROUTER_MODELS = 256
MAX_ROUTER_OFFERS = MAX_ROUTER_MODELS * len(ROUTER_METHOD_CAPABILITIES)
ROUTER_SCOPE = "router:invoke"
ROUTER_KEY_PREFIX = "lnxr_"

type RouterMethod = Annotated[
    Literal[
        "chat/completions", "responses", "messages", "generateContent", "streamGenerateContent",
        "embeddings", "rerank", "images/generations", "images/edits", "audio/speech", "audio/transcriptions",
    ],
    Field(json_schema_extra={"x-wire-values": True, "x-wire-groups": dict(ROUTER_METHOD_CAPABILITIES)}),
]
type ModelName = Annotated[str, Field(min_length=1, max_length=255, pattern=r"^[^\s*\x00-\x1f\x7f]+$")]


type RouterKeyId = Annotated[str, Field(pattern=r"^key_[A-Za-z0-9_-]{22}$")]
type RouterProjectId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")]
type RouterProjectCheck = Literal[
    "within_limit", "pending_rate", "project_byok_quota_exceeded", "project_daily_limit_exceeded",
]
type RouterOfferId = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
type RouterDailyLimit = Annotated[Decimal, Field(gt=0, allow_inf_nan=False, max_digits=18, decimal_places=8)]


class RouterImageParameter(StrictBaseModel):
    type: Literal["boolean", "range", "enum"]
    min: int | None = None
    max: int | None = None
    min_edge: int | None = None
    max_pixels: int | None = None
    values: list[str] | None = None


type RouterChatProfile = Literal["text_chat_v1", "function_chat_v1", "vision_chat_v1"]


class RouterRecipientChoice(StrictBaseModel):
    """A narrower grant, scoped to one publication. Never carries a credential reference."""

    choice_id: RouterOfferId
    provider: ModelName
    connection_label: Annotated[str, Field(min_length=1, max_length=128)] | None = None


class RouterPublication(StrictBaseModel):
    """Ordered recipients approved as equivalent for one exact model version."""

    publication_id: RouterOfferId
    profile: RouterChatProfile
    version: ModelName
    providers: list[ModelName] = Field(min_length=1, max_length=16)
    choices: list[RouterRecipientChoice] = Field(default_factory=list, max_length=32)


class RouterProjectMethod(StrictBaseModel):
    """Admin preview. Public invocation keys never receive connection identifiers."""

    offer_id: RouterOfferId
    publication: RouterPublication | None = None
    project_check: RouterProjectCheck
    maximum_token_rub: Decimal | None
    maximum_usd: Decimal | None
    method: RouterMethod
    context_length: int | None = Field(default=None, gt=0)
    provider_label: Annotated[str, Field(min_length=1, max_length=255)]
    byok_task: Annotated[str, Field(min_length=1, max_length=64)] | None = None
    image_parameters: dict[str, RouterImageParameter] | None = None
    provider: Annotated[str, Field(min_length=1, max_length=255)]


class RouterKeyPolicy(StrictBaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(str_strip_whitespace=False)

    project_id: RouterProjectId
    billing_mode: Literal["byok", "managed"]
    grants: dict[ModelName, Annotated[list[RouterMethod], Field(min_length=1)]] = Field(min_length=1, max_length=MAX_ROUTER_MODELS)
    expires_at: Instant
    daily_limit_rub: RouterDailyLimit | None = None
    publications: dict[ModelName, RouterOfferId] | None = Field(default=None, min_length=1, max_length=MAX_ROUTER_MODELS)

    @model_validator(mode="after")
    def check_scope(self) -> Self:
        if self.billing_mode == "byok" and self.daily_limit_rub is not None:
            raise ValueError("BYOK has no Managed budget")
        if any(len(set(methods)) != len(methods) for methods in self.grants.values()):
            raise ValueError("Duplicate method for model")
        if self.publications and any(self.grants.get(model) != ["chat/completions"] for model in self.publications):
            raise ValueError("Publication requires an explicit chat grant")
        return self

    def allows(self, model: str, method: str) -> bool:
        return method in self.grants.get(model, ())

    @property
    def cost_origin(self) -> BillingCostOrigin:
        return "company" if self.billing_mode == "byok" else "platform"
