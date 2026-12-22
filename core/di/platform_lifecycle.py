"""Shared ordered bindings for HTTP, TaskIQ and test stack preparation."""

from core.di.kit import Recipe
from core.di.platform_ai import bind_ai_platform
from core.di.platform_brand import bind_brand_resolver
from core.di.platform_push import bind_push_channels
from core.di.platform_redis import bind_platform_redis_stores
from core.di.platform_tokens import bind_membership_revocation_registry, bind_token_services
from core.di.platform_voice import bind_voice_resolver

PLATFORM_LIFECYCLE: tuple[Recipe, ...] = (
    bind_platform_redis_stores,
    bind_voice_resolver,
    bind_brand_resolver,
    bind_ai_platform,
    bind_token_services,
    bind_membership_revocation_registry,
    bind_push_channels,
)
