/**
 * FrontendApp — корневой компонент сервиса frontend (landing + console + admin).
 *
 * Полностью event-driven. Маршрутизация — через core router.effect:
 * dispatch ROUTER_NAVIGATE_REQUESTED → state.router.routeKey → renderRoute().
 *
 * baseUrl сервиса (`/frontend`) используется только для HTTP-эндпоинтов; UI
 * сервис серверится с корня домена, поэтому router-effect регистрируется здесь
 * вручную с пустым baseUrl.
 */

import { ledgerSearchOp, ledgerReconcileOp } from '../events/resources/payment-ledger.resource.js';
import { mobileResumeHash } from '@platform/lib/utils/mobile-chat.js';
import { billingReadOnly } from './billing-access.js';
import { mobileShell } from '@platform/lib/utils/mobile-shell.js';
import { html, css } from 'lit';
import { isPlainRecord } from '@platform/lib/events/payload.js';
interface FrontendCookieConsentState {
    hydrated: boolean;
    analyticsAllowed: boolean;
    consentTextVersion: string;
}

function requireCookieConsent(value: unknown): FrontendCookieConsentState {
    if (!isPlainRecord(value)
        || typeof value.hydrated !== 'boolean'
        || typeof value.analyticsAllowed !== 'boolean'
        || typeof value.consentTextVersion !== 'string') {
        throw new Error('FrontendApp: cookie consent state required');
    }
    return {
        hydrated: value.hydrated,
        analyticsAllowed: value.analyticsAllowed,
        consentTextVersion: value.consentTextVersion,
    };
}

import { PlatformApp } from '@platform/lib/base/PlatformApp.js';
import { mobileBrowser, mobilePage } from '@platform/lib/utils/mobile-product.js';
import { isStandaloneOrNativeAppShell } from '@platform/lib/utils/native-app-shell.js';
import { createRouterEffect } from '@platform/lib/events/effects/router.effect.js';
import { CoreEvents } from '@platform/lib/events/contract.js';
import { CoreAuthEvents } from '@platform/lib/events/effects/auth.effect.js';
import type { CompanyRecord } from '@platform/lib/events/reducers/companies.js';
import { FRONTEND_ROUTES, LANDING_ROUTE_KEYS, PUBLIC_ROUTE_KEYS } from './frontend-routes.js';
import { applyCompanyHostRedirectIfNeeded, companyListEntries } from '@platform/lib/utils/company-host-guard.js';
import { COMPANIES_EVENTS } from '@platform/lib/events/reducers/companies.js';
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';

