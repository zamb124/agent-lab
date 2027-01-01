import { MOBILE_MAX_WIDTH_PX } from '../utils/viewport-breakpoints.js';
import type { ClientToolsHandler } from '../flow-ui/runtime/flow-ui-client.js';
import { companyNamespaceHeader } from '../utils/platform-namespace-header.js';
import { prepareChatStorage } from '../utils/platform-storage.js';
import { mobileShell, reportRenderedRoute } from '../utils/mobile-shell.js';
/**
 * PlatformApp — канонический Event Sourcing корень приложения.
 *
 * Подклассы переопределяют:
 *   - getBaseUrl()        — префикс сервиса для URL
 *   - getRoutes()         — массив { key, path, parent?, title? }
 *   - getServiceSlices()  — { [name]: { reducer, initial } } (для не-фабричных slices)
 *   - getServiceEffects() — массив effect-функций (для не-фабричных effects)
 *   - renderRoute(routeKey, params) — что рисуем для каждого маршрута
 *   - rendersUnauthenticated() — true для landing/login (по умолчанию false)
 *
 * Декларативные статики:
 *   - static factories = []           — список фабрик ресурсов/операций сервиса.
 *     При boot'е PlatformApp вызывает registerFactory(f) и через collectFactories
 *     собирает их slices/effects, мерджа с тем, что вернули getServiceSlices()
 *     и getServiceEffects().
 *   - static defaultI18nNamespace     — namespace по умолчанию для this.t(...)
 *     во всех компонентах сервиса. Приземляется через setDefaultI18nNamespace.
 *   - static bottomNavItems = []      — конфигурация мобильной первичной навигации
 *     (mobile shell 2026). Видна только на <= 767px. Каждый элемент:
 *       { key, routeKey, params?, sheet?, sheetProps?, icon, labelKey, badge? }
 *     Пустой массив = bottom-nav скрыт (публичные/landing страницы).
 *   - static bottomNavHideOnRoutes = []  — список routeKeys, на которых bottom-nav
 *     дополнительно скрывается (полноэкранные редакторы: flow_editor, document_editor).
 *   - static topBarEnabled = false    — рендерит <platform-top-bar> сверху на мобиле.
 *     По умолчанию false — сервисы, у которых страницы уже рендерят `<page-header>` со sticky-mobile,
 *     могут адаптировать постепенно. Включи `true` при отказе от sticky-header на каждой странице.
 *   - static topBarHideOnRoutes = []  — список routeKeys, на которых top-bar скрыт.
 *   - static routeMotionEnabled = true — route changes используют View Transition API,
 *     если браузер поддерживает document.startViewTransition и не включён reduced motion.
 *   - static platformAssistant = { serviceId, branchId, showLauncher, launcherPosition? }
 *     — глобальный authenticated drawer Lara. `launcherPosition`: `'bottom-right'`
 *     (дефолт) | `'bottom-left'` — только стартовый угол, пока пользователь не
 *     двигал кластер. Drag/resize живут в `<flow-ui-drawer>`, не в сервисе.
 *     Контекст точки входа — getPlatformAssistantContextVariables(routeKey, params).
 */

