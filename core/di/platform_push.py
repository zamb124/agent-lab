"""Каналы push процесса.

Lifespan собирает Web Push, APNs и FCM из настроек и снимает их на выходе.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from core.config import BaseSettings
from core.di.kit import recipe
from core.push.channels import build_push_channels, install_push_channels, reset_push_channels


@recipe
async def bind_push_channels(settings: BaseSettings) -> AsyncIterator[None]:
    channels = build_push_channels(settings)
    install_push_channels(channels)
    try:
        yield
    finally:
        reset_push_channels()
        await channels.aclose()