import { linnexLocalModelsResource, linnexLocalModelRetryOp, linnexLocalModelCancelOp } from '../events/resources/inference.resource.js';
import { apiKeysResource, routerActivityOp, routerKeyPauseOp, routerKeyRotationOp, routerKeyHistoryOp, routerKeyArchiveOp, routerCatalogResource, routerProjectsResource, updateRouterLimitsOp } from '../events/resources/api-keys.resource.js';
import { secretsVariablesResource } from '@platform/lib/events/resources/secrets-variables.resource.js';
import { secretsVariablesResolveOp } from '@platform/lib/events/resources/secrets-variables-resolve.resource.js';
import { secretsVariableVersionsLoadOp } from '@platform/lib/events/resources/secrets-variable-versions.resource.js';
import {
    companyVoiceProvidersCatalogLoadOp,
    companyVoiceProvidersLoadOp,
    companyVoiceProvidersUpsertOp,
    companyVoiceProvidersRemoveOp,
} from '@platform/lib/events/resources/voice-company-providers.resource.js';
import {
    companyPronunciationRulesLoadOp,
    companyPronunciationRuleCreateOp,
    companyPronunciationRuleUpdateOp,
    companyPronunciationRuleDeleteOp,
    companyPronunciationRuleTestOp,
} from '@platform/lib/events/resources/voice-company-pronunciation-rules.resource.js';
import { teamMembersResource, inviteGenerateOp } from '../events/resources/team.resource.js';
import {
    authzExplorerByUserOp,
    authzExplorerByObjectOp,
    authzExplorerWhyOp,
    authzExplorerObjectsOp,
    authzExplorerRevokeOp,
    authzExplorerUiSlice,
} from '../events/resources/authz-explorer.resource.js';
import {
    consoleNamespacesResource,
    consoleNamespaceCreateForm,
} from '../events/resources/namespaces.resource.js';
import { embedConfigsResource, embedCodeLoadOp } from '../events/resources/embed.resource.js';
import { landingAgentsLoadOp, landingDemoSessionOp } from '../events/resources/landing-demo.resource.js';
import {
    publicSearchRunOp,
    publicSearchSerpClickOp,
    publicSearchSerpMoreOp,
    publicSearchSourceDescribeOp,
} from '../events/resources/public-search.resource.js';
import { contextEstimateOp } from '@platform/lib/events/resources/flows-context-estimate.resource.js';
import { llmContextResolveParentOp } from '@platform/lib/events/resources/flows-llm-context.resource.js';
import { flowsListOp } from '@platform/lib/events/resources/flows-flows-list.resource.js';
import {
    schedulerTasksResource,
    schedulerPauseOp,
    schedulerResumeOp,
    schedulerCancelOp,
    schedulerRunNowOp,
    schedulerRedisOp,
} from '@platform/lib/events/resources/scheduler-schedules.resource.js';
import {
    billingSubscriptionLoadOp,
    billingUsageLoadOp,
    billingHistoryLoadOp,
    billingPlanChangeOp,
    billingTopupOp,
    billingTopupQuoteOp,
} from '../events/resources/billing.resource.js';
import {
    providerBalancesLoadOp,
    settingsLoadOp,
    settingsUpdateOp,
    aiProvidersLoadOp,
    aiConnectionChangeOp, aiProviderNetworkPutOp, aiProviderCapabilityPutOp,
    aiProviderCapabilityDeleteOp,
    aiProviderLlmContextPutOp,
    aiProviderLlmContextDeleteOp,
    aiCustomProviderCreateOp,
    aiCustomProviderUpdateOp,
    aiCustomProviderDeleteOp,
} from '../events/resources/settings.resource.js';
import {
    companyStoragesLoadOp,
    companyStoragesProbeOp,
    companyStoragesCreateOp,
    companyStoragesRotateOp,
    companyStoragesDeleteOp,
    companyStorageCreateForm,
    companyStorageRoutesSetOp,
    companyStorageMigrationsStartOp,
    companyStorageMigrationSlice,
} from '../events/resources/company-storages.resource.js';
import {
    searchProvidersLoadOp,
    searchProviderPutOp,
    searchProviderOrderPutOp,
    searchProviderDeleteOp,
} from '@platform/lib/events/resources/search-providers.resource.js';
import { leadSubmitOp, leadRequestsList } from '../events/resources/leads.resource.js';
import { tracingSpansList, tracingFacets, tracingTraceLoadOp } from '../events/resources/tracing.resource.js';
import {
    crawlProfilesLoadOp,
    crawlSummaryLoadOp,
    crawlDomainsResource,
    crawlUrlsResource,
    crawlJobsResource,
    crawlQueueTickOp,
    crawlDomainRunOp,
    crawlUrlDetailOp,
    crawlProfilePatchOp,
    crawlDomainCreateOp,
    crawlDomainPatchOp,
    crawlDomainDeleteOp,
    crawlUrlAddOp,
    crawlUrlRecrawlOp,
} from '@platform/lib/events/resources/search-crawl-report.resource.js';
import {
    companiesOverviewLoadOp,
    pricesGlobalLoadOp,
    pricesGlobalUpdateOp,
    companyPricesLoadOp,
    companyPricesUpdateOp,
    settlementRulesLoadOp,
    settlementRulesUpdateOp,
    defaultSettlementRulesLoadOp,
    usageReportLoadOp,
    billingAdminFacets,
    balanceGrantOp,
    systemAccessEnterOp,
    systemAccessLeaveOp,
} from '../events/resources/billing-admin.resource.js';
import {
    llmModelScoresLoadOp,
    llmModelScoreUpsertOp,
    llmModelScoreDeleteOp,
    llmModelScoresRefreshCacheOp,
    llmModelScoresProbeProvidersOp, llmModelSpendOp,
} from '../events/resources/llm-model-scores.resource.js';
import { acceptInviteOp, offerInviteOp, previewInviteOp } from '../events/resources/invites.resource.js';
import { desktopAuthApproveOp } from '../events/resources/desktop-auth.resource.js';
import { servicesStatusLoadOp } from '../events/resources/services-status.resource.js';
import {
    publicSiteBundleOp,
    publicBlogListOp,
    publicBlogPostOp,
} from '../events/resources/public-site.resource.js';
import {
    cookieConsentRecordOp,
    cookieConsentSlice,
} from '../events/resources/cookie-consent.resource.js';
import { applyPublicDocumentMeta } from '../_helpers/public-document-meta.js';
import { buildFrontendAssistantContext } from '../_helpers/platform-assistant-context.js';
import { canInjectPublicAnalytics, shouldFetchPublicSiteBundle } from '../_helpers/cookie-consent-analytics.js';
import { startPublicAnalytics } from '../events/resources/public-site-bundle.js';
import {
    publicAnalyticsInjected,
    trackPublicHit,
} from '../_helpers/public-analytics.js';
import { captureLeadAttribution } from '../_helpers/lead-attribution.js';

