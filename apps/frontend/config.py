"""
Конфигурация для Frontend Service.

Расширяет BaseSettings добавляя специфичные для Frontend поля.
"""


from pathlib import Path
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from core.ai.router_routes import RouterDeployment
from core.config import BaseSettings
from core.config.service_settings import ServiceSettingsCache


def _default_seo_dist_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "seo-dist"


class DesktopReleaseConfig(BaseModel):
    """Публичная раздача текущих артефактов Linnex Agent из платформенного object storage."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    object_prefix: str = Field(
        default="desktop-releases",
        description=(
            "Корневой префикс ключей платформенного S3-бакета: mirror кладёт "
            "immutable объекты в versions/<version>/ и текущие копии в latest/."
        ),
    )
    asset_cache_max_age_seconds: int = Field(
        default=60,
        ge=0,
        description=(
            "max-age публичного кэша для installer assets из latest/. Имена объектов "
            "стабильны между релизами, поэтому ответ остаётся revalidate-friendly."
        ),
    )
    versioned_asset_cache_max_age_seconds: int = Field(
        default=31536000,
        ge=0,
        description=(
            "max-age публичного кэша для immutable installer assets из versions/<version>/."
        ),
    )

    @field_validator("object_prefix")
    @classmethod
    def _validate_object_prefix(cls, value: str) -> str:
        parts = value.split("/")
        if (
            value == ""
            or value.startswith("/")
            or value.endswith("/")
            or "\\" in value
            or any(part in ("", ".", "..") for part in parts)
        ):
            raise ValueError("desktop_release.object_prefix must be a relative S3 prefix without dot segments")
        return value


class FrontendSettings(BaseSettings):
    """
    Настройки Frontend сервиса.

    Наследуется от BaseSettings, добавляя специфичные для Frontend поля.
    Все базовые поля (database, auth, logging, etc) доступны из родителя.
    """

    router_identity_public_key: str | None = None
    router_publication_key: SecretStr | None = Field(default=None, repr=False)
    router_catalog_revision: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9._-]{1,128}$")
    router_control: RouterDeployment | None = None
    cors_allow_origins: list[str] = Field(default_factory=list)
    cors_allow_origin_regex: str | None = None
    desktop_release: DesktopReleaseConfig = Field(default_factory=DesktopReleaseConfig)
    indexnow_key: str | None = Field(
        default=None,
        description=(
            "IndexNow ключ верификации: frontend отдаёт /<key>.txt, "
            "scripts.seo.index_now шлёт URL в Bing/Yandex после выката."
        ),
    )
    seo_dist_dir: Path = Field(
        default_factory=_default_seo_dist_dir,
        description="Каталог статических SEO-артефактов (блог, страницы zensical).",
    )


_settings_cache = ServiceSettingsCache("frontend", FrontendSettings)
get_frontend_settings = _settings_cache.get
reset_frontend_settings = _settings_cache.reset
