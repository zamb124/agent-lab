"""Резолвер речи процесса.

Kit собирает ``VoiceResolver`` из секций ``voice`` и ``database``. Lifespan
ставит его на время процесса; вызов без открытого DI падает.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from core.clients.voice_resolver import (
    VoiceResolver,
    install_voice_resolver,
    reset_voice_resolver,
)
from core.config.models import DatabaseConfig, SpeechProvidersConfig
from core.di.kit import recipe


@recipe
async def bind_voice_resolver(
    voice: SpeechProvidersConfig,
    database: DatabaseConfig,
) -> AsyncIterator[None]:
    install_voice_resolver(VoiceResolver(voice, database))
    try:
        yield
    finally:
        reset_voice_resolver()
