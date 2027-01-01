"""Bootstrap фиксированных public search embed в company system."""

from __future__ import annotations

from dataclasses import dataclass

from core.config import get_settings
from core.identity.system_bootstrap import ensure_system_company_exists
from core.models.embed_models import EmbedConfig
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.search import (
    PUBLIC_SEARCH_FLOW_ID,
    PublicSearchMode,
    public_search_branch_id,
    public_search_embed_id,
)


@dataclass(frozen=True)
class PublicSearchEmbedSpec:
    mode: PublicSearchMode
    name: str
    placeholder: str
    guest_max_user_messages: int

    @property
    def embed_id(self) -> str:
        return public_search_embed_id(self.mode)

    @property
    def branch_id(self) -> str:
        return public_search_branch_id(self.mode)


def _public_search_embed_specs() -> tuple[PublicSearchEmbedSpec, ...]:
    settings = get_settings()
    brand = settings.platform_brands[settings.primary_platform_domain]
    platform_name = brand.platform_name
    return (
        PublicSearchEmbedSpec(
            mode="quick",
            name=f"{platform_name} Search",
            placeholder=f"Спросите {platform_name} Search...",
            guest_max_user_messages=1,
        ),
        PublicSearchEmbedSpec(
            mode="deep",
            name=f"{platform_name} Deep Search",
            placeholder="Запустить глубокий поиск...",
            guest_max_user_messages=1,
        ),
        PublicSearchEmbedSpec(
            mode="research",
            name=f"{platform_name} Research",
            placeholder="Сформулируйте исследовательский запрос...",
            guest_max_user_messages=1,
        ),
        PublicSearchEmbedSpec(
            mode="source",
            name=f"{platform_name} Source AI",
            placeholder="Заглянуть внутрь источника...",
            guest_max_user_messages=20,
        ),
    )


PUBLIC_SEARCH_EMBED_SPECS: tuple[PublicSearchEmbedSpec, ...] = _public_search_embed_specs()

PUBLIC_SEARCH_SPEC_BY_MODE: dict[PublicSearchMode, PublicSearchEmbedSpec] = {
    spec.mode: spec for spec in PUBLIC_SEARCH_EMBED_SPECS
}


async def public_search_publication(mode: PublicSearchMode) -> EmbedConfig:
    """Bootstrap only the requested publication. Never overwrite an administrator's edits."""
    spec = PUBLIC_SEARCH_SPEC_BY_MODE[mode]
    existing = await EmbedConfig.get(spec.embed_id)
    if existing is not None:
        return existing
    _ = await ensure_system_company_exists()
    return await EmbedConfig.create_if_missing(EmbedConfig(
        embed_id=spec.embed_id,
        company_id=SYSTEM_COMPANY_ID,
        name=spec.name,
        flow_id=PUBLIC_SEARCH_FLOW_ID,
        branch_id=spec.branch_id,
        theme="dark",
        show_launcher=False,
        primary_color="#8BA3FF",
        assistant_title=spec.name,
        placeholder=spec.placeholder,
        guest_max_user_messages=spec.guest_max_user_messages,
        created_by="apps.frontend.services.public_search_bootstrap",
    ))
