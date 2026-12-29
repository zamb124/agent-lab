"""HTTP/WS контракты parent LLM context: один payload на REST и command-router."""

from __future__ import annotations

from core.llm_context.models import CompanyContextPatch
from core.models import StrictBaseModel
from core.types import JsonObject


class LlmContextResolveParentRequest(StrictBaseModel):
    company_draft: CompanyContextPatch | None = None
    flow_id: str | None = None
    llm_context_resource_key: str | None = None
    flow_resources: dict[str, JsonObject] = {}
    node_resources: dict[str, JsonObject] = {}


class LlmContextResolveParentResponse(StrictBaseModel):
    resolved: JsonObject
    summary_models: list[JsonObject]
    model_locked: bool
    profiles: list[str]
    budgets: list[str]
