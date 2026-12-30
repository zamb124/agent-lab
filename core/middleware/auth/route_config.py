"""
Декларативная конфигурация маршрутов для AuthMiddleware.
"""

import fnmatch
from dataclasses import dataclass
from typing import Literal

from starlette.requests import Request

from core.api.router_protocol import ROUTER_CONTROL_ACTIONS, ROUTER_CONTROL_PATH
from core.identity.mcp_clients import RESOURCE_PATH, SERVER_CARD_PATH

RouteContextType = Literal["frontend", "api", "webhook", "anonymous", "a2a", "session"]
WebhookPlatform = Literal["telegram"]

# Префиксы, для которых нельзя подменять ответ SPA (API и служебные пути)
SPA_FALLBACK_EXCLUDED_PREFIXES: tuple[str, ...] = (
    "/api/",
    "/l/",
    "/flow-preview",
    "/flow-session-share",
    "/flow-embed-page",
    "/flows/",
    RESOURCE_PATH + "/",
    "/networkle/",
    "/rag/",
    "/sync/",
    "/worktracker/",
    "/secrets/",
    "/documents/",
    "/frontend/",
    "/browser/",
    "/search/api/",
    "/realtime/",
    "/static/",
    "/assets/",
    "/src/",
    "/media/",
    "/debug/",
    "/.well-known/",
)

SPA_FALLBACK_EXCLUDED_EXACT: frozenset[str] = frozenset(
    {
        RESOURCE_PATH,
        "/health",
        "/openapi.json",
        "/redoc",
        "/documentation",
        "/favicon.ico",
    }
)


def path_allows_spa_fallback(path: str) -> bool:
    """Путь без явного правила: можно отдать HTML SPA, если это не API/служебный префикс."""
    if path in SPA_FALLBACK_EXCLUDED_EXACT:
        return False
    for prefix in SPA_FALLBACK_EXCLUDED_PREFIXES:
        if path.startswith(prefix):
            return False
    return True


def browser_request_allows_spa_fallback(request: Request) -> bool:
    """
    Браузерная навигация (document) или явный Accept: text/html.
    Исключает типичные API-клиенты с Accept: application/json.
    """
    if request.method not in ("GET", "HEAD"):
        return False
    if request.headers.get("sec-fetch-dest") == "document":
        return True
    accept = request.headers.get("accept", "")
    if "text/html" in accept.lower():
        return True
    return False


def browser_request_accepts_company_access_error_html(request: Request) -> bool:
    """
    Та же эвристика, что и для SPA-fallback: когда ответ-ошибка лучше отдать
    как HTML, а не JSON.
    """
    return browser_request_allows_spa_fallback(request)


@dataclass
class RouteRule:
    """Правило маршрутизации"""

    pattern: str
    skip: bool = False
    auth_required: bool = True
    context_type: RouteContextType = "frontend"
    channel: WebhookPlatform | None = None


SKIP_PATHS = [
    SERVER_CARD_PATH,
    "/static/*",
    "/.well-known/*",
    "/favicon.ico",
    "/apple-touch-icon.png",
    "/apple-touch-icon-precomposed.png",
    "/health",
    "/*/health*",
    "/debug/*",
    "/api/v1/payments/webhook/*",
    "/frontend/api/v1/payments/webhook/*",
]

