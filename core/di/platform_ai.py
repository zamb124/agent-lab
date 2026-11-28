"""Каталог моделей процесса.

Lifespan собирает ``AiPlatformConfig`` из секций ``llm``, ``rag``, ``server`` и ``image_gen``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from core.ai.platform_config import ai_platform_config, install_ai_platform, reset_ai_platform
from core.config.models import ImageGenConfig, LLMConfig, RAGConfig, ServerConfig
from core.di.kit import recipe


@recipe
async def bind_ai_platform(
    llm: LLMConfig,
    rag: RAGConfig,
    server: ServerConfig,
    image_gen: ImageGenConfig,
) -> AsyncIterator[None]:
    install_ai_platform(ai_platform_config(llm, rag, server, image_gen))
    try:
        yield
    finally:
        reset_ai_platform()
