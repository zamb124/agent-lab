/**
 * Реестр маршрутов frontend SPA и производные наборы ключей.
 *
 * Единственный источник правды о структуре навигации: маркетинговые страницы
 * связываются цепочкой `parent` с корнем `landing`, консоль — с корнем
 * `dashboard`, предсессионные страницы авторизации (login/join/select-company/
 * desktop-auth) — корни без parent. Производные наборы не поддерживаются руками:
 * ``LANDING_ROUTE_KEYS`` — поддерево landing, ``PUBLIC_ROUTE_KEYS`` — всё, что не
 * поддерево dashboard (доступно без сессии). Отдельные списки маршрутов в
 * компонентах запрещены — импорт отсюда, иначе дрейф копий.
 */
import type { RouterRoute } from '@platform/lib/events/reducers/router.js';

/** Маршрут frontend: контракт роутера плюс владение document meta самой страницей. */
export interface FrontendRoute extends RouterRoute {
    ownsDocumentMeta?: boolean;
    routerTab?: boolean;
}

export const FRONTEND_ROUTES: FrontendRoute[] = [
    { key: 'landing',                 path: '',                                                titleKey: 'routes.landing' },
    { key: 'search',                  path: 'search',                   parent: 'landing',     titleKey: 'routes.search' },
    { key: 'product-linnex-agent',    path: 'products/linnex-agent',    parent: 'landing',     titleKey: 'routes.product-linnex-agent', ownsDocumentMeta: true },
    { key: 'product-agents',          path: 'products/agents',          parent: 'landing',     titleKey: 'routes.product-agents',    ownsDocumentMeta: true },
    { key: 'product-ai-router',          path: 'products/ai-router',          parent: 'landing',     titleKey: 'routes.product-ai-router',    ownsDocumentMeta: true },
    { key: 'product-memory',          path: 'products/memory',          parent: 'landing',     titleKey: 'routes.product-memory',    ownsDocumentMeta: true },
    { key: 'product-worktracker',     path: 'products/worktracker',     parent: 'landing',     titleKey: 'routes.product-worktracker', ownsDocumentMeta: true },
    { key: 'product-stock',           path: 'products/stock',           parent: 'landing',     titleKey: 'routes.product-stock',     ownsDocumentMeta: true },
    { key: 'product-networkle',             path: 'products/networkle',             parent: 'landing',     titleKey: 'routes.product-networkle',       ownsDocumentMeta: true },
    { key: 'product-sync',            path: 'products/sync',            parent: 'landing',     titleKey: 'routes.product-sync',      ownsDocumentMeta: true },
    { key: 'product-documents',       path: 'products/documents',       parent: 'landing',     titleKey: 'routes.product-documents', ownsDocumentMeta: true },
    { key: 'product-wiki',            path: 'products/wiki',            parent: 'landing',     titleKey: 'routes.product-wiki',      ownsDocumentMeta: true },
    { key: 'product-shop',            path: 'products/shop',            parent: 'landing',     titleKey: 'routes.product-shop',      ownsDocumentMeta: true },
    { key: 'product-geo',             path: 'products/geo',             parent: 'landing',     titleKey: 'routes.product-geo',       ownsDocumentMeta: true },
    { key: 'solution-restaurant', path: 'solutions/restaurant', parent: 'product-shop', titleKey: 'routes.solution-restaurant', ownsDocumentMeta: true },
    { key: 'solution-coffee-shop', path: 'solutions/coffee-shop', parent: 'product-shop', titleKey: 'routes.solution-coffee-shop', ownsDocumentMeta: true },
    { key: 'solution-flowers', path: 'solutions/flowers', parent: 'product-shop', titleKey: 'routes.solution-flowers', ownsDocumentMeta: true },
    { key: 'solution-lawyer', path: 'solutions/lawyer', parent: 'product-agents', titleKey: 'routes.solution-lawyer', ownsDocumentMeta: true },
    { key: 'policy',                  path: 'policy',                   parent: 'landing',     titleKey: 'routes.policy',            ownsDocumentMeta: true },
    { key: 'terms',                   path: 'terms',                    parent: 'landing',     titleKey: 'routes.terms',             ownsDocumentMeta: true },
    { key: 'cookies',                 path: 'cookies',                  parent: 'landing',     titleKey: 'routes.cookies',           ownsDocumentMeta: true },
    { key: 'cookie-consent',          path: 'consent/cookies',          parent: 'landing',     titleKey: 'routes.cookie-consent',    ownsDocumentMeta: true },
    { key: 'support',                 path: 'support',                  parent: 'landing',     titleKey: 'routes.support',           ownsDocumentMeta: true },
    { key: 'digital-workers',         path: 'demo/digital-workers',     parent: 'landing',     titleKey: 'routes.digital-workers' },
    { key: 'blog',                    path: 'blog',                     parent: 'landing',     titleKey: 'routes.blog' },
    { key: 'blog-post',               path: 'blog/:slug',               parent: 'blog',        titleKey: 'routes.blog-post',         ownsDocumentMeta: true },
    { key: 'about',                   path: 'about',                    parent: 'landing',     titleKey: 'routes.about',             ownsDocumentMeta: true },
    { key: 'roadmap',                 path: 'roadmap',                  parent: 'landing',     titleKey: 'routes.roadmap',           ownsDocumentMeta: true },
    { key: 'login',                   path: 'login',                                           titleKey: 'routes.login' },
    { key: 'desktop-auth',            path: 'desktop-auth',                                    titleKey: 'routes.desktop-auth' },
    { key: 'join',                    path: 'join',                                            titleKey: 'routes.join' },
    { key: 'select-company',          path: 'select-company',                                  titleKey: 'routes.select-company' },
    { key: 'dashboard',               path: 'dashboard',                                       titleKey: 'routes.dashboard' },
    { key: 'platform_services',       path: 'services',                 parent: 'dashboard',   titleKey: 'routes.platform_services' },
    { key: 'team',                    path: 'team',                     parent: 'dashboard',   titleKey: 'routes.team' },
    { key: 'access',                  path: 'access',                   parent: 'dashboard',   titleKey: 'routes.access' },
    { key: 'namespaces',              path: 'namespaces',               parent: 'dashboard',   titleKey: 'routes.namespaces' },
    { key: 'ai-router', path: 'ai-router', parent: 'dashboard', titleKey: 'routes.product-ai-router', routerTab: true },
    { key: 'ai-router-catalog', path: 'ai-router/catalog', parent: 'ai-router', titleKey: 'router_console.catalog', routerTab: true },
    { key: 'ai-router-keys', path: 'ai-router/keys', parent: 'ai-router', titleKey: 'router_console.keys', routerTab: true },
    { key: 'ai-router-projects', path: 'ai-router/projects', parent: 'ai-router', titleKey: 'router_console.projects', routerTab: true },
    { key: 'ai-router-models', path: 'ai-router/models', parent: 'ai-router', titleKey: 'console_sidebar.inference_service' },
    { key: 'ai-router-providers',     path: 'ai-router/providers',      parent: 'ai-router',   titleKey: 'settings_page.tab_ai_providers' },
    { key: 'api-keys',                path: 'api-keys',                 parent: 'dashboard',   titleKey: 'routes.api-keys' },
    { key: 'company-variables',       path: 'company-variables',        parent: 'dashboard',   titleKey: 'routes.company-variables' },
    { key: 'company-voice-providers', path: 'company-voice-providers',  parent: 'dashboard',   titleKey: 'routes.company-voice-providers' },
    { key: 'embed-configs',           path: 'embed-configs',            parent: 'dashboard',   titleKey: 'routes.embed-configs' },
    { key: 'billing',                 path: 'billing',                  parent: 'dashboard',   titleKey: 'routes.billing' },
    { key: 'scheduler-tasks',         path: 'scheduler-tasks',          parent: 'dashboard',   titleKey: 'routes.scheduler-tasks' },
    { key: 'settings',                path: 'settings',                 parent: 'dashboard',   titleKey: 'routes.settings' },
    { key: 'lead-requests',           path: 'lead-requests',            parent: 'dashboard',   titleKey: 'routes.lead-requests' },
    { key: 'platform-tracing',        path: 'platform-tracing',         parent: 'dashboard',   titleKey: 'routes.platform-tracing' },
    { key: 'crawl-report',            path: 'crawl-report',             parent: 'dashboard',   titleKey: 'routes.crawl-report' },
    { key: 'platform-billing',        path: 'platform-billing',         parent: 'dashboard',   titleKey: 'routes.platform-billing' },
];