import '../components/frontend-sidebar.js';
import '../components/landing/cookie-consent-banner.js';
import { routeModule } from '@platform/lib/utils/route-module.js';
const marketingPage = routeModule(() => import('./marketing-pages.js'));
import '../pages/login-page.js';
import '../pages/desktop-auth-page.js';
import '../pages/join-page.js';
import '../pages/select-company-page.js';
import '../pages/dashboard-page.js';
import '../pages/team/team-page.js';
import '../pages/access/access-page.js';
import '../components/sheets/access-why-sheet.js';
import '../pages/namespaces/namespaces-page.js';
const inferencePage = routeModule(() => import('../pages/api-keys/inference-models-page.js'));
const apiKeysPage = routeModule(() => import('../pages/api-keys/api-keys-page.js'));
import '../pages/company-variables/company-variables-page.js';
import '../pages/company-voice-providers/company-voice-providers-page.js';
import '../pages/embed-configs-page.js';
const billingPage = routeModule(() => import('../pages/billing/billing-page.js'));
const schedulerPage = routeModule(() => import('../pages/scheduler-tasks-page.js'));
const providersPage = routeModule(() => import('../components/company-ai-providers.js'));
const settingsPage = routeModule(() => import('../pages/settings/settings-page.js'));
import '../pages/leads-requests-page.js';
const tracingPage = routeModule(() => import('../pages/admin/tracing-page.js'));
const crawlPage = routeModule(() => import('../pages/admin/crawl-report-page.js'));
const billingAdminPage = routeModule(() => import('../pages/admin/billing-admin-page.js'));
import type {CSSResultGroup, PropertyValues} from 'lit';
import type { OpController } from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import '@platform/lib/components/platform-empty-state.js';


/** Префикс локали для router baseUrl: '/en' под /en/* URL, иначе ''. */
function _seoBaseUrlPrefix(): string {
    const pathname = window.location.pathname.replace(/\/+$/, '') || '/';
    return pathname === '/en' || pathname.startsWith('/en/') ? '/en' : '';
}


/** Роуты, где document meta синкает сама страница — app-level sync их пропускает. */
const DOCUMENT_META_SKIP = new Set(
    FRONTEND_ROUTES.filter((route) => 'ownsDocumentMeta' in route && route.ownsDocumentMeta).map(
        (route) => route.key,
    ),
);

/**
 * Нижняя навигация (mobile shell 2026): консоль панели управления.
 * Скрыта на всех public-маршрутах (landing, login, blog и т.п.) — туда mobile shell
 * платформы не подключается, лендинг рендерит свой собственный layout.
 */
const FRONTEND_BOTTOM_NAV_ITEMS = [
    { key: 'dashboard',  routeKey: 'dashboard',  icon: 'apps',     labelKey: 'bottom_nav.dashboard' },
    { key: 'team',       routeKey: 'team',       icon: 'users',    labelKey: 'bottom_nav.team' },
    { key: 'access',     routeKey: 'access',     icon: 'shield',   labelKey: 'bottom_nav.access' },
    { key: 'billing',    routeKey: 'billing',    icon: 'chart',    labelKey: 'bottom_nav.billing' },
    { key: 'profile',    sheet: 'platform.service_switcher', icon: 'user', labelKey: 'bottom_nav.profile' },
];


export class FrontendApp extends PlatformApp {
    private readonly documentProduct = mobilePage(new URL(location.href));
    static defaultI18nNamespace = 'frontend';
    static bottomNavItems = FRONTEND_BOTTOM_NAV_ITEMS;
    static bottomNavHideOnRoutes = [...PUBLIC_ROUTE_KEYS];
    static platformAssistant = {
        branchId: 'console',
        serviceId: 'frontend',
        showLauncher: true,
    };

