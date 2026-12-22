/**
 * LinnexLocalModelsApp — корневой компонент реестра системных моделей Linnex.
 *
 * Полностью event-driven canon: домен описан фабриками в
 * `events/resources/*.resource.js` и регистрируется через `static factories`.
 * Маршрутизация — через core router.effect; SPA сервится по `/litserve`.
 *
 * Маршруты:
 *   /litserve            -> models
 */

import { html, type TemplateResult } from 'lit';
import { PlatformApp } from '@platform/lib/base/PlatformApp.js';
import { createRouterEffect } from '@platform/lib/events/effects/router.effect.js';

import { linnexLocalModelsResource, linnexLocalModelRetryOp } from '../events/resources/models.resource.js';
import { buildLitserveAssistantContext } from '../_helpers/platform-assistant-context.js';

import '../components/litserve-sidebar.js';
import '../pages/litserve-models-page.js';

const LINNEX_LOCAL_MODELS_ROUTES = [
    { key: 'models', path: '', titleKey: 'routes.models' },
    { key: 'platform_services', path: 'services', parent: 'models', titleKey: 'routes.platform_services' },
];

/** Mobile shell: реестр моделей + профиль/переключатель сервисов (как в RAG/Sync). */
const LINNEX_LOCAL_MODELS_BOTTOM_NAV_ITEMS = [
    { key: 'models', routeKey: 'models', icon: 'database', labelKey: 'bottom_nav.models' },
    { key: 'profile', sheet: 'platform.service_switcher', icon: 'user', labelKey: 'bottom_nav.profile' },
];

export class LinnexLocalModelsApp extends PlatformApp {
    static defaultI18nNamespace = 'litserve';
    static bottomNavItems = LINNEX_LOCAL_MODELS_BOTTOM_NAV_ITEMS;
    static bottomNavHideOnRoutes = [];
    static platformAssistant = {
        branchId: 'litserve',
        serviceId: 'litserve',
        showLauncher: true,
    };

    static factories = [
        linnexLocalModelsResource,
        linnexLocalModelRetryOp,
    ];

    override getBaseUrl() { return '/litserve'; }

    override getRoutes() { return []; }

    override getServiceEffects() {
        return [
            createRouterEffect({ baseUrl: '/litserve', routes: LINNEX_LOCAL_MODELS_ROUTES }),
        ];
    }

    override shouldRenderPlatformAssistant(_routeKey: string | null) {
        return true;
    }

    override async getPlatformAssistantContextVariables(routeKey: string, _params: Record<string, string>) {
        return buildLitserveAssistantContext(routeKey);
    }

    override renderRoute(routeKey: string | null) {
        const _key = routeKey === 'models' || !routeKey ? 'models' : routeKey;
        let content: TemplateResult;
        switch (_key) {
            case 'platform_services':
                content = html`<platform-services-page></platform-services-page>`;
                break;
            case 'models':
                content = html`<linnex-local-models-page></linnex-local-models-page>`;
                break;
            default:
                content = html`<linnex-local-models-page></linnex-local-models-page>`;
                break;
        }
        const useIslandFullBleed = _key === 'models';
        return this.renderIsland(content, {
            sidebar: html`<litserve-sidebar></litserve-sidebar>`,
            padding: useIslandFullBleed ? 'none' : 'md',
            safeBottom: useIslandFullBleed,
        });
    }
}

customElements.define('litserve-app', LinnexLocalModelsApp);
