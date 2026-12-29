"""Token ceilings in the provider catalog, deployment and Router request."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.ai.providers import AICapability
from core.types import MAX_TOKEN_LIMIT, JsonObject, JsonValue

if TYPE_CHECKING:
    from core.config.models import LLMConfig

WINDOW_REQUIRED = frozenset({AICapability.LLM_SUMMARIZE, AICapability.LLM_FORMAT_MARKDOWN})


def positive_tokens(raw: JsonValue) -> int | None:
    if isinstance(raw, str):
        value = raw.strip()
        if value.isascii() and value.isdecimal() and len(value) <= 10:
            raw = int(value)
    return raw if type(raw) is int and 0 < raw <= MAX_TOKEN_LIMIT else None


def lower_limit(*limits: int | None) -> int | None:
    return min((size for value in limits if (size := positive_tokens(value)) is not None), default=None)


def deployment_window(
    llm: LLMConfig, provider: str, model: str, *, base_url: str | None = None,
) -> int | None:
    """Scope overrides to the deployment. Bare IDs belong to the default public provider."""
    if provider == "custom_openai_compatible":
        if not base_url:
            return None
        key = f"{base_url.rstrip('/')}:{model}"
    else:
        key = f"{provider}:{model}"
        if key not in llm.models and provider == llm.provider:
            key = model
    config = llm.models.get(key)
    return positive_tokens(config.context_length) if config else None


def custom_model_eligible(llm: LLMConfig, capability: AICapability, base_url: str, model: str | None) -> bool:
    return capability not in WINDOW_REQUIRED or bool(
        model and deployment_window(llm, "custom_openai_compatible", model, base_url=base_url)
    )


@dataclass(frozen=True, slots=True)
class ModelTokenLimits:
    window: int | None
    input: int | None
    output: int | None

    @classmethod
    def from_catalog(
        cls, payload: JsonObject, *, provider: str | None = None, window: int | None = None,
    ) -> ModelTokenLimits:
        nested = payload.get("top_provider")
        sources = [payload, nested] if isinstance(nested, dict) else [payload]
        metadata = payload.get("metadata")
        if provider == "deepinfra" and isinstance(metadata, dict):
            sources.append(metadata)

        def cap(*fields: str) -> int | None:
            return lower_limit(*(positive_tokens(source.get(key)) for source in sources for key in fields))

        shared = cap("context_length", "contextLength", "context_window", "contextWindow", "max_context_length")
        prompt = cap("max_prompt_tokens", "max_input_tokens", "inputTokenLimit")
        output = cap("maxTokens", "max_tokens", "max_completion_tokens", "max_output_tokens", "outputTokenLimit")
        # For an API advertising separate input/output limits the prompt is bounded
        # independently. Do not charge generation against the prompt a second time.
        separate = cap("inputTokenLimit")
        if shared is None and separate and (completion := cap("outputTokenLimit")):
            shared = positive_tokens(separate + completion)
        # A broker may route to any listed backend. A single known child is not
        # evidence for its siblings, even when it happens to be first in the list.
        routes = payload.get("providers")
        if provider == "huggingface" and isinstance(routes, list) and routes:
            children = [cls.from_catalog(route) for route in routes if isinstance(route, dict)]
            if len(children) == len(routes) and all(child.window for child in children):
                shared = lower_limit(shared, *(child.window for child in children))
            prompt = lower_limit(prompt, *(child.input for child in children))
            output = lower_limit(output, *(child.output for child in children))
        merged = payload.get("sources")
        if isinstance(merged, list) and len(payload) == 1:
            for part in merged:
                if isinstance(part, dict):
                    limits = cls.from_catalog(part, provider=provider)
                    shared = lower_limit(shared, limits.window)
                    prompt = lower_limit(prompt, limits.input)
                    output = lower_limit(output, limits.output)
        return cls(lower_limit(window, shared), prompt, output)