    static factories = [
        linnexLocalModelsResource,
        linnexLocalModelRetryOp,
        linnexLocalModelCancelOp,
        apiKeysResource,
        routerActivityOp,
        routerKeyPauseOp, routerKeyRotationOp, routerKeyHistoryOp, routerKeyArchiveOp,
        routerCatalogResource,
        routerProjectsResource,
        updateRouterLimitsOp,
        secretsVariablesResource,
        secretsVariablesResolveOp,
        secretsVariableVersionsLoadOp,
        companyVoiceProvidersCatalogLoadOp,
        companyVoiceProvidersLoadOp,
        companyVoiceProvidersUpsertOp,
        companyVoiceProvidersRemoveOp,
        companyPronunciationRulesLoadOp,
        companyPronunciationRuleCreateOp,
        companyPronunciationRuleUpdateOp,
        companyPronunciationRuleDeleteOp,
        companyPronunciationRuleTestOp,
        teamMembersResource,
        inviteGenerateOp,
        authzExplorerByUserOp,
        authzExplorerByObjectOp,
        authzExplorerWhyOp,
        authzExplorerObjectsOp,
        authzExplorerRevokeOp,
        authzExplorerUiSlice,
        consoleNamespacesResource,
        consoleNamespaceCreateForm,
        embedConfigsResource,
        embedCodeLoadOp,
        landingAgentsLoadOp,
        landingDemoSessionOp,
        publicSearchRunOp,
        publicSearchSerpClickOp,
        publicSearchSerpMoreOp,
        publicSearchSourceDescribeOp,
        contextEstimateOp,
        llmContextResolveParentOp,
        flowsListOp,
        schedulerTasksResource,
        schedulerPauseOp,
        schedulerResumeOp,
        schedulerCancelOp,
        schedulerRunNowOp,
        schedulerRedisOp,
        billingSubscriptionLoadOp,
        billingUsageLoadOp,
        billingHistoryLoadOp,
        ...(billingReadOnly ? [] : [billingPlanChangeOp, billingTopupQuoteOp, billingTopupOp]),
        providerBalancesLoadOp,
        settingsLoadOp,
        companyStoragesLoadOp,
        companyStoragesProbeOp,
        companyStoragesCreateOp,
        companyStoragesRotateOp,
        companyStoragesDeleteOp,
        companyStorageCreateForm,
        companyStorageRoutesSetOp,
        companyStorageMigrationsStartOp,
        companyStorageMigrationSlice,
        settingsUpdateOp,
        aiProvidersLoadOp,
        aiConnectionChangeOp, aiProviderNetworkPutOp, aiProviderCapabilityPutOp,
        aiProviderCapabilityDeleteOp,
        aiProviderLlmContextPutOp,
        aiProviderLlmContextDeleteOp,
        aiCustomProviderCreateOp,
        aiCustomProviderUpdateOp,
        aiCustomProviderDeleteOp,
        searchProvidersLoadOp,
        searchProviderPutOp,
        searchProviderOrderPutOp,
        searchProviderDeleteOp,
        leadSubmitOp,
        leadRequestsList,
        tracingSpansList,
        tracingFacets,
        tracingTraceLoadOp,
        crawlProfilesLoadOp,
        crawlSummaryLoadOp,
        crawlDomainsResource,
        crawlUrlsResource,
        crawlJobsResource,
        crawlQueueTickOp,
        crawlDomainRunOp,
        crawlUrlDetailOp,
        crawlProfilePatchOp,
        crawlDomainCreateOp,
        crawlDomainPatchOp,
        crawlDomainDeleteOp,
        crawlUrlAddOp,
        crawlUrlRecrawlOp,
        companiesOverviewLoadOp,
        pricesGlobalLoadOp,
        pricesGlobalUpdateOp,
        companyPricesLoadOp,
        companyPricesUpdateOp,
        settlementRulesLoadOp,
        settlementRulesUpdateOp,
        defaultSettlementRulesLoadOp,
        usageReportLoadOp,
        billingAdminFacets,
        balanceGrantOp,
        ledgerSearchOp,
        ledgerReconcileOp,
        systemAccessEnterOp,
        systemAccessLeaveOp,
        llmModelScoresLoadOp,
        llmModelScoreUpsertOp,
        llmModelScoreDeleteOp,
        llmModelScoresRefreshCacheOp,
        llmModelScoresProbeProvidersOp, llmModelSpendOp,
        acceptInviteOp,
        previewInviteOp,
        offerInviteOp,
        desktopAuthApproveOp,
        servicesStatusLoadOp,
        publicSiteBundleOp,
        publicBlogListOp,
        publicBlogPostOp,
        cookieConsentRecordOp,
        cookieConsentSlice,
        platformFileCreateOp,
    ];

