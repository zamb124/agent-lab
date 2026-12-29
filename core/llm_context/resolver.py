"""Послойный resolver политик контекста LLM платформы."""

from __future__ import annotations

from core.config import get_settings
from core.context import get_context
from core.llm_context.compaction import SummaryModel
from core.llm_context.merge import deep_merge_dict
from core.llm_context.models import (
    CompanyContextPatch,
    LLMContextConfig,
    LLMContextPatch,
    LLMContextProfile,
)
from core.types import JsonObject, require_json_object

_COMPANY_AI_METADATA_KEY = "ai_providers"


def _patch_to_dict(config: LLMContextConfig, patch: LLMContextPatch | JsonObject) -> JsonObject:
    typed = patch if isinstance(patch, LLMContextPatch) else LLMContextPatch.model_validate(patch)
    patch_data = require_json_object(
        typed.model_dump(mode="python", exclude_none=True, exclude={"flow_overrides", "lock_summary_model"}),
        "llm_context.patch",
    )
    profile_key = patch_data.pop("profile", None)
    expanded: JsonObject = {}

    if isinstance(profile_key, str):
        profile = config.profiles.get(profile_key)
        if profile is None:
            raise ValueError(f"LLM context profile {profile_key!r} is not configured")
        expanded = require_json_object(
            profile.model_dump(mode="python"),
            f"llm_context.profile.{profile_key}",
        )

    budget_value = patch_data.get("budget")
    if isinstance(budget_value, str):
        budget = config.budgets.get(budget_value)
        if budget is None:
            raise ValueError(f"LLM context budget {budget_value!r} is not configured")
        patch_data["budget"] = require_json_object(
            budget.model_dump(mode="python"),
            f"llm_context.budget.{budget_value}",
        )

    retrieval_value = patch_data.get("retrieval")
    if isinstance(retrieval_value, str):
        patch_data["retrieval"] = {"mode": retrieval_value}

    return deep_merge_dict(expanded, patch_data)


def resolve_llm_context_policy(
    *,
    config: LLMContextConfig | None = None,
    company: LLMContextPatch | JsonObject | None = None,
    flow_id: str | None = None,
    resource: LLMContextPatch | JsonObject | None = None,
    node: LLMContextPatch | JsonObject | None = None,
    call: LLMContextPatch | JsonObject | None = None,
) -> LLMContextProfile:
    """
    Разрешает поведение контекста в каноническом порядке платформы.

    Порядок: platform default profile -> company -> resource -> company flow override -> node -> inline call.
    Поздние слои — намеренно узкие patch поверх разрешённой политики.
    """
    effective_config = config or get_settings().llm_context
    base = effective_config.profiles[effective_config.default_profile]
    merged = require_json_object(base.model_dump(mode="python"), "llm_context.base_profile")
    inherited: JsonObject = {}
    scoped = company if isinstance(company, CompanyContextPatch) else (
        CompanyContextPatch.model_validate(company) if isinstance(company, dict) else None
    )
    override = scoped.flow_overrides.get(flow_id) if scoped and scoped.flow_overrides and flow_id else None
    for layer in (scoped or company, resource, override, node, call):
        if layer is None:
            continue
        typed = layer if isinstance(layer, LLMContextPatch) else LLMContextPatch.model_validate(layer)
        patch = _patch_to_dict(effective_config, typed)
        # A preset on a published node must not reset explicit company/flow compaction settings.
        if typed.profile is not None:
            for name in ("summary", "rules", "compaction", "document_strategy", "document_max_calls"):
                if name in inherited:
                    patch[name] = inherited[name]
        explicit = require_json_object(typed.model_dump(
            mode="json", include={"summary", "rules", "compaction", "document_strategy", "document_max_calls"}, exclude_none=True,
        ), "llm_context.compaction")
        inherited = deep_merge_dict(inherited, explicit)
        merged = deep_merge_dict(deep_merge_dict(merged, patch), explicit)
        if merged.get("mode") == "off":
            if typed.mode == "off" or (typed.profile and patch.get("mode") == "off"):
                merged["compaction"] = "off"
                inherited["compaction"] = "off"
            elif typed.compaction in ("auto", "force"):
                # An explicit opt-in can activate an otherwise disabled platform default.
                merged["mode"] = "window"
    if scoped and scoped.lock_summary_model:
        selected = (scoped.summary.model if scoped.summary else None) or base.summary.model
        merged = deep_merge_dict(merged, {"summary": {"model": (
            selected.model_dump(mode="json") if isinstance(selected, SummaryModel)
            else selected
        )}})
    return LLMContextProfile.model_validate(merged)


def context_editor_parent(
    config: LLMContextConfig, *, company: CompanyContextPatch | None = None,
    resource: LLMContextPatch | None = None, flow_id: str | None = None,
) -> JsonObject:
    """Preview presets through the same inheritance and locks used for actual generation."""
    override = company.flow_overrides.get(flow_id) if company and company.flow_overrides and flow_id else None
    profile = next(
        (layer.profile for layer in (override, resource, company) if layer and layer.profile),
        config.default_profile,
    )

    def resolve(name: str | None = None) -> JsonObject:
        policy = resolve_llm_context_policy(
            config=config, company=company, resource=resource, flow_id=flow_id,
            node=LLMContextPatch(profile=name) if name else None,
        )
        return require_json_object(policy.model_dump(mode="json"), "resolved context")

    parent = resolve()
    origins: JsonObject = {}
    for name, layer in (("company", company), ("resource", resource), ("flow", override)):
        if layer is None:
            continue
        if layer.compaction or layer.mode == "off" or layer.profile == "off":
            origins["compaction"] = name
        for field in ("document_strategy", "document_max_calls"):
            if getattr(layer, field) is not None:
                origins[field] = name
        if layer.rules is not None:
            origins["rules"] = name
        if layer.summary:
            for field in layer.summary.model_dump(exclude_none=True):
                origins[field] = name
    if company and company.lock_summary_model:
        origins["model"] = "company"
    return {
        **parent, "profile": profile, "origins": origins,
        "profile_options": {
            name: {k: v for k, v in resolve(name).items() if v != parent.get(k)} for name in config.profiles
        },
        "budget_options": {k: v.model_dump(mode="json") for k, v in config.budgets.items()},
    }


def resolve_company_llm_context_patch() -> CompanyContextPatch | None:
    """Читает patch контекста на уровне company из metadata активной компании."""
    ctx = get_context()
    if ctx is None or ctx.active_company is None:
        return None
    metadata = require_json_object(ctx.active_company.metadata, "company.metadata")
    raw_ai = metadata.get(_COMPANY_AI_METADATA_KEY)
    if raw_ai is None:
        return None
    raw_ai_object = require_json_object(raw_ai, f"company.metadata[{_COMPANY_AI_METADATA_KEY!r}]")
    raw_patch = raw_ai_object.get("llm_context")
    if raw_patch is None:
        return None
    return CompanyContextPatch.model_validate(raw_patch)


__all__ = ["context_editor_parent", "resolve_company_llm_context_patch", "resolve_llm_context_policy"]