ROUTE_RULES: list[RouteRule] = [
    # Debug-интроспекция процесса (smaps/tracemalloc) — internal api auth.
    # Первое правило: service catch-all'ы (`/shop/*` и др.) ниже не должны
    # перехватывать `/{svc}/api/internal/debug/*`.
    RouteRule("/*/api/internal/debug/*", context_type="api", auth_required=True),

    # ============================================================================
    # ПУБЛИЧНЫЕ ENDPOINTS (без авторизации)
    # ============================================================================

    # Главная страница
    RouteRule("/", auth_required=False, context_type="anonymous"),
    RouteRule("/search", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/search", auth_required=False, context_type="anonymous"),
    RouteRule("/policy", auth_required=False, context_type="anonymous"),
    RouteRule("/terms", auth_required=False, context_type="anonymous"),
    RouteRule("/cookies", auth_required=False, context_type="anonymous"),
    RouteRule("/consent/cookies", auth_required=False, context_type="anonymous"),
    RouteRule("/consent/cookies/", auth_required=False, context_type="anonymous"),
    RouteRule("/support", auth_required=False, context_type="anonymous"),
    RouteRule("/support/", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/support", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/support/", auth_required=False, context_type="anonymous"),
    # Страница входа (redirect после истечения сессии: redirectToAuth() на apex-домене)
    RouteRule("/login", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/login", auth_required=False, context_type="anonymous"),
    RouteRule("/l/*", auth_required=False, context_type="anonymous"),
    RouteRule("/flow-preview", auth_required=False, context_type="anonymous"),
    RouteRule("/flow-preview/", auth_required=False, context_type="anonymous"),
    RouteRule("/flow-session-share", auth_required=False, context_type="anonymous"),
    RouteRule("/flow-session-share/", auth_required=False, context_type="anonymous"),
    RouteRule("/flow-embed-page", auth_required=False, context_type="anonymous"),
    RouteRule("/flow-embed-page/", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/flow-preview", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/flow-preview/", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/flow-embed-page", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/flow-embed-page/", auth_required=False, context_type="anonymous"),

    # Страницы продуктов (публичный доступ)
    RouteRule("/products/*", auth_required=False, context_type="anonymous"),
    RouteRule("/solutions/*", auth_required=False, context_type="anonymous"),
    RouteRule("/demo/*", auth_required=False, context_type="anonymous"),
    RouteRule("/blog", auth_required=False, context_type="anonymous"),
    RouteRule("/blog/*", auth_required=False, context_type="anonymous"),
    RouteRule("/about", auth_required=False, context_type="anonymous"),
    RouteRule("/roadmap", auth_required=False, context_type="anonymous"),

    # Статические файлы
    RouteRule("/static/*", auth_required=False, context_type="anonymous"),
    RouteRule("/assets/*", auth_required=False, context_type="anonymous"),
    RouteRule("/src/*", auth_required=False, context_type="anonymous"),
    RouteRule("/media/*", auth_required=False, context_type="anonymous"),
    RouteRule("/favicon.ico", auth_required=False, context_type="anonymous"),

    # PWA файлы (должны быть доступны публично)
    RouteRule("/manifest.json", auth_required=False, context_type="anonymous"),
    RouteRule("/sw.js", auth_required=False, context_type="anonymous"),
    RouteRule("/offline.html", auth_required=False, context_type="anonymous"),

    # Эндпоинты OAuth (с префиксами сервисов и без)
    RouteRule("/api/auth/login/*", auth_required=False, context_type="anonymous"),
    RouteRule("/api/auth/callback", auth_required=False, context_type="anonymous"),
    RouteRule("/api/auth/logout", auth_required=False, context_type="anonymous"),
    RouteRule("/auth/login/*", auth_required=False, context_type="anonymous"),
    RouteRule("/auth/callback/*", auth_required=False, context_type="anonymous"),
    RouteRule("/auth/logout", auth_required=False, context_type="anonymous"),
    RouteRule("/*/api/auth/login/*", auth_required=False, context_type="anonymous"),
    RouteRule("/*/api/auth/callback", auth_required=False, context_type="anonymous"),
    RouteRule("/*/api/auth/logout", auth_required=False, context_type="anonymous"),
    RouteRule("/*/api/v1/integrations/oauth/callback", auth_required=False, context_type="anonymous"),
    RouteRule("/api/auth/probe", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/auth/probe", auth_required=False, context_type="anonymous"),
    RouteRule("/*/api/auth/probe", auth_required=False, context_type="anonymous"),
    RouteRule("/api/auth/demo/status", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/auth/demo/status", auth_required=False, context_type="anonymous"),
    RouteRule("/*/api/auth/demo/status", auth_required=False, context_type="anonymous"),
    # Список OAuth-провайдеров для login-модалки (гость на landing)
    RouteRule("/api/auth/providers", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/auth/providers", auth_required=False, context_type="anonymous"),
    RouteRule("/*/api/auth/providers", auth_required=False, context_type="anonymous"),

    # Публичные API
    RouteRule("/api/leads", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/leads", auth_required=False, context_type="anonymous"),
    RouteRule("/api/i18n/*", auth_required=False, context_type="anonymous"),
    RouteRule("/api/public/legal", auth_required=False, context_type="anonymous"),
    # Публичный UI Kit: каталог компонентов и playground preview (документация дизайн-системы)
    RouteRule("/api/design-system/catalog", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/design-system/catalog", auth_required=False, context_type="anonymous"),
    RouteRule("/design-system/preview", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/design-system/preview", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/public/legal", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/public/docs-assistant/session", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/public/landing-agents", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/public/landing-agents/session", auth_required=False, context_type="anonymous"),
    RouteRule("/api/public/embed-page/session", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/public/embed-page/session", auth_required=False, context_type="anonymous"),
    RouteRule("/api/public/search/session", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/public/search/session", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/public/search/favicon", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/public/search/serp/more", context_type="api", auth_required=True),
    RouteRule("/frontend/api/public/search/serp/click", context_type="api", auth_required=True),
    RouteRule("/api/public/site-bundle", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/public/site-bundle", auth_required=False, context_type="anonymous"),
    RouteRule("/api/public/account-deletion", auth_required=False, context_type="anonymous"),
    RouteRule("/api/public/cookie-consent", auth_required=False, context_type="anonymous"),
    RouteRule("/api/public/cookie-consent/check", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/public/account-deletion", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/public/cookie-consent", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/public/cookie-consent/check", auth_required=False, context_type="anonymous"),
    RouteRule("/api/platform/brand", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/platform/brand", auth_required=False, context_type="anonymous"),
    RouteRule("/api/public/mcp/install", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/public/mcp/install", auth_required=False, context_type="anonymous"),
    RouteRule("/api/public/blog", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/public/blog", auth_required=False, context_type="anonymous"),
    RouteRule("/api/public/blog/post", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/public/blog/post", auth_required=False, context_type="anonymous"),
    RouteRule("/api/public/startup-card", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/public/startup-card", auth_required=False, context_type="anonymous"),
    # Публичное зеркало дистрибутивов Linnex Agent: updater ходит без сессии и
    # без браузерного Accept: text/html.
    RouteRule("/api/public/desktop/releases/latest.json", auth_required=False, context_type="anonymous"),
    RouteRule("/api/public/desktop/releases/assets/*", auth_required=False, context_type="anonymous"),
    RouteRule("/api/public/desktop/releases/versions/*/assets/*", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/public/desktop/releases/latest.json", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/public/desktop/releases/assets/*", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/api/public/desktop/releases/versions/*/assets/*", auth_required=False, context_type="anonymous"),

    RouteRule("/api/health", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/health", auth_required=False, context_type="anonymous"),
    RouteRule("/sitemap.xml", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/sitemap.xml", auth_required=False, context_type="anonymous"),
    RouteRule("/sitemap-marketing.xml", auth_required=False, context_type="anonymous"),
    RouteRule("/sitemap-blog.xml", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/sitemap-marketing.xml", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/sitemap-blog.xml", auth_required=False, context_type="anonymous"),
    RouteRule("/en", auth_required=False, context_type="anonymous"),
    RouteRule("/en/*", auth_required=False, context_type="anonymous"),
    RouteRule("/robots.txt", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/robots.txt", auth_required=False, context_type="anonymous"),
    RouteRule("/llms.txt", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/llms.txt", auth_required=False, context_type="anonymous"),
    # Корневые *.txt — публичные верификационные файлы (IndexNow /<key>.txt и
    # будущие ключи поисковиков). SPA-fallback без правила требует браузерный
    # Accept: text/html, а краулеры ходят с Accept: */* — нужен явный аноним.
    RouteRule("/*.txt", auth_required=False, context_type="anonymous"),
    RouteRule("/api/platform/file-types", auth_required=False, context_type="anonymous"),
    RouteRule(
        "/flows/api/v1/flow-ui/shares/exchange/*",
        auth_required=False,
        context_type="anonymous",
    ),
    RouteRule(
        "/api/v1/flow-ui/shares/exchange/*",
        auth_required=False,
        context_type="anonymous",
    ),
    # Browser accepts service calls without credentials. Signed calls need the
    # caller's company for private artifacts even without a tenant subdomain.
    RouteRule("/browser/api/v1/control/*", auth_required=False, context_type="api"),
    RouteRule("/browser/api/v1/health*", auth_required=False, context_type="anonymous"),
    RouteRule("/browser/api/v1/mcp*", auth_required=False, context_type="api"),
    RouteRule("/search/api/v1/mcp*", auth_required=False, context_type="anonymous"),
    RouteRule("/search/api/v1/*", context_type="api", auth_required=True),

    # Документация
    RouteRule("/docs*", auth_required=False, context_type="anonymous"),
    RouteRule("/documentation*", auth_required=False, context_type="anonymous"),
    RouteRule("/frontend/documentation*", auth_required=False, context_type="anonymous"),
    RouteRule("/redoc", auth_required=False, context_type="anonymous"),
    RouteRule("/openapi.json", auth_required=False, context_type="anonymous"),

    # Вебхуки (без JWT, используют свою аутентификацию)
    # Telegram Bot API: тот же путь, что в generate_webhook_url (setWebhook) — публичный POST без JWT
    RouteRule("/flows/api/v1/triggers/telegram/*", auth_required=False, context_type="anonymous"),
    RouteRule("/api/v1/payments/webhook/*", skip=True),
    RouteRule("/frontend/api/v1/payments/webhook/*", skip=True),

    # ============================================================================
    # АВТОРИЗАЦИЯ ТРЕБУЕТСЯ, НО СУБДОМЕН НЕ ОБЯЗАТЕЛЕН
    # ============================================================================

    # Страница принятия инвайта — публичная (JS сам проверяет авторизацию)
    RouteRule("/join", auth_required=False, context_type="anonymous"),

    # Управление компаниями (пользователь авторизован, но ещё не выбрал компанию)
    RouteRule("/select-company", context_type="frontend", auth_required=True),
    # Страница подтверждения подключения Linnex Desktop — публичная входная
    # точка: JS сам проверяет авторизацию и открывает auth modal с returnPath,
    # approve API остаётся защищённым (паттерн страницы /join)
    RouteRule(RESOURCE_PATH, context_type="api", auth_required=True),
    RouteRule("/frontend/api/mcp-oauth/register", skip=True),
    RouteRule("/frontend/api/mcp-oauth/token", skip=True),
    RouteRule("/frontend/api/mcp-oauth/revoke", skip=True),
    RouteRule("/frontend/api/mcp-oauth/*", context_type="api", auth_required=True),
    RouteRule("/desktop-auth", auth_required=False, context_type="anonymous"),
    RouteRule("/api/companies/check-slug", context_type="api", auth_required=True),
    RouteRule("/api/companies/me", context_type="api", auth_required=True),
    RouteRule("/api/companies", context_type="api", auth_required=True),
    RouteRule("/api/companies/*/system-access", context_type="api", auth_required=True),
    RouteRule("/*/api/companies/me", context_type="api", auth_required=True),
    RouteRule("/*/api/companies", context_type="api", auth_required=True),
    RouteRule("/*/api/companies/*/system-access", context_type="api", auth_required=True),
    RouteRule("/frontend/api/companies/offer", context_type="api", auth_required=True),
    RouteRule("/frontend/api/companies/documents", context_type="api", auth_required=True),
    RouteRule("/frontend/api/companies/documents/pdf", context_type="api", auth_required=True),
    RouteRule("/frontend/api/companies/contracts/*", context_type="api", auth_required=True),
    RouteRule("/frontend/api/companies/check-slug", context_type="api", auth_required=True),
    RouteRule("/frontend/api/companies/me", context_type="api", auth_required=True),
    RouteRule("/frontend/api/companies", context_type="api", auth_required=True),
    RouteRule("/frontend/api/companies/*/system-access", context_type="api", auth_required=True),
    RouteRule("/frontend/api/platform/llm-model-scores", context_type="api", auth_required=True),
    RouteRule("/frontend/api/platform/llm-model-scores/*", context_type="api", auth_required=True),

    # API фронтенда для управления конфигурациями виджетов
    RouteRule("/frontend/api/embed/configs/*", context_type="api", auth_required=True),
    RouteRule("/frontend/api/embed/configs", context_type="api", auth_required=True),

    # Console namespaces (company_workspace + personal; technical скрыты в handler)
    RouteRule("/api/namespaces", context_type="api", auth_required=True),
    RouteRule("/api/namespaces/*", context_type="api", auth_required=True),
    RouteRule("/frontend/api/namespaces", context_type="api", auth_required=True),
    RouteRule("/frontend/api/namespaces/*", context_type="api", auth_required=True),

    # Принятие инвайта (auth, но без субдомена — пользователь ещё может не иметь компании)
    RouteRule("/api/invites/accept", context_type="frontend", auth_required=True),
    RouteRule("/frontend/api/invites/offer", context_type="api", auth_required=True),
    RouteRule("/frontend/api/invites/accept", context_type="frontend", auth_required=True),
    RouteRule("/api/invites/preview", context_type="anonymous", auth_required=False),
    RouteRule("/frontend/api/invites/preview", context_type="anonymous", auth_required=False),
    # Генерация инвайта (auth + субдомен — только owner/admin действующей компании)
    RouteRule("/api/invites/*", context_type="api", auth_required=True),
    RouteRule("/frontend/api/invites/*", context_type="api", auth_required=True),

    # Core team API на всех сервисах
    RouteRule("/api/team/*", context_type="api", auth_required=True),
    RouteRule("/*/api/team/*", context_type="api", auth_required=True),

    # Access Explorer (company admin)
    RouteRule("/api/authz/explorer", context_type="api", auth_required=True),
    RouteRule("/api/authz/explorer/*", context_type="api", auth_required=True),
    RouteRule("/frontend/api/authz/explorer", context_type="api", auth_required=True),
    RouteRule("/frontend/api/authz/explorer/*", context_type="api", auth_required=True),
    RouteRule("/frontend/api/dashboard/*", context_type="api", auth_required=True),

    # API фронтенда для desktop auth: approve требует сессию браузера, exchange — анонимный pre-session PKCE-обмен
    RouteRule("/api/desktop-auth/approve", context_type="api", auth_required=True),
    RouteRule("/frontend/api/desktop-auth/approve", context_type="api", auth_required=True),
    RouteRule("/api/desktop-auth/exchange", context_type="api", auth_required=False),
    RouteRule("/frontend/api/desktop-auth/exchange", context_type="api", auth_required=False),

    # API фронтенда для управления API ключами
    RouteRule("/api/api-keys/*", context_type="api", auth_required=True),
    RouteRule("/api/api-keys", context_type="api", auth_required=True),
    RouteRule("/frontend/api/ai-router/models", context_type="api", auth_required=True),
    RouteRule("/frontend/api/ai-router/models/*", context_type="api", auth_required=True),
    RouteRule("/frontend/api/api-keys/*", context_type="api", auth_required=True),
    RouteRule("/frontend/api/api-keys", context_type="api", auth_required=True),

    # API фронтенда для биллинга
    RouteRule("/api/billing/*", context_type="api", auth_required=True),
    RouteRule("/frontend/api/billing/*", context_type="api", auth_required=True),

    # API фронтенда для настроек
    RouteRule("/api/settings/*", context_type="api", auth_required=True),
    RouteRule("/frontend/api/settings/*", context_type="api", auth_required=True),
    RouteRule("/frontend/api/company-storages", context_type="api", auth_required=True),
    RouteRule("/frontend/api/company-storages/*", context_type="api", auth_required=True),


    # Заявки с лендинга (список; доступ system проверяется в обработчике)
    RouteRule("/api/lead-requests", context_type="api", auth_required=True),
    RouteRule("/frontend/api/lead-requests", context_type="api", auth_required=True),

    # Очередь обращений об удалении аккаунта доступна только администраторам system.
    RouteRule("/api/deletion-requests", context_type="api", auth_required=True),
    RouteRule("/api/deletion-requests/close", context_type="api", auth_required=True),
    RouteRule("/frontend/api/deletion-requests", context_type="api", auth_required=True),
    RouteRule("/frontend/api/deletion-requests/close", context_type="api", auth_required=True),

    # Админ трейсинг (доступ system проверяется в обработчике)
    RouteRule("/api/platform-tracing/*", context_type="api", auth_required=True),
    RouteRule("/frontend/api/platform-tracing/*", context_type="api", auth_required=True),

    # Отчёт по краулерам (доступ system проверяется в обработчике)
    RouteRule("/api/crawl-report/*", context_type="api", auth_required=True),
    RouteRule("/frontend/api/crawl-report/*", context_type="api", auth_required=True),

    # Админ тарифы и usage (доступ system проверяется в обработчике)
    RouteRule("/api/platform-billing/*", context_type="api", auth_required=True),
    RouteRule("/frontend/api/platform-billing/*", context_type="api", auth_required=True),

    # Push Notifications API (публичный ключ без авторизации, подписка с авторизацией)
    RouteRule("/api/push/vapid-public-key", context_type="anonymous", auth_required=False),
    RouteRule("/frontend/api/push/vapid-public-key", context_type="anonymous", auth_required=False),
    RouteRule("/*/api/push/vapid-public-key", context_type="anonymous", auth_required=False),
    RouteRule("/api/push/*", context_type="api", auth_required=True),
    RouteRule("/frontend/api/push/*", context_type="api", auth_required=True),
    RouteRule("/*/api/push/*", context_type="api", auth_required=True),

    # API фронтенда для статуса сервисов (публичный доступ для мониторинга)
    RouteRule("/api/services/status", context_type="anonymous", auth_required=False),
    RouteRule("/frontend/api/services/status", context_type="anonymous", auth_required=False),

    # Core calendar API на всех сервисах
    RouteRule("/api/calendar/*", context_type="api", auth_required=True),
    RouteRule("/*/api/calendar/*", context_type="api", auth_required=True),

    # Core mail API на всех сервисах
    RouteRule("/api/mail/*", context_type="api", auth_required=True),
    RouteRule("/*/api/mail/*", context_type="api", auth_required=True),

    # Универсальный эндпоинт информации о пользователе (доступен на всех сервисах)
    RouteRule("/api/auth/me", context_type="api", auth_required=True),
    RouteRule("/api/auth/me/*", context_type="api", auth_required=True),
    # Остальные core auth без префикса сервиса (после /api/auth/me — см. /login выше)
    RouteRule("/api/auth/*", context_type="api", auth_required=True),
    RouteRule("/auth/me", context_type="api", auth_required=True),
    RouteRule("/auth/me/*", context_type="api", auth_required=True),
    RouteRule("/*/api/auth/me", context_type="api", auth_required=True),
    RouteRule("/*/api/auth/me/*", context_type="api", auth_required=True),
    # Остальные core auth endpoints (/providers, /attrs/..., switch-company) на всех сервисах
    RouteRule("/*/api/auth/*", context_type="api", auth_required=True),

    # ============================================================================
    # ТРЕБУЕТСЯ АВТОРИЗАЦИЯ И СУБДОМЕН (компания)
    # ============================================================================

    # Панель управления - главная страница после авторизации
    RouteRule("/dashboard", context_type="frontend", auth_required=True),

    # Страницы консоли фронтенда
    RouteRule("/team", context_type="frontend", auth_required=True),
    RouteRule("/access", context_type="frontend", auth_required=True),
    RouteRule("/ai-router", context_type="frontend", auth_required=True),
    RouteRule("/ai-router/catalog", context_type="frontend", auth_required=True),
    RouteRule("/ai-router/keys", context_type="frontend", auth_required=True),
    RouteRule("/ai-router/projects", context_type="frontend", auth_required=True),
    RouteRule("/ai-router/providers", context_type="frontend", auth_required=True),
    RouteRule("/ai-router/models", context_type="frontend", auth_required=True),
    RouteRule("/api-keys", context_type="frontend", auth_required=True),
    RouteRule("/billing", context_type="frontend", auth_required=True),
    RouteRule("/embed-configs", context_type="frontend", auth_required=True),
    RouteRule("/settings/*", context_type="frontend", auth_required=True),
    RouteRule("/settings", context_type="frontend", auth_required=True),
    RouteRule("/scheduler-tasks", context_type="frontend", auth_required=True),
    RouteRule("/lead-requests", context_type="frontend", auth_required=True),
    RouteRule("/platform-tracing", context_type="frontend", auth_required=True),
    RouteRule("/crawl-report", context_type="frontend", auth_required=True),
    RouteRule("/platform-billing", context_type="frontend", auth_required=True),
    RouteRule("/namespaces", context_type="frontend", auth_required=True),

    # Те же страницы консоли, если путь приходит с префиксом сервиса (/frontend/...).
    # Иначе refresh даёт 404: префикс /frontend/ исключён из анонимного SPA-fallback.
    RouteRule("/frontend/dashboard", context_type="frontend", auth_required=True),
    RouteRule("/frontend/team", context_type="frontend", auth_required=True),
    RouteRule("/frontend/access", context_type="frontend", auth_required=True),
    RouteRule("/frontend/ai-router", context_type="frontend", auth_required=True),
    RouteRule("/frontend/ai-router/catalog", context_type="frontend", auth_required=True),
    RouteRule("/frontend/ai-router/keys", context_type="frontend", auth_required=True),
    RouteRule("/frontend/ai-router/projects", context_type="frontend", auth_required=True),
    RouteRule("/frontend/ai-router/providers", context_type="frontend", auth_required=True),
    RouteRule("/frontend/ai-router/models", context_type="frontend", auth_required=True),
    RouteRule("/frontend/api-keys", context_type="frontend", auth_required=True),
    RouteRule("/frontend/billing", context_type="frontend", auth_required=True),
    RouteRule("/frontend/embed-configs", context_type="frontend", auth_required=True),
    RouteRule("/frontend/settings/*", context_type="frontend", auth_required=True),
    RouteRule("/frontend/settings", context_type="frontend", auth_required=True),
    RouteRule("/frontend/scheduler-tasks", context_type="frontend", auth_required=True),
    RouteRule("/frontend/lead-requests", context_type="frontend", auth_required=True),
    RouteRule("/frontend/platform-tracing", context_type="frontend", auth_required=True),
    RouteRule("/frontend/crawl-report", context_type="frontend", auth_required=True),
    RouteRule("/frontend/platform-billing", context_type="frontend", auth_required=True),
    RouteRule("/frontend/namespaces", context_type="frontend", auth_required=True),

    # API сервиса Scheduler
    RouteRule("/scheduler/api/v1/*", context_type="api", auth_required=True),

    # UI агентов — публичные превью лендинга (статика под /flows/demo_cards на сервисе flows)
    RouteRule("/flows/demo_cards/*", auth_required=False, context_type="anonymous"),

    # UI агентов - страницы (требуют авторизацию)
    RouteRule("/flows", context_type="frontend", auth_required=True),

    # Скачивание файлов — публичный доступ для всех сервисов;
    # приватные файлы проверяются самим хендлером по company_id
    RouteRule("*/api/v1/files/download/*", context_type="api", auth_required=False),
    RouteRule("*/v1/files/download/*", context_type="api", auth_required=False),
    # Остальные файловые эндпоинты требуют авторизацию.
    RouteRule("*/api/v1/files/*", context_type="api", auth_required=True),
    RouteRule("*/api/v1/files", context_type="api", auth_required=True),
    RouteRule("*/v1/files/*", context_type="api", auth_required=True),
    RouteRule("*/v1/files", context_type="api", auth_required=True),

    # Тот же префикс ``/<svc>/api``, что и у internal command bus
    RouteRule("*/api/ws/*", context_type="api", auth_required=True),

    # Service authentication and the distinct application bearer are verified by RouterControlHttp.
    *(
        RouteRule(ROUTER_CONTROL_PATH.format(action=action), skip=True)
        for action in ROUTER_CONTROL_ACTIONS
    ),

    # A2A push webhook: bearer-токен проверяет сам endpoint
    # (core/api/a2a_push.py против хеша в a2a_pending_calls) — без JWT/сессии.
    RouteRule(
        "/*/api/v1/internal/a2a/push",
        context_type="anonymous",
        auth_required=False,
    ),

    # API агентов (новый путь)
    RouteRule("/flows/v1/auth/me", context_type="api", auth_required=True),
    RouteRule("/flows/v1/*", context_type="api", auth_required=True),

    # API агентов (устаревший путь /api/v1)
    RouteRule("/flows/api/v1/tool-runtime/manifest", context_type="anonymous", auth_required=False),
    *(
        RouteRule(f"/{owner}/api/internal/capabilities", context_type="anonymous", auth_required=False)
        for owner in ("flows", "frontend", "office", "search", "wiki", "worktracker")
    ),
    RouteRule("/flows/api/v1/internal/*", context_type="anonymous", auth_required=False),
    RouteRule("/flows/api/v1/browser-preview/*", context_type="anonymous", auth_required=False),
    # OpenAI LLM proxy: execution token | OnlyOffice editor JWT (apps/flows/src/llm_proxy/auth.py)
    RouteRule("/flows/api/v1/llm/*", auth_required=False, context_type="anonymous"),
    RouteRule("/flows/api/v1/auth/me", context_type="api", auth_required=True),
    # code_node LSP JSON-RPC — auth внутри хендлера через get_user_from_websocket()
    RouteRule("/flows/api/v1/code/lsp/ws/*", auth_required=False, context_type="anonymous"),
    RouteRule("/flows/api/v1/*", context_type="api", auth_required=True),

    # Эндпоинты протокола A2A (выполнение агента без префикса /api/)
    RouteRule("/flows/*", context_type="a2a", auth_required=True),

    # NETWORKLE (если используется)
    RouteRule("/networkle/api/v1/*", context_type="api", auth_required=True),
    RouteRule("/networkle/*", context_type="frontend", auth_required=True),
    RouteRule("/networkle", context_type="frontend", auth_required=True),

    # RAG Service - требует авторизацию для company isolation
    RouteRule("/rag/ui/static/*", auth_required=False, context_type="anonymous"),
    RouteRule("/rag/api/v1/*", context_type="session", auth_required=True),
    RouteRule("/rag/ui/*", context_type="anonymous", auth_required=False),
    RouteRule("/rag/ui", context_type="anonymous", auth_required=False),
    RouteRule("/rag", context_type="frontend", auth_required=True),
    RouteRule("/rag/", context_type="frontend", auth_required=True),
    RouteRule("/rag/*", context_type="frontend", auth_required=True),

    # Sync Service
    # Статика и SPA-оболочка — public; checkAuth() на стороне JS → redirectToAuth()
    RouteRule("/sync/ui/static/*", auth_required=False, context_type="anonymous"),
    # Публичные эндпоинты звонков (join по ссылке — работает и для гостей без auth)
    RouteRule("/sync/api/v1/calls/join/*", auth_required=False, context_type="anonymous"),
    # API и WS — защищены на сервере
    RouteRule("/sync/api/v1/*", context_type="api", auth_required=True),
    RouteRule("/sync/api/auth/*", context_type="api", auth_required=True),
    RouteRule("/sync/api/push/vapid-public-key", context_type="anonymous", auth_required=False),
    RouteRule("/sync/api/push/*", context_type="api", auth_required=True),
    # SPA catch-all — public, чтобы JS мог загрузиться и сделать redirect сам
    RouteRule("/sync", auth_required=False, context_type="anonymous"),
    RouteRule("/sync/", auth_required=False, context_type="anonymous"),
    RouteRule("/sync/*", auth_required=False, context_type="anonymous"),

    # Worktracker Service
    RouteRule("/worktracker/ui/static/*", auth_required=False, context_type="anonymous"),
    RouteRule("/worktracker/api/v1/*", context_type="api", auth_required=True),
    RouteRule("/worktracker/api/auth/*", context_type="api", auth_required=True),
    RouteRule("/worktracker/api/push/vapid-public-key", context_type="anonymous", auth_required=False),
    RouteRule("/worktracker/api/push/*", context_type="api", auth_required=True),
    RouteRule("/worktracker", auth_required=False, context_type="anonymous"),
    RouteRule("/worktracker/", auth_required=False, context_type="anonymous"),
    RouteRule("/worktracker/*", auth_required=False, context_type="anonymous"),

    # Stock (WMS) Service
    RouteRule("/stock/api/v1/*", context_type="api", auth_required=True),
    RouteRule("/stock", auth_required=False, context_type="anonymous"),
    RouteRule("/stock/", auth_required=False, context_type="anonymous"),
    RouteRule("/stock/*", auth_required=False, context_type="anonymous"),

    # Shop Service: публичная витрина и агрегатор анонимны; админ-API — сессия
    RouteRule("/shop/ui/static/*", auth_required=False, context_type="anonymous"),
    RouteRule("/shop/api/v1/public/*", auth_required=False, context_type="anonymous"),
    RouteRule("/shop/api/v1/*", context_type="api", auth_required=True),
    RouteRule("/shop/s/*", auth_required=False, context_type="anonymous"),
    RouteRule("/shop", auth_required=False, context_type="anonymous"),
    RouteRule("/shop/", auth_required=False, context_type="anonymous"),
    RouteRule("/shop/*", auth_required=False, context_type="anonymous"),

    # Geo Service: справочник и роутинг — SPA-оболочка анонимна (как у shop/stock),
    # данные идут только через /geo/api/v1/* под сессией;
    # tiles — статические ассеты векторной карты (pmtiles/fonts/sprites/style),
    # браузер тянет их без сессии как /static.
    RouteRule("/geo/ui/static/*", auth_required=False, context_type="anonymous"),
    RouteRule("/geo/api/v1/tiles/*", auth_required=False, context_type="anonymous"),
    RouteRule("/geo/api/v1/*", context_type="api", auth_required=True),
    RouteRule("/geo", auth_required=False, context_type="anonymous"),
    RouteRule("/geo/", auth_required=False, context_type="anonymous"),
    RouteRule("/geo/*", auth_required=False, context_type="anonymous"),

    # Secrets Service
    RouteRule("/secrets/api/v1/*", context_type="api", auth_required=True),
    RouteRule("/secrets/api/auth/*", context_type="api", auth_required=True),
    RouteRule("/secrets/api/push/vapid-public-key", context_type="anonymous", auth_required=False),
    RouteRule("/secrets/api/push/*", context_type="api", auth_required=True),
    RouteRule("/secrets/health", auth_required=False, context_type="anonymous"),

    # Documents (apps/office): BFF + Lit shell; OnlyOffice дергает download/callback по JWT в query / Bearer
    RouteRule("/documents/ui/static/*", auth_required=False, context_type="anonymous"),
    RouteRule("/documents/api/v1/office-download", auth_required=False, context_type="anonymous"),
    RouteRule("/documents/api/v1/onlyoffice/callback", auth_required=False, context_type="anonymous"),
    RouteRule("/documents/api/v1/public/*", auth_required=False, context_type="anonymous"),
    RouteRule("/documents/api/v1/viewer-stream", auth_required=False, context_type="anonymous"),
    RouteRule("/documents/api/v1/viewer-frame", auth_required=False, context_type="anonymous"),
    RouteRule("/documents/api/v1/viewer-save", auth_required=False, context_type="anonymous"),
    RouteRule("/documents/api/v1/*", context_type="session", auth_required=True),
    RouteRule("/documents", auth_required=False, context_type="anonymous"),
    RouteRule("/documents/", auth_required=False, context_type="anonymous"),
    RouteRule("/documents/*", auth_required=False, context_type="anonymous"),

    # Voice service — акустический шлюз (STT/TTS/VAD)
    RouteRule("/voice/api/v1/*", context_type="api", auth_required=True),
    RouteRule("/voice/api/*", context_type="api", auth_required=True),
    RouteRule("/voice/*", context_type="api", auth_required=True),

    # Wiki (apps/wiki): BFF + Lit shell; публичные страницы открываются по токену ссылки
    RouteRule("/wiki/ui/static/*", auth_required=False, context_type="anonymous"),
    RouteRule("/wiki/api/v1/public/*", auth_required=False, context_type="anonymous"),
    RouteRule("/wiki/api/v1/*", context_type="session", auth_required=True),
    RouteRule("/wiki/api/auth/*", context_type="api", auth_required=True),
    RouteRule("/wiki/api/push/vapid-public-key", context_type="anonymous", auth_required=False),
    RouteRule("/wiki/api/push/*", context_type="api", auth_required=True),
    RouteRule("/wiki", auth_required=False, context_type="anonymous"),
    RouteRule("/wiki/", auth_required=False, context_type="anonymous"),
    RouteRule("/wiki/*", auth_required=False, context_type="anonymous"),

    # Realtime bus: inbound от Centrifugo — anonymous; persist/presence — internal headers; GET events — session
    RouteRule("/*/api/internal/realtime/command", context_type="api", auth_required=True),

    # Realtime bus: inbound от Centrifugo — anonymous; persist/presence — internal headers; GET events — session
    RouteRule("/realtime/api/v1/internal/centrifugo/*", auth_required=False, context_type="anonymous"),
    RouteRule("/realtime/api/v1/internal/*", context_type="api", auth_required=True),
    RouteRule("/realtime/api/v1/*", context_type="session", auth_required=True),
    RouteRule("/realtime/api/auth/*", context_type="api", auth_required=True),
    RouteRule("/realtime/api/push/vapid-public-key", context_type="anonymous", auth_required=False),
    RouteRule("/realtime/api/push/*", context_type="api", auth_required=True),
]

# Страницы где разрешен доступ без субдомена
NO_SUBDOMAIN_ALLOWED_PATHS = [
    "/select-company",
    "/join",
    "/l/*",
    "/api/companies/check-slug",
    "/api/companies/me",
    "/api/companies",
    "/api/companies/*/system-access",
    "/api/auth/me",
    "/api/auth/me/*",
    "/auth/me",
    "/auth/me/*",
    "/*/api/auth/me",
    "/*/api/auth/me/*",
    "/frontend/api/companies/offer",
    "/frontend/api/companies/documents",
    "/frontend/api/companies/documents/pdf",
    "/frontend/api/companies/check-slug",
    "/frontend/api/companies/me",
    "/frontend/api/companies",
    "/frontend/api/companies/*/system-access",
    "/voice/api/v1/companies/*/voice-providers",
    "/voice/api/v1/companies/*/voice-providers/*",
    "/voice/api/v1/voice-providers/catalog",
    "/voice/api/v1/companies/*/pronunciation-rules",
    "/voice/api/v1/companies/*/pronunciation-rules/*",
    "/voice/api/v1/platform/pronunciation-rules",
    "/voice/api/v1/platform/pronunciation-rules/*",
    "/api/invites/accept",
    "/frontend/api/invites/offer",
    "/frontend/api/invites/accept",
    "/api/invites/preview",
    "/frontend/api/invites/preview",
    "/*/test",  # E2E тестовые страницы (только TESTING mode)
]

# Страницы доступные для удаляемой компании
DELETING_COMPANY_ALLOWED_PATHS = [
    "/select-company",
    "/auth/logout",
]


class RouteMatcher:
    """Матчер маршрутов"""

    def __init__(
        self,
        rules: list[RouteRule] | None = None,
        skip_paths: list[str] | None = None,
    ) -> None:
        self.rules: list[RouteRule] = rules or ROUTE_RULES
        self.skip_paths: list[str] = skip_paths or SKIP_PATHS

    def should_skip(self, path: str) -> bool:
        """Проверяет, нужно ли пропустить middleware для пути"""
        return any(fnmatch.fnmatch(path, pattern) for pattern in self.skip_paths)

    def match(self, path: str) -> RouteRule | None:
        """Находит подходящее правило для пути"""
        for rule in self.rules:
            if fnmatch.fnmatch(path, rule.pattern):
                return rule
        return None

    def allows_no_subdomain(self, path: str) -> bool:
        """Проверяет, разрешен ли доступ без субдомена"""
        return any(fnmatch.fnmatch(path, pattern) for pattern in NO_SUBDOMAIN_ALLOWED_PATHS)

    def allows_deleting_company(self, path: str) -> bool:
        """Проверяет, разрешен ли доступ для удаляемой компании"""
        return any(fnmatch.fnmatch(path, pattern) for pattern in DELETING_COMPANY_ALLOWED_PATHS)
