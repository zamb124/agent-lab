"""DI процесса frontend: консоль компании, публичный сайт и биллинг."""

from typing import Annotated

from apps.frontend.services.authz_explorer_service import AuthzExplorerService
from apps.frontend.services.cookie_consent_service import CookieConsentService
from apps.frontend.services.desktop_auth_service import DesktopAuthService
from apps.frontend.services.public_search_favicon_service import PublicSearchFaviconService
from apps.frontend.services.seo_snapshot_service import SeoSnapshotService
from core.ai.free_pool import PlatformFreeModelsCache
from core.clients.llm.provider_runtime_status import LLMRuntimeStatusService
from core.clients.service_client import ServiceClient
from core.di import http_di, task_di
from core.di.platform import PlatformDi
from core.files.company_storage_service import CompanyStorageService
from core.payments import PaymentService
from core.short_links.service import ShortLinkService


class FrontendDi(PlatformDi):
    llm_runtime_status_service: LLMRuntimeStatusService
    platform_free_models_cache: PlatformFreeModelsCache
    authz_explorer_service: AuthzExplorerService
    cookie_consent_service: CookieConsentService
    company_storage_service: CompanyStorageService
    desktop_auth_service: DesktopAuthService
    payment_service: PaymentService
    public_search_favicon_service: PublicSearchFaviconService
    seo_snapshot_service: SeoSnapshotService
    service_client: ServiceClient
    short_link_service: ShortLinkService


Di = Annotated[FrontendDi, http_di(FrontendDi), task_di(FrontendDi)]
