"""Резолвер бренда процесса.

Lifespan собирает ``BrandResolver`` из settings и ставит его на время процесса.
Вызов без открытого DI падает.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Generator
from contextlib import contextmanager

from core.config.base import BaseSettings
from core.di.kit import recipe
from core.platform_brand.resolver import (
    BrandResolver,
    install_brand_resolver,
    require_primary_brand,
    reset_brand_resolver,
)


@contextmanager
def brand_context(settings: BaseSettings) -> Generator[None, None, None]:
    resolver = BrandResolver(
        platform_brands=settings.platform_brands,
        primary_platform_domain=settings.primary_platform_domain,
        auth=settings.auth,
        push=settings.push,
        server=settings.server,
    )
    _ = require_primary_brand(resolver)
    install_brand_resolver(resolver)
    try:
        yield
    finally:
        reset_brand_resolver()


@recipe
async def bind_brand_resolver(settings: BaseSettings) -> AsyncIterator[None]:
    with brand_context(settings):
        yield