    constructor() {
        super();
        // Только новый переход. При возврате по истории позицию восстанавливает браузер.
        this.useEvent(CoreEvents.ROUTER_ROUTE_CHANGED, ({ payload }) => {
            if (isPlainRecord(payload) && payload.replace === false
                && typeof payload.routeKey === 'string' && LANDING_ROUTE_KEYS.has(payload.routeKey)) {
                window.scrollTo({ top: 0, behavior: 'instant' });
            }
        });
        this._deferredAuthMeRequested = false;
        this._lastPublicMetaSig = '';
        this._publicSiteBundle = this.useOp('frontend/public_site_bundle');
        this._cookieConsentSel = this.select((state) => requireCookieConsent(state.frontendCookieConsent));
        this._companiesSel = this.select((state) => state.companies.list);
        this._companiesLoadingSel = this.select((state) => state.companies.loading);
        this._i18nPublicMetaSel = this.select((state) => {
            const bundle = state.i18n.translations[state.i18n.locale];
            const landing = bundle === undefined ? undefined : bundle.landing;
            return {
                locale: state.i18n.locale,
                hasBundle: !state.i18n.loading && isPlainRecord(landing),
            };
        });
    }
    private _deferredAuthMeRequested: boolean;
    private _lastPublicMetaSig: string;
    private _publicSiteBundle: OpController;
    private _cookieConsentSel: SelectController<FrontendCookieConsentState>;
    private _companiesSel: SelectController<CompanyRecord[]>;
    private _companiesLoadingSel: SelectController<boolean>;
    private _i18nPublicMetaSel: SelectController<{ locale: string; hasBundle: boolean }>;

    static override styles: CSSResultGroup = [
        PlatformApp.styles,
        css`
            :host(:not([workspace])) {
                display: block;
                height: auto;
                overflow: visible;
                width: 100%;
                min-height: 100vh;
                background: var(--bg-gradient);
                --marketing-header-layer: 100;
            }
            :host([landing]) { background: var(--marketing-page-bg); }
            landing-page:has(~ cookie-consent-banner[visible]) {
                --landing-consent-space: min(15rem, 46dvh);
            }
            /* Публичные страницы и баннер согласия остаются в потоке документа и после входа. */
            :host(:not([workspace])) .route-frame,
            :host(:not([workspace])) .route-frame > .route-body {
                display: contents;
            }
            .route-frame:has(cookie-consent-banner[visible]) > pwa-install-banner {
                display: none;
            }
        `,
    ];

    override getBaseUrl() { return '/frontend'; }

    override getRoutes() { return []; }

    override getServiceEffects() {
        return [
            // baseUrl '/en' — английское зеркало публичных страниц: роутер
            // снимает префикс и матчит те же FRONTEND_ROUTES, а navigate()
            // сохраняет /en/ в pushState.
            createRouterEffect({ baseUrl: _seoBaseUrlPrefix(), routes: FRONTEND_ROUTES }),
        ];
    }

    override rendersUnauthenticated() { return true; }

    override shouldRenderPlatformAssistant(routeKey: string) {
        return !PUBLIC_ROUTE_KEYS.has(routeKey);
    }

    override async getPlatformAssistantContextVariables(routeKey: string, _params: Record<string, string>): Promise<Record<string, unknown>> {
        return buildFrontendAssistantContext(routeKey);
    }

