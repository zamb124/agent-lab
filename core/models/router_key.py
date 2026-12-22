"""Least-privilege grant for an application using the Router data plane."""

from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from core.models.base import StrictBaseModel
from core.models.billing_models import BillingCostOrigin
from core.utils.time import Instant

ROUTER_SCOPE = "router:invoke"
ROUTER_KEY_PREFIX = "lnxr_"

type RouterMethod = Literal[
    "chat/completions", "responses", "messages", "generateContent", "streamGenerateContent",
    "embeddings", "rerank", "images/generations", "images/edits", "audio/speech", "audio/transcriptions",
]
type ModelName = Annotated[str, Field(min_length=1, max_length=255, pattern=r"^[^\s*\x00-\x1f\x7f]+$")]


type RouterProjectId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")]
type RouterDailyLimit = Annotated[Decimal, Field(gt=0, allow_inf_nan=False, max_digits=18, decimal_places=8)]


class RouterProjectCatalog(StrictBaseModel):
    """Public model IDs and methods only. A preview cannot grant access."""

    project_id: RouterProjectId
    byok: dict[str, list[RouterMethod]]
    managed: dict[str, list[RouterMethod]]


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