export const ROUTER_WORKSPACE = FRONTEND_ROUTES.filter(
    (route): route is FrontendRoute & { titleKey: string } => route.routerTab === true && !!route.titleKey,
);

/**
 * Корневой предок маршрута по цепочке parent. Неизвестный parent — падение:
 * реестр с битой ссылкой недействителен, молчаливой классификации не бывает.
 *
 * @param {string} key ключ маршрута из FRONTEND_ROUTES
 * @returns {string} ключ корня поддерева ('landing', 'dashboard', ключ auth-страницы)
 */
function rootAncestorOf(key: string): string {
    const parentOf = new Map(FRONTEND_ROUTES.map((route) => [route.key, route.parent]));
    let current = key;
    const seen = new Set<string>([current]);
    for (;;) {
        const parent = parentOf.get(current);
        if (parent === undefined) {
            if (!parentOf.has(current)) {
                throw new Error(`frontend-routes: unknown route key ${current}`);
            }
            return current;
        }
        if (!parentOf.has(parent)) {
            throw new Error(`frontend-routes: route ${current} has unknown parent ${parent}`);
        }
        if (seen.has(parent)) {
            throw new Error(`frontend-routes: parent cycle at ${parent}`);
        }
        seen.add(parent);
        current = parent;
    }
}

function subtreeKeys(rootKey: string): Set<string> {
    return new Set(FRONTEND_ROUTES.map((route) => route.key).filter((key) => rootAncestorOf(key) === rootKey));
}

/** Маркетинговая поверхность лендинга: поддерево корня 'landing'. */
export const LANDING_ROUTE_KEYS: ReadonlySet<string> = subtreeKeys('landing');

const CONSOLE_ROUTE_KEYS: ReadonlySet<string> = subtreeKeys('dashboard');

/**
 * Публичные маршруты — всё, что не консоль: лендинг и предсессионные страницы
 * авторизации доступны без сессии, редиректа на login и console bottom-nav.
 */
export const PUBLIC_ROUTE_KEYS: ReadonlySet<string> = new Set(
    FRONTEND_ROUTES.map((route) => route.key).filter((key) => !CONSOLE_ROUTE_KEYS.has(key)),
);
