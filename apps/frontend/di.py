"""DI процесса frontend: консоль компании, публичный сайт и биллинг."""

from datetime import timedelta
from typing import Annotated

from apps.frontend.config import DesktopReleaseConfig, FrontendSettings
from apps.frontend.services.authz_explorer_service import AuthzExplorerService
from apps.frontend.services.cookie_consent_service import CookieConsentService
from apps.frontend.services.desktop_auth_service import DesktopAuthService
from apps.frontend.services.desktop_release_service import DesktopReleaseService
from apps.frontend.services.public_search_favicon_service import PublicSearchFaviconService
from apps.frontend.services.seo_snapshot_service import SeoSnapshotService
from core.ai.free_pool import PlatformFreeModelsCache
from core.ai.llm_models_service import LLMModelsService
from core.ai.router_access import RouterApplicationAccess
from core.ai.router_control import RouterControl
from core.ai.router_publication import RoutePublisher
from core.api.router_control import RouterControlHttp
from core.authz.service import AuthzService
from core.billing.service import BillingService
from core.capabilities.catalog import PlatformDomains
from core.capabilities.platform_operations import PlatformOperations
from core.capabilities.reviews import ActionReviews
from core.clients.llm.provider_runtime_status import LLMRuntimeStatusService
from core.clients.service_client import ServiceClient
from core.config.models import (
    BillingConfig,
    DatabaseConfig,
    LLMConfig,
    RAGConfig,
    SpeechProvidersConfig,
)
from core.di import http_di, recipe, task_di
from core.di.platform import PlatformDi
from core.files.company_storage_service import CompanyStorageService
from core.http.egress_route_preference import EgressRoutePreference
from core.http.proxy_pool import proxy_pool
from core.http.router_egress import RouterEgress
from core.payments import PaymentService
from core.provider_balances import ProviderBalanceStore
from core.short_links.service import ShortLinkService
from core.worktracker.di import work_queue_access
from core.worktracker.service import WorkItemService


@recipe
def desktop_release_config(settings: FrontendSettings) -> DesktopReleaseConfig:
    """Секция frontend settings как самостоятельный корень графа для сервиса раздачи."""
    return settings.desktop_release


@recipe
def router_control_http(
    settings: FrontendSettings, authz_service: AuthzService, billing_service: BillingService,
    egress_route_preference: EgressRoutePreference, platform_free_models_cache: PlatformFreeModelsCache,
) -> RouterControlHttp:
    deployment = settings.router_control
    if settings.router_publication_key is not None and not settings.router_catalog_revision:
        raise ValueError("Router publication requires a pinned release")
    if settings.router_catalog_revision and (deployment is None or not settings.router_identity_public_key):
        raise ValueError("Router catalog publication requires deployment and Identity")
    if deployment is None:
        return RouterControlHttp(None, identity_public_key=settings.router_identity_public_key)
    control = RouterControl(
        billing_service, RouterEgress(deployment.network, proxy_pool, egress_route_preference, policy=settings.proxy.router),
        max_rate_age=timedelta(hours=settings.billing.cbr_rate_max_age_hours),
    )
    return RouterControlHttp(RouterApplicationAccess(
        authz_service, control, deployment, settings.llm, settings.proxy, platform_free_models_cache,
        catalog_revision=settings.router_catalog_revision,
        publisher=RoutePublisher(settings.router_publication_key) if settings.router_publication_key is not None else None,
    ), identity_public_key=settings.router_identity_public_key)


class FrontendDi(PlatformDi, recipes=(work_queue_access, desktop_release_config, router_control_http)):
    database: DatabaseConfig
    voice: SpeechProvidersConfig
    rag: RAGConfig
    billing: BillingConfig
    provider_balance_store: ProviderBalanceStore
    router_http: RouterControlHttp
    action_reviews: ActionReviews
    platform_operations: PlatformOperations
    platform_domains: PlatformDomains
    llm: LLMConfig
    llm_models_service: LLMModelsService
    llm_runtime_status_service: LLMRuntimeStatusService
    platform_free_models_cache: PlatformFreeModelsCache
    authz_explorer_service: AuthzExplorerService
    cookie_consent_service: CookieConsentService
    company_storage_service: CompanyStorageService
    desktop_auth_service: DesktopAuthService
    desktop_release_service: DesktopReleaseService
    payment_service: PaymentService
    public_search_favicon_service: PublicSearchFaviconService
    seo_snapshot_service: SeoSnapshotService
    work_items: WorkItemService
    service_client: ServiceClient
    short_link_service: ShortLinkService


Di = Annotated[FrontendDi, http_di(FrontendDi), task_di(FrontendDi)]
