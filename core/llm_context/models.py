"""Строгие контракты компиляции контекста LLM платформы."""

from __future__ import annotations

from typing import Annotated, ClassVar, Literal

from pydantic import (
    AfterValidator,
    ConfigDict,
    Field,
    PrivateAttr,
    field_validator,
    model_validator,
)

from core.llm_context.compaction import (
    ContextRule,
    SummaryPatch,
    SummaryPolicy,
    default_rules,
    validate_rules,
)
from core.models import StrictBaseModel
from core.types import JsonObject

ContextRules = Annotated[list[ContextRule], AfterValidator(validate_rules)]
LLMContextMode = Literal["off", "window", "smart", "agent"]
LLMContextRetrievalMode = Literal["off", "semantic", "lexical", "hybrid"]
LLMContextCompactionMode = Literal["off", "auto", "force"]
LLMContextCacheMode = Literal["off", "auto", "provider_hints"]
LLMContextBudgetName = Literal["tiny", "small", "medium", "large", "max"]
LLMContextBlockKind = Literal[
    "profile",
    "memory",
    "rag",
    "tool_summary",
    "system",
    "skill",
    "custom",
]
LLMContextBlockBudgetScope = Literal[
    "profile",
    "memory",
    "rag",
    "tool_result",
    "skill",
    "custom",
]
LLMContextMessageRole = Literal["system", "user", "assistant", "tool"]


def _default_budgets() -> dict[str, "LLMContextBudget"]:
    return {
        "tiny": LLMContextBudget(
            max_input_tokens=8_000,
            output_reserve_tokens=1_000,
            reasoning_reserve_tokens=0,
            safety_buffer_tokens=500,
            active_window_tokens=2_000,
            memory_tokens=1_000,
            rag_tokens=1_500,
            tool_result_tokens=500,
        ),
        "small": LLMContextBudget(
            max_input_tokens=32_000,
            output_reserve_tokens=2_000,
            reasoning_reserve_tokens=1_000,
            safety_buffer_tokens=1_000,
            active_window_tokens=8_000,
            memory_tokens=6_000,
            rag_tokens=8_000,
            tool_result_tokens=2_000,
        ),
        "medium": LLMContextBudget(
            max_input_tokens=128_000,
            output_reserve_tokens=4_000,
            reasoning_reserve_tokens=4_000,
            safety_buffer_tokens=2_000,
            active_window_tokens=20_000,
            memory_tokens=32_000,
            rag_tokens=32_000,
            tool_result_tokens=8_000,
        ),
        "large": LLMContextBudget(
            max_input_tokens=200_000,
            output_reserve_tokens=6_000,
            reasoning_reserve_tokens=8_000,
            safety_buffer_tokens=4_000,
            active_window_tokens=32_000,
            memory_tokens=64_000,
            rag_tokens=48_000,
            tool_result_tokens=16_000,
        ),
        "max": LLMContextBudget(
            max_input_tokens=200_000,
            output_reserve_tokens=4_000,
            reasoning_reserve_tokens=4_000,
            safety_buffer_tokens=2_000,
            active_window_tokens=64_000,
            memory_tokens=80_000,
            rag_tokens=40_000,
            tool_result_tokens=10_000,
        ),
    }


def _default_profiles() -> dict[str, "LLMContextProfile"]:
    budgets = _default_budgets()
    return {
        "off": LLMContextProfile(
            mode="off",
            budget=budgets["small"],
            retrieval=LLMContextRetrievalPolicy(mode="off", rerank=False),
            compaction="off",
            cache="off",
        ),
        "compact": LLMContextProfile(
            mode="window",
            budget=budgets["small"],
            retrieval=LLMContextRetrievalPolicy(mode="off", rerank=False),
            compaction="auto",
            cache="auto",
        ),
        "standard": LLMContextProfile(
            mode="smart",
            budget=budgets["medium"],
            retrieval=LLMContextRetrievalPolicy(mode="hybrid", top_k=16, rerank=True),
            compaction="auto",
            cache="auto",
        ),
        "agent": LLMContextProfile(
            mode="agent",
            budget=budgets["large"],
            retrieval=LLMContextRetrievalPolicy(mode="hybrid", top_k=32, rerank=True),
            compaction="auto",
            cache="provider_hints",
        ),
    }


