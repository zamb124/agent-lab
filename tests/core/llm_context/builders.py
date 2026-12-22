from __future__ import annotations

from core.llm_context import (
    LLMContextBudget,
    LLMContextConfig,
    LLMContextProfile,
    LLMContextRetrievalPolicy,
)


def context_config() -> LLMContextConfig:
    small = LLMContextBudget(
        max_input_tokens=1_000,
        output_reserve_tokens=100,
        reasoning_reserve_tokens=0,
        safety_buffer_tokens=50,
        active_window_tokens=100,
        memory_tokens=100,
        rag_tokens=100,
        tool_result_tokens=50,
    )
    large = LLMContextBudget(
        max_input_tokens=10_000,
        output_reserve_tokens=500,
        reasoning_reserve_tokens=500,
        safety_buffer_tokens=100,
        active_window_tokens=1_000,
        memory_tokens=2_000,
        rag_tokens=2_000,
        tool_result_tokens=500,
    )
    return LLMContextConfig(
        default_profile="compact",
        budgets={"small": small, "large": large},
        profiles={
            "compact": LLMContextProfile(
                mode="window",
                budget=small,
                retrieval=LLMContextRetrievalPolicy(mode="off", rerank=False),
                compaction="auto",
                cache="auto",
            ),
            "agent": LLMContextProfile(
                mode="agent",
                budget=large,
                retrieval=LLMContextRetrievalPolicy(mode="hybrid", top_k=32, rerank=True),
                compaction="auto",
                cache="provider_hints",
            ),
        },
    )