    override shouldRequestUserLoadOnConnect() {
        if (typeof window === 'undefined') return true;
        const path = window.location.pathname.replace(/\/+$/, '') || '/';
        if (path === '/') return false;
        if (path === '/search') return false;
        if (/^\/demo\/digital-workers(\/|$)/.test(path)) return false;
        if (/^\/(?:en\/)?(?:products|solutions)\//.test(path)) return false;
        if (path === '/policy' || path === '/terms' || path === '/support') return false;
        if (path === '/cookies' || path === '/consent/cookies') return false;
        if (path === '/blog' || path.startsWith('/blog/')) return false;
        if (path === '/about' || path === '/roadmap') return false;
        return true;
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated && super.updated(changed);

        const route = this._routerSelect ? this._routerSelect.value : null;
        const routeKey = route ? route.routeKey : null;
        const auth = this._authSelect ? this._authSelect.value : null;

        if (
            auth &&
            auth.status === 'unauthenticated' &&
            auth.sessionEndCause === null &&
            routeKey &&
            !PUBLIC_ROUTE_KEYS.has(routeKey) &&
            !this._deferredAuthMeRequested
        ) {
            this._deferredAuthMeRequested = true;
            this.dispatch(CoreAuthEvents.USER_LOAD_REQUESTED, null);
        }

        const landingPublic = !!routeKey && LANDING_ROUTE_KEYS.has(routeKey);
        const workspace = !!routeKey && !PUBLIC_ROUTE_KEYS.has(routeKey);
        this.toggleAttribute('workspace', workspace);
        this.toggleAttribute('landing', landingPublic);
        if (typeof document !== 'undefined' && document.documentElement) {
            document.body.classList.toggle('platform-shell', workspace);
        }

        if (
            auth && auth.status === 'unauthenticated'
            && auth.sessionEndCause !== 'logout'
            && routeKey && !PUBLIC_ROUTE_KEYS.has(routeKey)
        ) {
            if (typeof window !== 'undefined') {
                const href = window.location.origin + window.location.pathname + window.location.search;
                this.navigate('login', {}, { search: `?redirect_uri=${encodeURIComponent(href)}` });
            } else {
                this.navigate('login');
            }
        }

        if (
            auth && auth.status === 'authenticated'
            && routeKey && !PUBLIC_ROUTE_KEYS.has(routeKey)
        ) {
            const companies = this._companiesSel ? this._companiesSel.value : [];
            const loading = this._companiesLoadingSel ? this._companiesLoadingSel.value : false;
            const host = applyCompanyHostRedirectIfNeeded(auth, companyListEntries(companies), loading, {
                loadCompanies: () => this.dispatch(COMPANIES_EVENTS.LOAD_REQUESTED, null),
            });
            if (mobileShell && host === 'ok' && routeKey === 'dashboard' && location.hash === mobileResumeHash) {
                history.replaceState(history.state, '', location.pathname + location.search);
            }
        }

        if (typeof window !== 'undefined' && routeKey && PUBLIC_ROUTE_KEYS.has(routeKey)) {
            // Safari читает apple-itunes-app только при загрузке документа.
            const browser = mobileBrowser(navigator.userAgent, navigator.maxTouchPoints);
            if (browser !== 'desktop' && browser !== 'shell' && !isStandaloneOrNativeAppShell()
                && window.top === window.self && mobilePage(new URL(location.href)) !== this.documentProduct) {
                location.reload();
                return;
            }
            this._syncPublicHtmlMeta(routeKey);
            this._maybeBootstrapPublicAnalytics();
            if (!LANDING_ROUTE_KEYS.has(routeKey) || !publicAnalyticsInjected()) return;
            trackPublicHit(window.location.href);
            captureLeadAttribution({
                search: window.location.search,
                referer: typeof document !== 'undefined' ? document.referrer : '',
                pathname: window.location.pathname,
            });
        }
    }

    override disconnectedCallback(): void {
        super.disconnectedCallback();
        if (typeof document !== 'undefined' && document.documentElement) {
            document.body?.classList.remove('platform-shell');
        }
    }

    override renderRoute(routeKey: string, params: Record<string, string>) {
        if (!routeKey) {
            return html`<platform-empty-state class="loading-container" loading></platform-empty-state>`;
        }
        if (PUBLIC_ROUTE_KEYS.has(routeKey)) {
            return this._renderPublic(routeKey, params);
        }
        return this._renderConsole(routeKey);
    }

    _syncPublicHtmlMeta(routeKey: string) {
        if (typeof window === 'undefined') return;
        if (!routeKey) return;
        if (DOCUMENT_META_SKIP.has(routeKey)) return;

        const i18nMeta = this._i18nPublicMetaSel.value;
        if (!i18nMeta || !i18nMeta.hasBundle) {
            // Бандл ещё не в state — не трогаем title и не lock'аем sig.
            // После I18N_LOCALE_LOADED select триггерит override updated() → повторный sync.
            return;
        }

        const rawPath = window.location.pathname.replace(/\/+$/, '') || '/';
        const sig = `${routeKey}|${rawPath}|${i18nMeta.locale}`;
        if (this._lastPublicMetaSig === sig) return;

        const origin = window.location.origin;
        const canonicalUrl = `${origin}${rawPath.startsWith('/') ? rawPath : `/${rawPath}`}`;
        const ogImageUrl = `${origin}/static/frontend/assets/images/main_img.png`;

        let titleKey;
        let descriptionKey;
        let titleNs;
        let descriptionNs;
        switch (routeKey) {
            case 'landing':
                titleKey = 'meta.home_title';
                descriptionKey = 'meta.home_description';
                titleNs = 'landing';
                descriptionNs = 'landing';
                break;
            case 'search':
                titleKey = 'meta.search_title';
                descriptionKey = 'meta.search_description';
                titleNs = 'landing';
                descriptionNs = 'landing';
                break;
            case 'blog':
                titleKey = 'meta.blog_title';
                descriptionKey = 'meta.blog_description';
                titleNs = 'landing';
                descriptionNs = 'landing';
                break;
            case 'digital-workers':
                titleKey = 'meta.digital_workers_title';
                descriptionKey = 'meta.digital_workers_description';
                titleNs = 'landing';
                descriptionNs = 'landing';
                break;
            default:
                return;
        }

        const title = this.t(titleKey, {}, titleNs);
        const description = this.t(descriptionKey, {}, descriptionNs);
        if (title === titleKey) {
            throw new Error(
                `FrontendApp._syncPublicHtmlMeta: missing i18n key ${titleNs}:${titleKey} for route "${routeKey}"`,
            );
        }
        if (description === descriptionKey) {
            throw new Error(
                `FrontendApp._syncPublicHtmlMeta: missing i18n key ${descriptionNs}:${descriptionKey} for route "${routeKey}"`,
            );
        }

        this._lastPublicMetaSig = sig;
        applyPublicDocumentMeta({ title, description, canonicalUrl, ogImageUrl });
    }

    _maybeBootstrapPublicAnalytics() {
        if (typeof window === 'undefined') return;
        if (publicAnalyticsInjected()) return;
        const route = this._routerSelect ? this._routerSelect.value : null;
        const routeKey = route ? route.routeKey : null;
        if (!routeKey || !LANDING_ROUTE_KEYS.has(routeKey)) return;

        const consent = this._cookieConsentSel.value;
        if (shouldFetchPublicSiteBundle({
            busy: this._publicSiteBundle.busy,
            error: this._publicSiteBundle.error,
            lastResult: this._publicSiteBundle.lastResult,
        })) {
            void this._publicSiteBundle.run();
            return;
        }
        const bundleRes = this._publicSiteBundle.lastResult;
        if (!isPlainRecord(bundleRes)) {
            return;
        }
        const version = bundleRes.cookie_consent_text_version;
        if (typeof version !== 'string' || version === '') {
            throw new Error('FrontendApp: cookie_consent_text_version required');
        }
        const analyticsConfigured = bundleRes.analytics_configured;
        if (typeof analyticsConfigured !== 'boolean') {
            throw new Error('FrontendApp: analytics_configured boolean required');
        }
        if (!canInjectPublicAnalytics({
            hydrated: consent.hydrated,
            analyticsAllowed: consent.analyticsAllowed,
            consentTextVersion: consent.consentTextVersion,
            bundleVersion: version,
            analyticsConfigured,
        })) {
            return;
        }

        const marketing = bundleRes.marketing;
        if (!isPlainRecord(marketing)) {
            throw new Error('FrontendApp: marketing required');
        }

        void startPublicAnalytics(version, marketing.yandex_metrika_id).then(started => {
            if (started && this.isConnected) this.requestUpdate();
        });
    }

    _renderPublic(routeKey: string, params: Record<string, string>) {
        const slug = typeof params.slug === 'string' ? params.slug : '';
        let page;
        switch (routeKey) {
            case 'landing':            page = html`<landing-page></landing-page>`; break;
            case 'search':             page = html`<public-search-page></public-search-page>`; break;
            case 'product-worktracker': page = html`<product-worktracker-page></product-worktracker-page>`; break;
            case 'product-stock':      page = html`<product-stock-page></product-stock-page>`; break;
            case 'product-agents':     page = html`<product-agents-page></product-agents-page>`; break;
            case 'product-ai-router':     page = html`<product-ai-router-page></product-ai-router-page>`; break;
            case 'product-memory':     page = html`<product-memory-page></product-memory-page>`; break;
            case 'product-linnex-agent': page = html`<product-linnex-agent-page></product-linnex-agent-page>`; break;
            case 'product-networkle':        page = html`<product-networkle-page></product-networkle-page>`; break;
            case 'product-sync':       page = html`<product-sync-page></product-sync-page>`; break;
            case 'product-documents':  page = html`<product-documents-page></product-documents-page>`; break;
            case 'product-geo':        page = html`<product-geo-page></product-geo-page>`; break;
            case 'product-wiki':       page = html`<product-wiki-page></product-wiki-page>`; break;
            case 'product-shop':       page = html`<product-shop-page></product-shop-page>`; break;
            case 'solution-restaurant': page = html`<solution-restaurant-page></solution-restaurant-page>`; break;
            case 'solution-coffee-shop': page = html`<solution-coffee-shop-page></solution-coffee-shop-page>`; break;
            case 'solution-flowers': page = html`<solution-flowers-page></solution-flowers-page>`; break;
            case 'solution-lawyer': page = html`<solution-lawyer-page></solution-lawyer-page>`; break;
            case 'policy':             page = html`<legal-page kind="policy"></legal-page>`; break;
            case 'terms':              page = html`<legal-page kind="terms"></legal-page>`; break;
            case 'cookies':            page = html`<legal-page kind="cookies"></legal-page>`; break;
            case 'cookie-consent':     page = html`<legal-page kind="cookie_consent"></legal-page>`; break;
            case 'support':            page = html`<support-page></support-page>`; break;
            case 'digital-workers':    page = html`<landing-digital-workers-page></landing-digital-workers-page>`; break;
            case 'blog':               page = html`<blog-list-page></blog-list-page>`; break;
            case 'blog-post':          page = html`<blog-post-page .slug=${slug}></blog-post-page>`; break;
            case 'about':              page = html`<about-page></about-page>`; break;
            case 'roadmap':            page = html`<roadmap-page></roadmap-page>`; break;
            case 'login':              page = html`<login-page></login-page>`; break;
            case 'join':               page = html`<join-page></join-page>`; break;
            case 'select-company':     page = html`<select-company-page></select-company-page>`; break;
            case 'desktop-auth':       page = html`<desktop-auth-page></desktop-auth-page>`; break;
            default:                   page = html`<landing-page></landing-page>`; break;
        }
        if (LANDING_ROUTE_KEYS.has(routeKey)) page = marketingPage(page);
        return html`${page}<cookie-consent-banner></cookie-consent-banner>`;
    }

    _renderConsole(routeKey: string) {
        let content;
        switch (routeKey) {
            case 'dashboard':         content = html`<dashboard-page></dashboard-page>`; break;
            case 'platform_services': content = html`<platform-services-page></platform-services-page>`; break;
            case 'team':              content = html`<frontend-team-page></frontend-team-page>`; break;
            case 'access':            content = html`<frontend-access-page></frontend-access-page>`; break;
            case 'namespaces':        content = html`<frontend-namespaces-page></frontend-namespaces-page>`; break;
            case 'ai-router-models': content = inferencePage(html`<linnex-local-models-page></linnex-local-models-page>`); break;
            case 'ai-router-providers': content = providersPage(html`<company-ai-providers router-page></company-ai-providers>`); break;
            case 'ai-router':
            case 'ai-router-catalog':
            case 'ai-router-projects':
            case 'ai-router-keys':
            case 'api-keys':
                content = apiKeysPage(html`<frontend-api-keys-page section=${routeKey}></frontend-api-keys-page>`);
                break;
            case 'company-variables': content = html`<frontend-company-variables-page></frontend-company-variables-page>`; break;
            case 'company-voice-providers': content = html`<frontend-company-voice-providers-page></frontend-company-voice-providers-page>`; break;
            case 'embed-configs':     content = html`<frontend-embed-configs-page></frontend-embed-configs-page>`; break;
            case 'billing':           content = billingPage(html`<frontend-billing-page></frontend-billing-page>`); break;
            case 'scheduler-tasks':   content = schedulerPage(html`<frontend-scheduler-tasks-page></frontend-scheduler-tasks-page>`); break;
            case 'settings':          content = settingsPage(html`<frontend-settings-page></frontend-settings-page>`); break;
            case 'lead-requests':     content = html`<frontend-leads-requests-page></frontend-leads-requests-page>`; break;
            case 'platform-tracing':  content = tracingPage(html`<frontend-tracing-page></frontend-tracing-page>`); break;
            case 'crawl-report':      content = crawlPage(html`<frontend-crawl-report-page></frontend-crawl-report-page>`); break;
            case 'platform-billing':  content = billingAdminPage(html`<frontend-billing-admin-page></frontend-billing-admin-page>`); break;
            default:                  content = html`<dashboard-page></dashboard-page>`; break;
        }
        return this.renderIsland(content, { sidebar: html`<frontend-sidebar></frontend-sidebar>` });
    }
}

customElements.define('frontend-app', FrontendApp);