import { html, css, nothing } from 'lit';
import '../components/layout/platform-island.js';
import type { PlatformIsland } from '../components/layout/platform-island.js';
import type { CSSResultGroup, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import { bootstrapPlatformBus, completeBootstrap, getPlatformBus, hasPlatformBus } from '../events/index.js';
import { CoreEvents } from '../events/contract.js';
import type { PlatformEvent } from '../events/contract.js';
import { isI18nBundleReady, translate } from '../events/effects/i18n.effect.js';
import { mergePlatformI18nVars } from '../utils/platform-i18n-vars.js';
import { CoreAuthEvents } from '../events/effects/auth.effect.js';
import { mobileLauncherTarget } from '../utils/auth-redirect.js';
import { redirectToLogin } from '../utils/build-service-entry-url.js';
import { repeat } from 'lit/directives/repeat.js';
import type { PlatformFactory } from '../events/factory-registry.js';
import { collectFactories } from '../events/factories/register.js';
import type { CollectableFactory } from '../events/factories/register.js';
import { isPlainRecord } from '../events/payload.js';
import {
    worktrackerWorkItemFactories,
    createWorktrackerWorkItemCountsAuthEffect,
} from '../events/resources/work-items.resource.js';
import { accountDeletionOp } from '../events/resources/account-deletion.resource.js';
import { billingQuotesOp } from '../events/resources/billing-quotes.resource.js';
import { syncDirectOp } from '../events/resources/sync-direct.resource.js';
import { setDefaultI18nNamespace } from '../utils/i18n-namespace.js';
import { prefersReducedMotion } from '../utils/motion.js';
import { resolveVoiceHttpOrigin } from '../voice/voice-http-origin.js';
import { PLATFORM_LARA_TOGGLE_EVENT } from '../flow-ui/shell/preferences.js';
import { setPlatformFilesRouteSegment } from '../utils/platform-files-url.js';
import type { SelectController } from '../events/select-controller.js';
import type { SliceDef } from '../events/reducers/index.js';
import type { EventEffect } from '../events/bus.js';
import type { RouterRoute } from '../events/reducers/router.js';
import type { AuthStatus, AuthUser } from '../events/reducers/auth.js';
import type { NotifyToast } from '../events/reducers/notify.js';
import type { LauncherPosition } from '../flow-ui/shell/drawer-geometry.js';

import '../components/pwa-install-banner.js';
import '../components/platform-spinner.js';
import { deepActiveElement } from '../utils/focus.js';
import '../components/glass-toast.js';
import '../components/platform-shell-page.js';
import '../components/platform-modal-stack.js';
import '../components/platform-bottom-sheet-stack.js';
import '../components/layout/platform-bottom-nav.js';
import '../components/layout/platform-top-bar.js';
import '../components/sheets/platform-service-switcher-sheet.js';
import '../components/platform-user-chip.js';
import '../components/platform-user-info-modal.js';
import '../components/platform-work-item-modal.js';
import '../components/platform-services-modal.js';
import '../components/platform-file-viewer-modal.js';
import './platform-services-page.js';
import { FlowUIDrawer } from '../flow-ui/shell/drawer.js';

export interface PlatformAssistantStaticConfig {
    serviceId: string;
    branchId: string;
    showLauncher: boolean;
    launcherPosition?: LauncherPosition;
}

interface PlatformAppCtor {
    defaultI18nNamespace?: string;
    factories?: CollectableFactory[];
    bottomNavItems?: unknown[];
    bottomNavHideOnRoutes?: string[];
    topBarEnabled?: boolean;
    topBarHideOnRoutes?: string[];
    routeMotionEnabled?: boolean;
    platformAssistant?: PlatformAssistantStaticConfig;
}

function isCollectableFactory(value: unknown): value is CollectableFactory {
    return isPlainRecord(value)
        && typeof value.name === 'string'
        && typeof value.kind === 'string'
        && typeof value.sliceKey === 'string'
        && value.slice !== undefined
        && value.slice !== null
        && typeof value.slice === 'object';
}

function collectableFactories(values: readonly unknown[], label: string): CollectableFactory[] {
    return values.map((value, index) => {
        if (!isCollectableFactory(value)) {
            throw new Error(`${label}[${index}] is not a collectable factory`);
        }
        return value;
    });
}

function requireStringList(values: readonly unknown[], label: string): string[] {
    return values.map((value, index) => {
        if (typeof value !== 'string') {
            throw new Error(`${label}[${index}] must be a string`);
        }
        return value;
    });
}

function readAppCtor(ctor: Function): PlatformAppCtor {
    const config: PlatformAppCtor = {};
    if ('defaultI18nNamespace' in ctor && typeof ctor.defaultI18nNamespace === 'string') {
        config.defaultI18nNamespace = ctor.defaultI18nNamespace;
    }
    if ('factories' in ctor && Array.isArray(ctor.factories)) {
        config.factories = collectableFactories(ctor.factories, 'PlatformApp.factories');
    }
    if ('bottomNavItems' in ctor && Array.isArray(ctor.bottomNavItems)) {
        config.bottomNavItems = ctor.bottomNavItems;
    }
    if ('bottomNavHideOnRoutes' in ctor && Array.isArray(ctor.bottomNavHideOnRoutes)) {
        config.bottomNavHideOnRoutes = requireStringList(ctor.bottomNavHideOnRoutes, 'PlatformApp.bottomNavHideOnRoutes');
    }
    if ('topBarEnabled' in ctor && typeof ctor.topBarEnabled === 'boolean') {
        config.topBarEnabled = ctor.topBarEnabled;
    }
    if ('topBarHideOnRoutes' in ctor && Array.isArray(ctor.topBarHideOnRoutes)) {
        config.topBarHideOnRoutes = requireStringList(ctor.topBarHideOnRoutes, 'PlatformApp.topBarHideOnRoutes');
    }
    if ('routeMotionEnabled' in ctor && typeof ctor.routeMotionEnabled === 'boolean') {
        config.routeMotionEnabled = ctor.routeMotionEnabled;
    }
    return config;
}

function errorName(error: unknown): string {
    if (isPlainRecord(error) && typeof error.name === 'string') {
        return error.name;
    }
    return '';
}

function toastVars(value: Record<string, unknown> | null): Record<string, string | number> | null {
    if (value === null) {
        return null;
    }
    const vars: Record<string, string | number> = {};
    for (const [key, field] of Object.entries(value)) {
        if (typeof field !== 'string' && typeof field !== 'number') {
            throw new Error(`PlatformApp: toast var ${key} must be a string or number`);
        }
        vars[key] = field;
    }
    return vars;
}

interface IslandOptions {
    /** Keep the list on the workspace when a detail pane owns the raised surface. */
    masterPane?: boolean;
    sidebar?: TemplateResult | null;
    padding?: PlatformIsland['padding'];
    contentNoScroll?: boolean;
    safeBottom?: boolean;
}

export interface BottomNavItem {
    key: string;
    routeKey?: string;
    params?: Record<string, string>;
    sheet?: string;
    sheetProps?: Record<string, unknown>;
    icon: string;
    labelKey: string;
    badge?: unknown;
    [key: string]: unknown;
}

interface AuthSelection {
    status: AuthStatus;
    user: AuthUser | null;
    activeCompanyId: string | null;
    sessionEndCause: string | null;
}

interface RouteSelection {
    routeKey: string | null;
    params: Record<string, string>;
    notFound: boolean;
}


export function renderPlatformAppShell(app: PlatformApp): TemplateResult | null {
    if (app._fatalShell === 'server-error') {
        return html`
            <platform-shell-page kind="server-error"></platform-shell-page>
        `;
    }
    if (app._routeNotFound) {
        return html`
            <platform-shell-page
                kind="not-found"
                .homeHref=${app._notFoundHomeHref}
            ></platform-shell-page>
        `;
    }
    return null;
}

export class PlatformApp extends PlatformElement {
    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: flex;
                flex-direction: row;
                width: var(--app-vw, 100vw);
                height: var(--app-vh, 100vh);
                overflow: hidden;
                background: var(--workspace-bg);
            }
            /* Встроенный ассистент остаётся под диалогами и нижними панелями.
               Внешний виджет сохраняет собственный слой на чужих сайтах. */
            flow-ui-drawer {
                z-index: var(--z-fixed);
            }
            .toast-region {
                --notice-floor: calc(var(--platform-safe-bottom) + var(--control-min-tap-target));
                position: fixed;
                z-index: var(--z-toast);
                inset-block-start: calc(var(--vv-offset-top, 0px) + var(--app-vh, 100vh) - var(--notice-floor));
                translate: 0 -100%;
                inset-inline: var(--platform-safe-left) var(--platform-safe-right);
                margin-inline: auto;
                box-sizing: border-box;
                width: min(32rem, calc(var(--app-vw, 100vw) - var(--platform-safe-left) - var(--platform-safe-right)));
                max-height: calc(var(--app-vh, 100vh) * 0.42);
                display: flex;
                flex-direction: column;
                align-items: center;
                gap: var(--space-2);
                padding: var(--space-4);
                overflow: auto;
                overscroll-behavior: contain;
                pointer-events: none;
            }
            .toast-region[data-upper] {
                inset-block-start: calc(var(--vv-offset-top, 0px) + var(--platform-safe-top) + var(--platform-top-bar-height));
                translate: none;
            }

            .sidebar {
                height: var(--app-vh, 100vh);
                flex-shrink: 0;
                background: var(--workspace-bg);
            }
            .sidebar[slot="side"] {
                --service-sidebar-width: 100%;
            }
            .main {
                display: flex;
                flex-direction: column;
                flex: 1;
                min-width: 0;
                min-height: 0;
                height: 100%;
                box-sizing: border-box;
                padding: var(--island-gutter);
                overflow: hidden;
            }
            .route-frame, .route-body {
                display: contents;
            }
            /* The frame owns system insets even when a full-screen route hides both bars. */
            @media (max-width: ${MOBILE_MAX_WIDTH_PX}px), (pointer: coarse) {
                .route-frame[data-workspace] {
                    box-sizing: border-box;
                    display: flex;
                    flex-direction: column;
                    width: 100%;
                    height: 100%;
                    min-width: 0;
                    min-height: 0;
                    padding: var(--platform-safe-top) var(--platform-safe-right) 0 var(--platform-safe-left);
                }
                .route-frame[data-workspace] > .route-body {
                    --app-vh: 100%;
                    --platform-safe-top: 0px;
                    --platform-mobile-sticky-header-padding-top: var(--space-2);
                    --platform-mobile-sticky-header-padding-left: var(--island-page-inset);
                    --platform-mobile-sticky-header-padding-right: var(--island-page-inset);
                    display: flex;
                    flex: 1;
                    min-width: 0;
                    min-height: 0;
                }
            }
            @media (max-width: ${MOBILE_MAX_WIDTH_PX}px) {
                /* Safari после фокуса может оставить layout viewport больше visualViewport.
                   Вкладки и закрытый launcher привязаны к размерам одной оболочки. */
                :host { position: relative; background: var(--bg-primary); }
                .sidebar { position: absolute; width: 0; height: 0; overflow: visible; }
                platform-bottom-nav { position: absolute; }
                platform-bottom-nav:not([hidden]) ~ .toast-region {
                    --notice-floor: var(--app-content-bottom-padding-mobile);
                }
                .route-frame[data-workspace]:has(~ platform-bottom-nav:not([hidden])) {
                    height: calc(100% - var(--app-content-bottom-padding-mobile));
                }
                .route-frame > platform-top-bar {
                    flex-shrink: 0;
                }
                flow-ui-drawer[with-launcher][data-drawer-gestures='off'] + platform-bottom-nav {
                    --nav-accessory: calc(var(--platform-bottom-nav-tap-target) + var(--space-1));
                }
                flow-ui-drawer[data-drawer-gestures='off']:not([open]):has(+ platform-bottom-nav:not([hidden])) {
                    position: absolute;
                    inset: auto
                        calc(max(var(--platform-safe-right), var(--platform-bottom-nav-inset)) + var(--space-2))
                        calc(var(--platform-safe-bottom) + var(--platform-bottom-nav-inset)
                            + (var(--platform-bottom-nav-height) - var(--platform-bottom-nav-tap-target)) / 2)
                        auto;
                }
                flow-ui-drawer[data-drawer-gestures='off']:has(+ platform-bottom-nav:not([hidden]))::part(launcher) {
                    width: var(--platform-bottom-nav-tap-target);
                    height: var(--platform-bottom-nav-tap-target);
                    box-shadow: var(--glass-shadow-subtle);
                }
            }
            .loading-container {
                box-sizing: border-box;
                display: flex;
                flex-direction: column;
                align-items: center;
                justify-content: center;
                align-self: stretch;
                flex: 1 1 auto;
                width: 100%;
                min-width: 0;
                min-height: var(--app-vh, 100vh);
                padding: 40px;
            }
        `,
    ];

    static override properties = {
        _bootstrapped: { state: true },
        _fatalShell:   { state: true },
        _routeNotFound:{ state: true },
        _notFoundHomeHref: { state: true },
    };

    declare _bootstrapped: boolean;
    declare _fatalShell: string | null;
    declare _routeNotFound: boolean;
    declare _notFoundHomeHref: string;

    _userLoadDispatched: boolean;
    _routeMotionSubscribed: boolean;
    _activeRouteTransition: ViewTransition | null;
    _toastsSelect: SelectController<NotifyToast[]>;
    _i18nReadySelect: SelectController<boolean>;
    _authSelect: SelectController<AuthSelection>;
    _routerSelect: SelectController<RouteSelection>;
    protected readonly platformAssistantClientTools: ClientToolsHandler | null = null;
    _platformAssistantContextProvider: () => Promise<Record<string, unknown>>;

    constructor() {
        super();
        const ctor = readAppCtor(this.constructor);
        if (typeof ctor.defaultI18nNamespace === 'string' && ctor.defaultI18nNamespace.length > 0) {
            setDefaultI18nNamespace(ctor.defaultI18nNamespace);
        }
        const factories: CollectableFactory[] = [
            ...collectableFactories(worktrackerWorkItemFactories, 'worktrackerWorkItemFactories'),
            accountDeletionOp,
            billingQuotesOp,
            syncDirectOp,
            ...(Array.isArray(ctor.factories) ? ctor.factories : []),
        ];
        const factorySlices: Record<string, SliceDef> = {};
        const factoryEffects: EventEffect[] = [
            createWorktrackerWorkItemCountsAuthEffect(),
        ];
        if (factories.length > 0) {
            const collected = collectFactories(factories);
            Object.assign(factorySlices, collected.slices);
            factoryEffects.push(...collected.effects);
        }
        const serviceSlices = this.getServiceSlices();
        const mergedSlices: Record<string, SliceDef> = { ...factorySlices };
        for (const [key, slice] of Object.entries(serviceSlices)) {
            if (mergedSlices[key]) {
                throw new Error(`PlatformApp: sliceKey "${key}" collision between factory and getServiceSlices()`);
            }
            mergedSlices[key] = slice;
        }
        const mergedEffects = [...factoryEffects, ...this.getServiceEffects()];
        // Bus поднимается в конструкторе до того как Lit активирует controllers.
        // Элементы, уже подключённые раньше (апгрейд при DSD-гидратации снапшота),
        // привязываются через очередь потребителей в setPlatformBus.
        setPlatformFilesRouteSegment(this.getFilesRouteSegment());
        if (!hasPlatformBus()) {
            bootstrapPlatformBus({
                baseUrl: this.getBaseUrl(),
                routes: this.getRoutes(),
                slices: mergedSlices,
                effects: mergedEffects,
                devMode: typeof location !== 'undefined' && /[?&]platform_devtools=1\b/.test(location.search),
            });
        }
        this._bootstrapped = true;
        this._userLoadDispatched = false;
        this._fatalShell = null;
        this._routeNotFound = false;
        this._notFoundHomeHref = '/';
        this._routeMotionSubscribed = false;
        this._activeRouteTransition = null;

        this._toastsSelect = this.select((s) => s.notify.toasts);
        this._i18nReadySelect = this.select((s) => isI18nBundleReady(s.i18n));
        this._authSelect = this.select((s): AuthSelection => ({
            status: s.auth.status,
            user: s.auth.user,
            activeCompanyId: s.auth.activeCompanyId,
            sessionEndCause: s.auth.sessionEndCause,
        }));
        this._routerSelect = this.select((s): RouteSelection => ({
            routeKey: s.router.routeKey,
            params: s.router.params,
            notFound: s.router.notFound,
        }));
        this._platformAssistantContextProvider = async () => {
            const routeValue = this._routerSelect.value;
            const routeKey = routeValue ? routeValue.routeKey : null;
            if (typeof routeKey !== 'string' || routeKey.length === 0) {
                throw new Error('PlatformApp Lara context requires routeKey');
            }
            const params = routeValue ? routeValue.params : null;
            if (!params || typeof params !== 'object' || Array.isArray(params)) {
                throw new Error('PlatformApp Lara context requires route params object');
            }
            const config = this._platformAssistantConfig();
            const auth = this._authSelect.value;
            const serviceContext = await this.getPlatformAssistantContextVariables(routeKey, params);
            const current = this._routerSelect.value;
            const session = this._authSelect.value;
            if (!this.isConnected || current.routeKey !== routeKey || current.params !== params
                || auth.activeCompanyId !== session.activeCompanyId || auth.user?.user_id !== session.user?.user_id) {
                throw new Error(this.t('draft_review.screen_changed', null, 'platform'));
            }
            if (!serviceContext || typeof serviceContext !== 'object' || Array.isArray(serviceContext)) {
                throw new Error('PlatformApp Lara context hook must return an object');
            }
            return {
                service: config.serviceId,
                route_key: routeKey,
                screen: routeKey,
                ...serviceContext,
            };
        };
    }

    getBaseUrl(): string { return ''; }
    /**
     * Ingress segment для Files API (`/networkle` → `networkle`). Frontend: getBaseUrl `/frontend`.
     */
    getFilesRouteSegment(): string {
        const base = this.getBaseUrl();
        if (typeof base !== 'string') {
            throw new Error('PlatformApp.getFilesRouteSegment: getBaseUrl must return string');
        }
        const segment = base.trim().replace(/^\/+|\/+$/g, '');
        if (segment === '') {
            throw new Error(
                'PlatformApp.getFilesRouteSegment: getBaseUrl must yield non-empty segment',
            );
        }
        return segment;
    }
    getRoutes(): RouterRoute[] { return []; }
    getServiceSlices(): Record<string, SliceDef> { return {}; }
    getServiceEffects(): EventEffect[] { return []; }
    rendersUnauthenticated(): boolean { return false; }
    shouldRenderPlatformAssistant(_routeKey: string | null, _params: Record<string, string>): boolean { return true; }
    /** Скрывает только плавающую кнопку. Ассистент остаётся доступен из шапки. */
    shouldShowAssistantLauncher(_routeKey: string | null): boolean { return true; }
    async getPlatformAssistantContextVariables(_routeKey: string, _params: Record<string, string>): Promise<Record<string, unknown>> { return {}; }

    /** Подкласс: false — не дергать GET /api/auth/me при connect (публичные страницы). */
    shouldRequestUserLoadOnConnect(): boolean { return true; }

    /** Сервис выбирает содержимое и владельца прокрутки. Геометрия и тема едины для всех маршрутов. */
    protected renderIsland(content: TemplateResult, options: IslandOptions = {}): TemplateResult {
        const { sidebar, padding = 'md', contentNoScroll = false, safeBottom = false } = options;
        return html`
            ${sidebar ? html`<div class="sidebar">${sidebar}</div>` : nothing}
            <main class="main">
                <platform-island
                    padding=${padding}
                    ?master-pane=${options.masterPane}
                    ?content-no-scroll=${contentNoScroll}
                    ?safe-bottom=${safeBottom}
                >${content}</platform-island>
            </main>
        `;
    }

    renderRoute(_routeKey: string | null, _params: Record<string, string>): TemplateResult {
        return html`<slot></slot>`;
    }

    protected get assistantDrawer() {
        const drawer = this.renderRoot.querySelector('flow-ui-drawer');
        return drawer instanceof FlowUIDrawer ? drawer : null;
    }

    /** Keep the conversation and pending tool call alive while revealing the workspace. */
    protected collapseAssistant() {
        this.assistantDrawer?.dispatchEvent(new Event('flow-ui-drawer-close'));
    }

    override async connectedCallback(): Promise<void> {
        super.connectedCallback();
        this._ensureRouteMotionSubscription();
        this.useDomEvent(this, 'draft-review-start', () => this.collapseAssistant());
        this.useDomEvent(this, 'focusin', () => this.positionToasts());
        this.useDomEvent(window.visualViewport ?? window, 'resize', () => this.positionToasts());
        if (this._userLoadDispatched) return;
        this._userLoadDispatched = true;
        if (mobileShell && !mobileLauncherTarget(new URL(location.href))) {
            try {
                await prepareChatStorage();
            } catch (error) {
                this._fatalShell = 'server-error';
                completeBootstrap();
                throw error;
            }
        }
        if (this.shouldRequestUserLoadOnConnect()) {
            this.dispatch(CoreAuthEvents.USER_LOAD_REQUESTED, null);
        } else {
            // Публичная страница: сразу считаем анонимом, чтобы рендер не ждал /me,
            // но фоновой пробой проверяем активную сессию — залогиненный пользователь
            // увидит «Dashboard» в шапке после ответа /api/auth/me.
            this.dispatch(CoreEvents.AUTH_ASSUMED_ANONYMOUS, null);
            this.dispatch(CoreAuthEvents.USER_SILENT_PROBE_REQUESTED, null);
        }
        // Native launch can leave this document as soon as /me returns.
        // The login modal already loads its own configuration when needed.
        if (!mobileShell) {
            // Способы входа зависят от сети и загружаются при открытии входа или приглашения.
            this.dispatch(CoreAuthEvents.DEMO_STATUS_REQUESTED, null);
        }
        completeBootstrap();
    }

    override disconnectedCallback(): void {
        this._routeMotionSubscribed = false;
        this._activeRouteTransition = null;
        super.disconnectedCallback();
    }

    _ensureRouteMotionSubscription(): void {
        if (this._routeMotionSubscribed) return;
        this._routeMotionSubscribed = true;
        this.useEvent(CoreEvents.ROUTER_ROUTE_CHANGED, event => {
            // Resolving a native entry to its session replaces a temporary route.
            // Animating that placeholder can stall first paint in a busy WebView.
            if (mobileShell && isPlainRecord(event.payload) && event.payload.replace === true) return;
            this._startRouteMotion();
        });
    }

    _startRouteMotion(): void {
        if (readAppCtor(this.constructor).routeMotionEnabled === false) return;
        if (prefersReducedMotion()) return;
        if (typeof document === 'undefined') return;
        // The native launch panel owns the first frame. Avoid a second transition
        // holding up the initial route while the WebView is still hidden.
        if (mobileShell && !document.documentElement.dataset.linnexFrame) return;
        if (typeof document.startViewTransition !== 'function') return;
        if (this._activeRouteTransition) return;

        let transition: ViewTransition;
        try {
            transition = document.startViewTransition(async () => {
                await this.updateComplete;
            });
        } catch (error) {
            const name = errorName(error);
            if (name === 'AbortError' || name === 'InvalidStateError') return;
            throw error;
        }
        this._activeRouteTransition = transition;
        const swallowRouteTransitionAbort = (error: unknown) => {
            const name = errorName(error);
            if (name !== 'AbortError' && name !== 'InvalidStateError') {
                // Штатный abort при быстрой смене маршрута гасится, остальное остаётся uncaught.
                throw error;
            }
        };
        // Все три промиса транзиции могут реджектиться (быстрая смена маршрута,
        // document.hidden): ready/updateCallbackDone/finished — гасим каждый.
        transition.ready.catch(swallowRouteTransitionAbort);
        transition.updateCallbackDone.catch(swallowRouteTransitionAbort);
        transition.finished
            .catch(swallowRouteTransitionAbort)
            .finally(() => {
                if (this._activeRouteTransition === transition) {
                    this._activeRouteTransition = null;
                }
            });
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        this._handleAuthSideEffects();
        if (this.lastToasts !== this._toastsSelect.value) {
            this.lastToasts = this._toastsSelect.value;
            this.positionToasts();
        }
        const auth = this._authSelect?.value;
        const route = this._routerSelect?.value;
        const canRender = auth?.status === 'authenticated'
            || (auth?.status === 'unauthenticated' && this.rendersUnauthenticated());
        // The login dialog mounts before the locale bundle. Do not expose raw translation keys.
        if (this._fatalShell || (this._i18nReadySelect.value && (route?.notFound
            || auth?.status === 'error' || (route?.routeKey && canRender)))) {
            reportRenderedRoute();
        }
    }

    private lastToasts: readonly NotifyToast[] = [];

    private positionToasts(): void {
        if (!this._toastsSelect.value.length) return;
        const region = this.renderRoot.querySelector('.toast-region');
        if (!region || region.matches(':focus-within')) return;
        const active = deepActiveElement(this.ownerDocument);
        const viewport = window.visualViewport;
        const middle = (viewport?.offsetTop ?? 0) + (viewport?.height ?? window.innerHeight) / 2;
        region.toggleAttribute('data-upper', !!active && active !== this.ownerDocument.body
            && active.getBoundingClientRect().top > middle);
    }

    private _renderToasts(): TemplateResult {
        const messages = this._i18nReadySelect?.value ? this._toastsSelect.value : [];
        return html`
            <div class="toast-region" aria-live="polite" aria-relevant="additions text">
                ${repeat(messages, toast => toast, toast => html`
                    <glass-toast
                        .type=${toast.type}
                        .message=${this._resolveToastMessage(toast)}
                        .duration=${toast.duration}
                        .diagnostic=${toast.diagnostic}
                        @close=${() => this.dispatch(CoreEvents.UI_TOAST_DISMISS, { id: toast.id })}
                    ></glass-toast>
                `)}
            </div>
        `;
    }

    _resolveToastMessage(t: NotifyToast): string {
        if (!t.i18n_key) return t.message;
        const bus = hasPlatformBus() ? getPlatformBus() : null;
        const i18nState = bus ? bus.getState().i18n : null;
        if (!i18nState) return t.message || t.i18n_key;
        const [nsOrKey = '', ...rest] = t.i18n_key.split(':');
        const key = rest.length > 0 ? rest.join(':') : nsOrKey;
        const namespace = rest.length > 0 ? nsOrKey : undefined;
        return translate(i18nState, key, mergePlatformI18nVars(toastVars(t.i18n_vars)), namespace);
    }

    _handleAuthSideEffects(): void {
        const auth = this._authSelect ? this._authSelect.value : null;
        if (!auth) return;
        if (
            auth.status === 'unauthenticated'
            && !this.rendersUnauthenticated()
            && auth.sessionEndCause !== 'logout'
        ) {
            redirectToLogin();
        }
    }

    _platformAssistantConfig(): PlatformAssistantStaticConfig {
        const rawAssistant = 'platformAssistant' in this.constructor ? this.constructor.platformAssistant : undefined;
        if (!isPlainRecord(rawAssistant)) {
            throw new Error('PlatformApp subclass must define static platformAssistant');
        }
        const config = rawAssistant;
        if (typeof config.serviceId !== 'string' || !/^[a-z][a-z0-9_]*$/.test(config.serviceId)) {
            throw new Error('PlatformApp platformAssistant.serviceId must be lowercase snake_case');
        }
        if (typeof config.branchId !== 'string' || !/^[a-z][a-z0-9_]*$/.test(config.branchId)) {
            throw new Error('PlatformApp platformAssistant.branchId must be lowercase snake_case');
        }
        if (typeof config.showLauncher !== 'boolean') {
            throw new Error('PlatformApp platformAssistant.showLauncher must be boolean');
        }
        if (
            config.launcherPosition !== undefined
            && config.launcherPosition !== 'bottom-right'
            && config.launcherPosition !== 'bottom-left'
        ) {
            throw new Error(
                "PlatformApp platformAssistant.launcherPosition must be 'bottom-right' or 'bottom-left'",
            );
        }
        const assistant: PlatformAssistantStaticConfig = {
            serviceId: config.serviceId,
            branchId: config.branchId,
            showLauncher: config.showLauncher,
        };
        if (config.launcherPosition === 'bottom-right' || config.launcherPosition === 'bottom-left') {
            assistant.launcherPosition = config.launcherPosition;
        }
        return assistant;
    }

    _renderPlatformAssistant(auth: AuthSelection, routeKey: string | null, params: Record<string, string>): TemplateResult | typeof nothing {
        if (auth.status !== 'authenticated') {
            return nothing;
        }
        if (!this.shouldRenderPlatformAssistant(routeKey, params)) {
            return nothing;
        }
        const config = this._platformAssistantConfig();
        const companyId = auth.activeCompanyId;
        if (typeof companyId !== 'string' || companyId.trim() === '') {
            throw new Error('PlatformApp Lara requires active company_id');
        }
        const voiceBaseUrl = resolveVoiceHttpOrigin();
        const voiceEnabled = voiceBaseUrl !== '';
        const launcherPosition = config.launcherPosition === 'bottom-left'
            ? 'bottom-left'
            : 'bottom-right';
        return html`
            <flow-ui-drawer
                data-embed-position=${launcherPosition}
                .config=${{
                    flowId: 'lara',
                    branchId: config.branchId,
                    baseUrl: '/flows',
                    profile: 'spa',
                    showLauncher: config.showLauncher && this.shouldShowAssistantLauncher(routeKey),
                    launcherPosition,
                    getRequestHeaders: () => companyNamespaceHeader(companyId),
                    serviceId: config.serviceId,
                    companyId: companyId.trim(),
                    voiceEnabled,
                    voiceBaseUrl,
                    getExtraMetadataVariables: this._platformAssistantContextProvider,
                    clientToolsHandler: this.platformAssistantClientTools,
                    toggleEventName: PLATFORM_LARA_TOGGLE_EVENT,
                }}
            ></flow-ui-drawer>
        `;
    }

    override render(): TemplateResult {
        return html`${this._renderShell()}${this._renderToasts()}`;
    }

    private _renderShell(): TemplateResult {
        const shell = renderPlatformAppShell(this);
        if (shell !== null) return shell;

        const auth = this._authSelect ? this._authSelect.value : null;
        const route = this._routerSelect ? this._routerSelect.value : null;

        if (!auth || auth.status === 'unknown' || auth.status === 'validating'
            || (auth.status === 'unauthenticated' && !this.rendersUnauthenticated())) {
            return html`
                <div class="loading-container" aria-busy="true">
                    <platform-spinner size="xl"></platform-spinner>
                </div>
            `;
        }
        if (auth.status === 'error') {
            return html`<platform-shell-page kind="server-error"></platform-shell-page>`;
        }

        if (route && route.notFound) {
            return html`<platform-shell-page kind="not-found" .homeHref=${this._notFoundHomeHref}></platform-shell-page>`;
        }

        const routeKey = route ? route.routeKey : null;
        const params = route ? route.params : {};
        const ctor = readAppCtor(this.constructor);
        const bottomNavItems = 'getBottomNavItems' in this && typeof this.getBottomNavItems === 'function'
            ? this.getBottomNavItems()
            : (Array.isArray(ctor.bottomNavItems) ? ctor.bottomNavItems : []);
        const bottomNavHideOnRoutes = Array.isArray(ctor.bottomNavHideOnRoutes)
            ? ctor.bottomNavHideOnRoutes
            : [];
        const topBarEnabled = ctor.topBarEnabled === true;
        const topBarHideOnRoutes = Array.isArray(ctor.topBarHideOnRoutes)
            ? ctor.topBarHideOnRoutes
            : [];
        const hideTopBar = routeKey !== null && topBarHideOnRoutes.includes(routeKey);
        return html`
            <div class="route-frame" data-modal-background ?data-workspace=${auth.status === 'authenticated' && bottomNavItems.length > 0}>
                ${topBarEnabled && !hideTopBar ? html`<platform-top-bar></platform-top-bar>` : nothing}
                <pwa-install-banner></pwa-install-banner>
                <div class="route-body">${this.renderRoute(routeKey, params)}</div>
            </div>
            ${this._renderPlatformAssistant(auth, routeKey, params)}
            ${bottomNavItems.length > 0
                ? html`
                    <platform-bottom-nav
                        .items=${bottomNavItems}
                        .hideOnRoutes=${bottomNavHideOnRoutes}
                    ></platform-bottom-nav>
                `
                : ''}
            <platform-modal-stack></platform-modal-stack>
            <platform-bottom-sheet-stack></platform-bottom-sheet-stack>
        `;
    }
}

export function platformBus() {
    return getPlatformBus();
}
