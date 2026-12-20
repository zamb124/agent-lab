"""Тул суммаризации текста через capability text.summarize (Sandbox)."""

from __future__ import annotations

from apps.flows.src.tools.sandbox_tool import sandbox_tool
from apps.flows.tools.tool_access import STANDARD_USER_TOOL_GROUPS
from core.text_transforms.models import SummarizeTextArgs

summarize_text = sandbox_tool(
    name="summarize_text",
    description=(
        "Кратко суммирует текст через платформенный LLM. "
        "Провайдер и модель сначала берутся из company capability settings. "
        "Исполнение — capability text.summarize через Sandbox."
    ),
    tags=["text"],
    parameters_model=SummarizeTextArgs,
    permission=list(STANDARD_USER_TOOL_GROUPS),
)
