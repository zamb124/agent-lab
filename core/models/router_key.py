"""Least-privilege grant for an application using the Router data plane."""

from decimal import Decimal
from typing import TYPE_CHECKING, Annotated, Literal, Self

from pydantic import Field, model_validator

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


type RouterProjectId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")]
type RouterDailyLimit = Annotated[Decimal, Field(gt=0, allow_inf_nan=False, max_digits=18, decimal_places=8)]


class RouterImageParameter(StrictBaseModel):
    type: Literal["boolean", "range", "enum"]
    min: int | None = None
    max: int | None = None
    min_edge: int | None = None
    max_pixels: int | None = None
    values: list[str] | None = None


class RouterProjectMethod(StrictBaseModel):
    """Admin preview. Public invocation keys never receive connection identifiers."""

    method: RouterMethod
    context_length: int | None = Field(default=None, gt=0)
    provider_label: Annotated[str, Field(min_length=1, max_length=255)]
    byok_task: Annotated[str, Field(min_length=1, max_length=64)] | None = None
    image_parameters: dict[str, RouterImageParameter] | None = None
    provider: Annotated[str, Field(min_length=1, max_length=255)]


class RouterProjectCatalog(StrictBaseModel):
    """One model alias may use different connections for different methods."""

    project_id: RouterProjectId
    byok: dict[str, list[RouterProjectMethod]]
    managed: dict[str, list[RouterProjectMethod]]


class RouterKeyPolicy(StrictBaseModel):
    project_id: RouterProjectId
    billing_mode: Literal["byok", "managed"]
    models: list[ModelName] = Field(min_length=1, max_length=256)
    methods: list[RouterMethod] = Field(min_length=1)
    expires_at: Instant
    daily_limit_rub: RouterDailyLimit | None = None

    @model_validator(mode="after")
    def check_scope(self) -> Self:
        if self.billing_mode == "byok" and self.daily_limit_rub is not None:
            raise ValueError("BYOK has no Managed budget")
        if len(set(self.models)) != len(self.models) or len(set(self.methods)) != len(self.methods):
            raise ValueError("Duplicate model or method")
        return self

    @property
    def cost_origin(self) -> BillingCostOrigin:
        return "company" if self.billing_mode == "byok" else "platform"
