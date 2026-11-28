"""Секции llm, rag, server и image_gen, по которым собирается каталог и default-route.

DI процесса ставит один экземпляр. Вызов без установки падает.
"""

from __future__ import annotations

from typing import Protocol

from core.clients.process_store import ProcessStore
from core.config.models import ImageGenConfig, LLMConfig, RAGConfig, ServerConfig


class AiPlatformConfig(Protocol):
    llm: LLMConfig
    rag: RAGConfig
    server: ServerConfig
    image_gen: ImageGenConfig


class _AiPlatform:
    def __init__(
        self,
        llm: LLMConfig,
        rag: RAGConfig,
        server: ServerConfig,
        image_gen: ImageGenConfig,
    ) -> None:
        self.llm: LLMConfig = llm
        self.rag: RAGConfig = rag
        self.server: ServerConfig = server
        self.image_gen: ImageGenConfig = image_gen


_ai_platform_store: ProcessStore[AiPlatformConfig] = ProcessStore("ai platform")


def install_ai_platform(platform: AiPlatformConfig) -> None:
    _ai_platform_store.install(platform)


def reset_ai_platform() -> None:
    _ai_platform_store.reset()


def require_ai_platform() -> AiPlatformConfig:
    return _ai_platform_store.require()


def ai_platform_config(
    llm: LLMConfig,
    rag: RAGConfig,
    server: ServerConfig,
    image_gen: ImageGenConfig,
) -> AiPlatformConfig:
    return _AiPlatform(llm, rag, server, image_gen)
