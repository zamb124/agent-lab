"""Тул: структурировать текст в Markdown через capability text.format_markdown (Sandbox)."""

from __future__ import annotations

from apps.flows.src.tools.sandbox_tool import sandbox_tool
from apps.flows.tools.tool_access import STANDARD_USER_TOOL_GROUPS
from core.text_transforms.models import FormatTextMarkdownArgs

format_text_markdown = sandbox_tool(
    name="format_text_markdown",
    description=(
        "Превращает произвольный текст в аккуратный Markdown. "
        "Провайдер и модель берутся из company capability llm_format_markdown. "
        "Исполнение — capability text.format_markdown через Sandbox."
    ),
    tags=["text"],
    parameters_model=FormatTextMarkdownArgs,
    permission=list(STANDARD_USER_TOOL_GROUPS),
)