class LLMContextBudget(StrictBaseModel):
    """Разрешённый token budget для одного скомпилированного LLM-запроса."""

    max_input_tokens: int = Field(default=128_000, gt=0)
    output_reserve_tokens: int = Field(default=4_000, ge=0)
    reasoning_reserve_tokens: int = Field(default=0, ge=0)
    safety_buffer_tokens: int = Field(default=1_000, ge=0)
    active_window_tokens: int = Field(default=8_000, ge=0)
    memory_tokens: int = Field(default=16_000, ge=0)
    rag_tokens: int = Field(default=12_000, ge=0)
    tool_result_tokens: int = Field(default=4_000, ge=0)

    def document_output(self, window: int | None, output_cap: int | None) -> int:
        """Choose an explicit wire maximum when the caller did not specify one."""
        bound = min(self.max_input_tokens, window or self.max_input_tokens)
        return min(self.output_reserve_tokens or bound, output_cap or bound, bound // 4)

    _output_ceiling: int = PrivateAttr(default=0)

    @property
    def output_ceiling(self) -> int:
        """Verified deployment capacity for this calculation, never a user override."""
        return self._output_ceiling

    def document_attempt(
        self, *, window: int | None, input_cap: int | None, output_cap: int | None, requested: int | None = None,
    ) -> LLMContextBudget:
        """A hard author limit cannot grow. An automatic allocation can use spare combined room."""
        output = requested or self.document_output(window, output_cap)
        ceiling = min(output_cap, self.output_reserve_tokens or output_cap) if output_cap and not requested else output
        budget = self.for_attempt(window=window, output=output, input_cap=input_cap, separate_reasoning=False)
        budget._output_ceiling = ceiling
        return budget

    def for_attempt(
        self, *, window: int | None, output: int | None,
        input_cap: int | None = None, separate_reasoning: bool = True,
    ) -> "LLMContextBudget":
        """Resolve the actual wire limit. An input-only cap does not include generation."""
        combined = min(self.max_input_tokens, window if window is not None else self.max_input_tokens)
        reserve = self.output_reserve_tokens if output is None else output
        reasoning = self.reasoning_reserve_tokens if separate_reasoning else 0
        safety = min(self.safety_buffer_tokens, max(32, min(256, combined // 16))) if not separate_reasoning else self.safety_buffer_tokens
        if input_cap is not None:
            combined = min(combined, input_cap + reserve + reasoning)
        return self.model_copy(update={
            "max_input_tokens": combined,
            "output_reserve_tokens": reserve,
            "reasoning_reserve_tokens": reasoning,
            "safety_buffer_tokens": safety,
        })

    def input_limit(self, window: int | None, output: int | None) -> int:
        return (
            min(self.max_input_tokens, self.max_input_tokens if window is None else window)
            - max(self.output_reserve_tokens, output or 0)
            - self.reasoning_reserve_tokens - self.safety_buffer_tokens
        )

    @model_validator(mode="after")
    def reserves_must_leave_input_room(self) -> "LLMContextBudget":
        reserved = (
            self.output_reserve_tokens
            + self.reasoning_reserve_tokens
            + self.safety_buffer_tokens
        )
        if reserved >= self.max_input_tokens:
            raise ValueError("LLM context budget reserves must be lower than max_input_tokens")
        return self


class LLMContextBudgetPatch(StrictBaseModel):
    """Частичное наложение token budget."""

    max_input_tokens: int | None = Field(default=None, gt=0)
    output_reserve_tokens: int | None = Field(default=None, ge=0)
    reasoning_reserve_tokens: int | None = Field(default=None, ge=0)
    safety_buffer_tokens: int | None = Field(default=None, ge=0)
    active_window_tokens: int | None = Field(default=None, ge=0)
    memory_tokens: int | None = Field(default=None, ge=0)
    rag_tokens: int | None = Field(default=None, ge=0)
    tool_result_tokens: int | None = Field(default=None, ge=0)


class LLMContextRetrievalPolicy(StrictBaseModel):
    """Настройки retrieval после разрешения слоёв."""

    mode: LLMContextRetrievalMode = "off"
    top_k: int = Field(default=8, ge=1, le=256)
    rerank: bool = False
    min_score: float | None = Field(default=None, ge=0.0, le=1.0)
    rrf_k: int | None = Field(default=None, gt=0)
    per_channel_top_k: int | None = Field(default=None, gt=0)
    rerank_max_candidates: int | None = Field(default=None, gt=0)
    freshness_weight: float | None = Field(default=None, ge=0.0, le=1.0)
    freshness_half_life_days: float | None = Field(default=None, gt=0.0)

    @model_validator(mode="after")
    def disabled_retrieval_must_not_rerank(self) -> "LLMContextRetrievalPolicy":
        if self.mode == "off" and self.rerank:
            raise ValueError("retrieval.rerank requires retrieval.mode != 'off'")
        return self


class LLMContextRetrievalPatch(StrictBaseModel):
    """Частичное наложение retrieval."""

    mode: LLMContextRetrievalMode | None = None
    top_k: int | None = Field(default=None, ge=1, le=256)
    rerank: bool | None = None
    min_score: float | None = Field(default=None, ge=0.0, le=1.0)
    rrf_k: int | None = Field(default=None, gt=0)
    per_channel_top_k: int | None = Field(default=None, gt=0)
    rerank_max_candidates: int | None = Field(default=None, gt=0)
    freshness_weight: float | None = Field(default=None, ge=0.0, le=1.0)
    freshness_half_life_days: float | None = Field(default=None, gt=0.0)


class LLMContextProfile(StrictBaseModel):
    """Полностью разрешённый профиль поведения, используемый компилятором."""

    source_links_only: bool = False
    mode: LLMContextMode = "smart"
    budget: LLMContextBudget = Field(default_factory=LLMContextBudget)
    retrieval: LLMContextRetrievalPolicy = Field(default_factory=LLMContextRetrievalPolicy)
    compaction: LLMContextCompactionMode = "auto"
    cache: LLMContextCacheMode = "auto"
    summary: SummaryPolicy = Field(default_factory=SummaryPolicy)
    document_strategy: Literal["auto", "whole"] = "auto"
    document_max_calls: int | None = Field(default=None, ge=1)
    _consumed_calls: int = PrivateAttr(default=0)
    rules: ContextRules = Field(default_factory=default_rules)

    @property
    def document_call_limit(self) -> int:
        return self.document_max_calls or 24

    def after_attempts(self, consumed: int) -> "LLMContextProfile":
        policy = self.model_copy()
        if self.document_max_calls is not None:
            policy.document_max_calls = self.document_max_calls - consumed
        else:
            policy._consumed_calls = consumed
        return policy

    def catalog_call_limit(self, types: int) -> int:
        # A binary partition over N obligations needs at most 2N-1 attempts.
        # Keep the ordinary recovery allowance. An explicit operator cap always wins.
        if self.document_max_calls is not None:
            return self.document_max_calls
        return self.document_call_limit + 2 * max(types - 1, 0) - self._consumed_calls

    @classmethod
    def for_text_packet(cls, output_tokens: int) -> "LLMContextProfile":
        """An internal packet owns its complete text and cannot recursively load history."""
        return cls(
            mode="off", compaction="off", cache="off",
            budget=LLMContextBudget(output_reserve_tokens=output_tokens, safety_buffer_tokens=256),
        )


class LLMContextPatch(StrictBaseModel):
    """Частичное наложение, принимаемое от слоёв company/resource/node/inline."""

    profile: str | None = Field(default=None, min_length=1)
    source_links_only: bool | None = None
    mode: LLMContextMode | None = None
    budget: LLMContextBudgetPatch | LLMContextBudgetName | None = None
    retrieval: LLMContextRetrievalPatch | LLMContextRetrievalMode | None = None
    compaction: LLMContextCompactionMode | None = None
    cache: LLMContextCacheMode | None = None
    summary: SummaryPatch | None = None
    document_strategy: Literal["auto", "whole"] | None = None
    document_max_calls: int | None = Field(default=None, ge=1, le=128)
    rules: ContextRules | None = None

    @field_validator("profile")
    @classmethod
    def profile_must_be_slug(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not all(ch.isalnum() or ch in ("_", "-") for ch in value):
            raise ValueError("profile must contain only letters, digits, '_' or '-'")
        return value


class CompanyContextPatch(LLMContextPatch):
    """Company defaults plus company-owned overrides for shared published flows."""

    flow_overrides: dict[str, LLMContextPatch] | None = Field(default=None, max_length=256)
    lock_summary_model: bool | None = None

    @field_validator("flow_overrides")
    @classmethod
    def validate_flow_ids(cls, values: dict[str, LLMContextPatch] | None) -> dict[str, LLMContextPatch] | None:
        for key in values or {}:
            if not key or key.strip() != key or len(key) > 160 or key in ("__proto__", "constructor", "prototype"):
                raise ValueError("Invalid flow ID")
        return values


class LLMContextConfig(StrictBaseModel):
    """Профили контекста и именованные budget на уровне платформы."""

    default_profile: str = Field(default="off", min_length=1)
    budgets: dict[str, LLMContextBudget] = Field(default_factory=_default_budgets)
    profiles: dict[str, LLMContextProfile] = Field(default_factory=_default_profiles)

    @field_validator("default_profile")
    @classmethod
    def default_profile_must_be_slug(cls, value: str) -> str:
        if not all(ch.isalnum() or ch in ("_", "-") for ch in value):
            raise ValueError("default_profile must contain only letters, digits, '_' or '-'")
        return value

    @field_validator("budgets", "profiles")
    @classmethod
    def keys_must_be_slugs(
        cls,
        value: dict[str, LLMContextBudget] | dict[str, LLMContextProfile],
    ) -> dict[str, LLMContextBudget] | dict[str, LLMContextProfile]:
        for key in value:
            if not key or not all(ch.isalnum() or ch in ("_", "-") for ch in key):
                raise ValueError(f"context profile/budget key is not a slug: {key!r}")
        return value

    @model_validator(mode="after")
    def default_profile_must_exist(self) -> "LLMContextConfig":
        if self.default_profile not in self.profiles:
            raise ValueError(f"default_profile {self.default_profile!r} is absent in profiles")
        return self


class LLMContextBlock(StrictBaseModel):
    """Кандидат блока контекста до упаковки компилятором."""

    kind: LLMContextBlockKind
    budget_scope: LLMContextBlockBudgetScope = "custom"
    role: LLMContextMessageRole = "system"
    content: str = Field(..., min_length=1)
    stable_key: str = Field(..., min_length=1)
    priority: int = Field(default=100, ge=0)
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    token_count: int | None = Field(default=None, ge=0)
    required: bool = False
    source_links: dict[str, str] = Field(default_factory=dict)
    provenance: JsonObject = Field(default_factory=dict)


class LLMContextCompileRequest(StrictBaseModel):
    """Входные данные для компилятора контекста платформы."""

    # Whitespace at a packet boundary belongs to the source, including Markdown indentation.
    model_config: ClassVar[ConfigDict] = ConfigDict(str_strip_whitespace=False)

    messages: list[JsonObject] = Field(default_factory=list)
    candidate_blocks: list[LLMContextBlock] = Field(default_factory=list)
    policy: LLMContextProfile = Field(default_factory=LLMContextProfile)
    tools_schema_tokens: int = Field(default=0, ge=0)
    model_context_length: int | None = Field(default=None, gt=0)
    output_token_reserve: int | None = Field(default=None, ge=0)
    metadata: JsonObject = Field(default_factory=dict)


class LLMContextUsage(StrictBaseModel):
    """Учёт токенов компилятора для tracing и тестов."""

    max_input_tokens: int
    policy_max_input_tokens: int | None = None
    model_context_length: int | None = None
    reserved_tokens: int
    available_input_tokens: int
    active_message_tokens: int
    selected_block_tokens: int
    total_input_tokens: int
    applied_rules: list[str] = Field(default_factory=list)
    summarized_messages: int = 0
    retained_messages: int = 0
    omitted_messages: int = 0
    changed_tool_results: int = 0
    summary_cache_hit: bool = False
    summary_calls: int = 0
    schema_tokens_saved: int = 0
    tool_result_original_tokens: int = 0
    tool_result_compacted_tokens: int = 0
    tool_result_saved_tokens: int = 0
    tool_result_compacted_messages: int = 0


class CompiledLLMContext(StrictBaseModel):
    """Итоговые messages и отладочные данные после компиляции контекста."""

    # Whitespace at a packet boundary belongs to the source, including Markdown indentation.
    model_config: ClassVar[ConfigDict] = ConfigDict(str_strip_whitespace=False)

    messages: list[JsonObject]
    selected_blocks: list[LLMContextBlock] = Field(default_factory=list)
    dropped_blocks: list[LLMContextBlock] = Field(default_factory=list)
    usage: LLMContextUsage
    provider_hints: JsonObject = Field(default_factory=dict)


__all__ = [
    "CompiledLLMContext",
    "LLMContextBlock",
    "LLMContextBlockBudgetScope",
    "LLMContextBlockKind",
    "LLMContextBudget",
    "LLMContextBudgetPatch",
    "LLMContextBudgetName",
    "LLMContextCacheMode",
    "LLMContextCompactionMode",
    "LLMContextCompileRequest",
    "LLMContextConfig",
    "LLMContextMessageRole",
    "LLMContextMode",
    "LLMContextPatch",
    "LLMContextProfile",
    "LLMContextRetrievalMode",
    "LLMContextRetrievalPatch",
    "LLMContextRetrievalPolicy",
    "LLMContextUsage",
]
