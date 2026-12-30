/**
 * Минимальный платформенный рантайм для UI Kit preview-страницы.
 *
 * Компоненты платформы рендерятся только внутри bus-контекста: `t()` читает
 * state.i18n, brand-утилиты ждут brand bootstrap. Playground — хост-приложение,
 * поэтому поднимает тот же минимальный рантайм, что embed/autoload-страницы:
 * EventBus без сетевых effects, бандл переводов с публичного /api/i18n/<locale>,
 * brand bootstrap из window.location. Готовность — window.__UI_KIT_RUNTIME_READY__.
 */

import { EventBus } from '../events/bus.js';
import { EventLog } from '../events/log.js';
import { buildPlatformReducer } from '../events/reducers/index.js';
import { isPlainRecord } from '../events/payload.js';
import { CoreEvents } from '../events/contract.js';
import { TEAM_EVENTS } from '../events/reducers/team.js';
import { setPlatformBus, hasPlatformBus } from '../events/bus-singleton.js';
import type { PlatformBusLike } from '../events/bus-singleton.js';
import { getPlatformBrandBootstrap, setPlatformBrandBootstrap } from '../utils/platform-brand.js';
import { resolveInitialUiLocale } from '../utils/i18n-initial-locale.js';
import { setDefaultI18nNamespace } from '../utils/i18n-namespace.js';
import { registerFactory, hasFactory } from '../events/factory-registry.js';
import { collectFactories } from '../events/factories/register.js';
import { secretsVariablesResource } from '../events/resources/secrets-variables.resource.js';
import { secretsVariablesResolveOp } from '../events/resources/secrets-variables-resolve.resource.js';
import { secretsVariableVersionsLoadOp } from '../events/resources/secrets-variable-versions.resource.js';
import { catalogsListOp, documentsListOp, documentsSearchOp } from '../events/resources/office-documents-browse.resource.js';
import { platformFileCreateOp } from '../events/factories/platform-file-create.js';
import { geoAddressNearestOp } from '../events/resources/geo-addresses.resource.js';
import { buildPlatformAuxiliaryFileCreateSpecJson } from '../utils/file-create-spec.js';
import type { PaletteItem } from '../components/platform-command-palette.js';
import { accountDeletionOp } from '../events/resources/account-deletion.resource.js';
import { billingQuotesOp } from '../events/resources/billing-quotes.resource.js';
import type { BillingQuotes } from '../events/wire/frontend.gen.js';
import { syncSupportResolveOp } from '../events/resources/sync-support.resource.js';
import { workItemGetOp, worktrackerWorkItemFactories } from '../events/resources/work-items.resource.js';
import { createIconEffect } from '../events/effects/icon.effect.js';
import { geoLayersOp, geoLayerFeaturesOp, geoMapSlice } from '../events/resources/geo-layers.resource.js';
import { PWA_EVENTS } from '../events/effects/pwa.effect.js';

declare global {
    interface Window {
        __UI_KIT_RUNTIME_READY__?: boolean;
    }
}

function ensureBrandBootstrap(): void {
    if (getPlatformBrandBootstrap()) {
        return;
    }
    const { hostname, port, protocol, origin } = window.location;
    setPlatformBrandBootstrap({
        isProduction: false,
        baseDomain: hostname,
        portSuffix: port ? `:${port}` : '',
        protocol: protocol.replace(':', ''),
        platformName: 'Platform',
        supportEmail: '',
        logoPath: '',
        apexOrigin: `${origin}/`,
        supportedDomains: [hostname],
        modelsProductName: 'Models',
        voiceProductName: 'Voice',
        llmsDisplayLabel: 'LLMs',
        flowsProductLabel: 'Flows',
    });
}

async function loadLocaleBundle(locale: string): Promise<Record<string, unknown>> {
    const response = await fetch(`/api/i18n/${encodeURIComponent(locale)}`, {
        credentials: 'same-origin',
    });
    if (!response.ok) {
        throw new Error(`ui-kit preview: /api/i18n/${locale} -> ${response.status}`);
    }
    const bundle = await response.json();
    if (bundle === null || typeof bundle !== 'object' || Array.isArray(bundle)) {
        throw new Error(`ui-kit preview: /api/i18n/${locale} bundle must be object`);
    }
    return bundle as Record<string, unknown>;
}

/**
 * Демо-состояние приложения после входа: компоненты читают state.router/auth/pwa
 * как в реальном приложении — preview сееет те же события с реалистичными данными.
 */
function seedDemoState(bus: PlatformBusLike): void {
    bus.dispatch(CoreEvents.AUTH_USER_LOADED, {
        user: {
            id: 'demo-user-1',
            user_id: 'demo-user-1',
            name: 'Анна Смирнова',
            email: 'anna@example.com',
            company_id: 'demo-company',
            company_name: 'ООО «Ромашка»',
            raw: { user_id: 'demo-user-1', name: 'Анна Смирнова', email: 'anna@example.com' },
        },
    }, { source: 'system' });
    const user = bus.getState().auth.user;
    if (user) {
        bus.dispatch(TEAM_EVENTS.MEMBERS_LOADED, {
            items: [{ user_id: user.user_id, name: user.name }],
        }, { source: 'system' });
    }
    bus.dispatch(CoreEvents.ROUTER_ROUTES_REGISTERED, {
        routes: [
            { key: 'home', path: '/' },
            { key: 'documents', path: '/documents' },
            { key: 'documents.folder', path: '/documents/:folderId', parent: 'documents' },
        ],
    }, { source: 'system' });
    bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, {
        routeKey: 'documents.folder',
        params: { folderId: 'demo-folder' },
        pathname: '/documents/demo-folder',
    }, { source: 'system' });
    bus.dispatch(PWA_EVENTS.DEPLOYMENT_VERSION_LOADED, { version: '2026.12.5-demo' }, { source: 'system' });
}

