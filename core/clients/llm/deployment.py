"""Секции, по которым runtime собирает LLM-клиент.

Объект с полями ``llm`` и ``server``: settings процесса или фабрика,
которой DI отдал эти секции.
"""

from __future__ import annotations

from typing import Protocol

from core.config.models import LLMConfig, ServerConfig


class LlmDeployment(Protocol):
    llm: LLMConfig
    server: ServerConfig
