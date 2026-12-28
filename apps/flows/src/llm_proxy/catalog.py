"""Model selection for authenticated Flows clients."""

from __future__ import annotations

from apps.flows.src.llm_proxy.lara_bridge import (
    list_lara_branch_model_ids,
    load_lara_branch_ids,
)
from core.ai.llm_models_service import LLMModelsService, selectable_model_ids
from core.ai.models import ResolvedAIModel
from core.ai.providers import (
    LINNEX_LLM_FREE_MODEL,
    LINNEX_LLM_PROVIDER,
    PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS,
    PROVIDER_INFERENCE,
    AICapability,
    linnex_llms_model_ref,
    split_linnex_llms_model_ref,
)
from core.ai.requirements import AISelection
from core.ai.resolver import resolve_ai_model
from core.office.ai_settings import (
    IMAGE_AUTO_MODEL_ID,
    LARA_MODEL_PREFIX,
    PLATFORM_AUTO_MODEL_ID,
    parse_lara_branch_model_id,
)
from core.websocket import WsCommandError


def _selection(requested_model: str, *, use_mock_auto: bool) -> AISelection:
    if requested_model == PLATFORM_AUTO_MODEL_ID:
        if use_mock_auto:
            return AISelection(provider="mock", model="mock-gpt-4")
        return AISelection(provider=LINNEX_LLM_PROVIDER, model=LINNEX_LLM_FREE_MODEL)
    if requested_model == IMAGE_AUTO_MODEL_ID:
        raise WsCommandError(
            "ws_invalid_payload",
            "model 'image-auto' is only available via /images/generations",
            error_code="image_auto_wrong_endpoint",
        )

    if parse_lara_branch_model_id(requested_model) is not None:
        raise WsCommandError(
            "ws_invalid_payload",
            "lara:<branch> is handled by a separate A2A bridge",
            error_code="lara_model_wrong_path",
        )

    parsed_ref = split_linnex_llms_model_ref(requested_model)
    if parsed_ref is None:
        raise WsCommandError(
            "ws_invalid_payload",
            "model must be 'auto', 'lara:<branch>', 'image-auto' or '<provider>:<model_id>'",
            error_code="llm_proxy_model_invalid",
        )
    provider, model_id = parsed_ref
    if provider == PROVIDER_INFERENCE:
        return AISelection(provider=LINNEX_LLM_PROVIDER, model=requested_model)
    return AISelection(provider=provider, model=model_id)


def resolve_chat_model(requested_model: str, *, use_mock_auto: bool) -> ResolvedAIModel:
    selection = _selection(requested_model, use_mock_auto=use_mock_auto)
    resolved = resolve_ai_model(
        AICapability.LLM_CHAT, selection=selection, include_platform_default=False,
    )
    if resolved is None:
        if selection.provider == LINNEX_LLM_PROVIDER:
            raise WsCommandError(
                "unavailable",
                "linnex_llm is unavailable for the company",
                error_code="linnex_llm_unavailable",
            )
        raise WsCommandError(
            "unavailable",
            f"LLM model {requested_model!r} is unavailable for the company",
            error_code="llm_proxy_model_unavailable",
            error_params={"model": requested_model},
        )
    return resolved


async def read_llm_proxy_model_ids(
    llm_models_service: LLMModelsService, *, requested: str | None = None,
) -> list[str]:
    """List all models for discovery, or only the relevant source for admission."""
    model_ids = [PLATFORM_AUTO_MODEL_ID, IMAGE_AUTO_MODEL_ID]
    if requested is not None:
        requested = requested.strip()
        if not requested or requested in model_ids:
            return model_ids
    if requested is None or requested.startswith(LARA_MODEL_PREFIX):
        model_ids.extend(list_lara_branch_model_ids(await load_lara_branch_ids()))
        if requested is not None:
            return model_ids
    configured_providers = llm_models_service.get_configured_providers_by_capability(
        AICapability.LLM_CHAT,
    )
    providers = [provider for provider in configured_providers if provider in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS]
    if LINNEX_LLM_PROVIDER in configured_providers:
        providers.append(LINNEX_LLM_PROVIDER)
    groups = await llm_models_service.company_model_groups(AICapability.LLM_CHAT, providers)
    for provider, entries in groups.items():
        if provider == LINNEX_LLM_PROVIDER:
            model_ids.extend(model for model in selectable_model_ids(entries) if model.startswith(f"{PROVIDER_INFERENCE}:"))
            continue
        model_ids.extend(linnex_llms_model_ref(provider, model) for model in selectable_model_ids(entries))
    return list(dict.fromkeys(model_ids))


def validate_requested_model(requested_model: str, allowed_model_ids: set[str]) -> str:
    normalized = requested_model.strip()
    if not normalized:
        raise WsCommandError(
            "ws_invalid_payload",
            "model is required",
            error_code="llm_proxy_model_required",
        )
    if normalized.startswith(LARA_MODEL_PREFIX) and parse_lara_branch_model_id(normalized) is None:
        raise WsCommandError(
            "ws_invalid_payload",
            "lara:<branch_id> requires a non-empty branch_id",
            error_code="lara_branch_id_required",
        )
    if normalized not in allowed_model_ids:
        raise WsCommandError(
            "ws_invalid_payload",
            f"model {normalized!r} is not available for LLM proxy",
            error_code="llm_proxy_model_not_allowed",
            error_params={"model": normalized},
        )
    return normalized