/** Данные и обработчики хоста, которые нельзя передать через JSON варианта. */
export function createPreviewElement(tag: string): HTMLElement {
    const element = document.createElement(tag);
    if (tag === 'platform-command-palette') {
        const items: PaletteItem[] = [
            { id: 'documents', label: 'Документы', icon: 'file' },
            { id: 'team', label: 'Команда', icon: 'user' },
            { id: 'requests', label: 'Заявки', icon: 'inbox' },
        ];
        Object.assign(element, {
            provider: async (query: string) => items.filter(({ label }) =>
                label.toLowerCase().includes(query.trim().toLowerCase())),
        });
    }
    if (tag === 'platform-file-picker-modal') {
        Object.assign(element, {
            uploadSpec: buildPlatformAuxiliaryFileCreateSpecJson({}),
            onSelect: (file: unknown) => element.dispatchEvent(new CustomEvent('change', { detail: file })),
        });
    }
    return element;
}

async function bootstrapUiKitRuntime(): Promise<void> {
    ensureBrandBootstrap();
    // Preview — хост-приложение уровня frontend: компоненты без явного namespace
    // разрешают ключи так же, как внутри сервиса frontend.
    setDefaultI18nNamespace('frontend');
    // Фабрики команд, которые компоненты читают через useResource/useOp — те же,
    // что регистрирует frontend app; preview хостит их без boot полного приложения.
    // collectFactories даёт их slices/effects — bus строится с ними, как в приложении.
    const factories = [
        ...worktrackerWorkItemFactories,
        accountDeletionOp,
        syncSupportResolveOp,
        billingQuotesOp,
        catalogsListOp,
        documentsListOp,
        documentsSearchOp,
        platformFileCreateOp,
        geoAddressNearestOp,
        secretsVariablesResource,
        secretsVariablesResolveOp,
        secretsVariableVersionsLoadOp,
        geoLayersOp,
        geoLayerFeaturesOp,
        geoMapSlice,
    ];
    for (const factory of factories) {
        if (!hasFactory(factory.name)) {
            registerFactory(factory);
        }
    }
    const collected = collectFactories(factories);
    if (!hasPlatformBus()) {
        const { reducer, initialState } = buildPlatformReducer(collected.slices);
        const bus = new EventBus({
            reducer,
            initialState,
            log: new EventLog({ capacity: 200 }),
        });
        // Иконки грузятся по требованию через тот же effect, что и в приложении:
        // компоненты диспатчат load_requested, effect доставляет SVG в state.icon.
        bus.registerEffect(createIconEffect({ platformApexOrigin: window.location.origin }));
        setPlatformBus(bus);
    }
    const { getPlatformBus } = await import('../events/bus-singleton.js');
    const bus = getPlatformBus();
    const locale = resolveInitialUiLocale();
    const bundle = await loadLocaleBundle(locale);
    bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, { locale, bundle }, { source: 'system' });
    bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale }, { source: 'system' });
    seedDemoState(bus);
    // This isolated playground has no WS transport. Resolve only the specimen from its manifest.
    bus.subscribeType(billingQuotesOp.events.REQUESTED, event => {
        const result: BillingQuotes = {
            company_id: 'demo-company', user_id: 'demo-user-1', company_name: locale === 'ru' ? 'Пример' : 'Example',
            plan: 'basic', currency: 'RUB', sandbox_remaining_ms: 0, provider_options: {}, default_retrieval: { semantic: true, rerank: true }, rerank_models: {}, speech_sources: {}, model_routes: { llm_chat: 'free' },
            rates: [
                { key: 'recording', state: 'paid', amount: '0.075', example_quantity: 20, example_total: '1.50' },
                { key: 'room', state: 'paid', amount: '0.015', example_quantity: 20, example_total: '0.30' },
            ],
        };
        queueMicrotask(() => bus.dispatch(billingQuotesOp.events.SUCCEEDED, { result },
            { source: 'system', causation_id: event.id }));
    });
    bus.subscribeType(workItemGetOp.events.REQUESTED, event => {
        if (!isPlainRecord(event.payload) || event.payload.work_item_id !== 'sample-delivery') return;
        queueMicrotask(() => bus.dispatch(workItemGetOp.events.SUCCEEDED, {
            result: {
                work_item_id: 'sample-delivery', company_id: 'demo-company', state: 'in_progress',
                priority: 'normal', kind: 'generic',
                title: locale === 'ru' ? 'Согласовать договор поставки' : 'Review the supply agreement',
                description: locale === 'ru' ? 'Проверить даты отгрузки.' : 'Check the shipping dates.',
            },
        }, { source: 'system', causation_id: event.id }));
    });
    window.__UI_KIT_RUNTIME_READY__ = true;
}

const ready = bootstrapUiKitRuntime();
ready.catch((error: unknown) => {
    // Панель preview обязана показать причину, а не молча висеть на пустом компоненте.
    window.reportError(new Error('ui-kit preview bootstrap failed', { cause: error }));
});

export const uiKitRuntimeReady: Promise<void> = ready;
