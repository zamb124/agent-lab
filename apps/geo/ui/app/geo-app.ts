/**
 * GeoApp — корневой компонент сервиса Geo.
 *
 * Event-driven canon: слои и реестр покрытия — фабрики
 * `@platform/lib/events/resources/geo-*.resource.js`; маршрутизация —
 * `createRouterEffect`, SPA сервится по `/geo`.
 *
 * Маршруты:
 *   /geo                → overview (карта канонических слоёв)
 *   /geo/sources        → sources (регионы, источники, статистика)
 *   /geo/route-lab      → route_lab (маршрутная лаборатория)
 */

import { html, css } from 'lit';
import type { PropertyValues } from 'lit';
import { PlatformApp } from '@platform/lib/base/PlatformApp.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import { createRouterEffect } from '@platform/lib/events/effects/router.effect.js';
import { applyCompanyHostRedirectIfNeeded } from '@platform/lib/utils/company-host-guard.js';
import { COMPANIES_EVENTS } from '@platform/lib/events/reducers/companies.js';
import type { CompanyListEntry } from '@platform/lib/utils/company-host-guard.js';

import '@platform/lib/events/resources/geo-layers.resource.js';
import '@platform/lib/events/resources/geo-coverage.resource.js';
import '@platform/lib/events/resources/geo-route.resource.js';
import { geoLayersOp, geoLayerFeaturesOp, geoMapSlice } from '@platform/lib/events/resources/geo-layers.resource.js';
import {
    geoAddressSuggestOp,
    geoAddressNearestOp,
    geoAddressesInZoneOp,
} from '@platform/lib/events/resources/geo-addresses.resource.js';
import {
    geoRegionsResource,
    geoSourcesOp,
    geoStatsOp,
    geoCursorsOp,
    geoCursorResetOp,
    geoEnrichOp,
    geoEnrichRetryOp,
    geoImportStatusOp,
    geoImportRunOp,
} from '@platform/lib/events/resources/geo-coverage.resource.js';
import {
    geoRouteOp,
    geoMatrixOp,
    geoOrderOp,
    geoIsochroneOp,
} from '@platform/lib/events/resources/geo-route.resource.js';
import {
    geoAddressCreateOp,
    geoAddressUpdateOp,
    geoAddressRemoveOp,
    geoAddressRevertOp,
    geoOverridesOp,
    geoFeatureSuppressOp,
    geoFeatureUnsuppressOp,
    geoEdgeCloseOp,
    geoEdgeOpenOp,
} from '@platform/lib/events/resources/geo-admin.resource.js';

function companyListEntries(list: readonly { company_id?: unknown; subdomain?: unknown }[]): readonly CompanyListEntry[] {
    return list.map((company) => {
        if (typeof company.company_id !== 'string' || company.company_id.length === 0) {
            throw new Error('companies.list: company_id required');
        }
        const entry: CompanyListEntry = { company_id: company.company_id };
        if (typeof company.subdomain === 'string') entry.subdomain = company.subdomain;
        return entry;
    });
}

import '@platform/lib/components/layout/platform-island.js';
import '../components/geo-sidebar.js';
import '../pages/geo-overview-page.js';
import '../pages/geo-sources-page.js';
import '../pages/geo-route-lab-page.js';
import '../pages/geo-map-lab-page.js';
import '../pages/geo-addresses-page.js';

const GEO_ROUTES = [
    { key: 'overview',  path: '',            titleKey: 'routes.overview' },
    { key: 'sources',   path: 'sources',     titleKey: 'routes.sources' },
    { key: 'addresses', path: 'addresses',   titleKey: 'routes.addresses' },
    { key: 'route_lab', path: 'route-lab',   titleKey: 'routes.route_lab' },
    { key: 'map_lab',   path: 'map-lab',     parent: 'overview', titleKey: 'routes.map_lab' },
];

export class GeoApp extends PlatformApp {
    static defaultI18nNamespace = 'geo';
    static bottomNavItems = [
        { key: 'overview', routeKey: 'overview', icon: 'globe', labelKey: 'bottom_nav.overview' },
        { key: 'sources', routeKey: 'sources', icon: 'layers', labelKey: 'bottom_nav.sources' },
        { key: 'addresses', routeKey: 'addresses', icon: 'pin', labelKey: 'bottom_nav.addresses' },
        { key: 'route_lab', routeKey: 'route_lab', icon: 'circular-connection', labelKey: 'bottom_nav.route_lab' },
        { key: 'profile', sheet: 'platform.service_switcher', icon: 'user', labelKey: 'bottom_nav.profile' },
    ];
    static platformAssistant = {
        branchId: 'geo',
        serviceId: 'geo',
        showLauncher: true,
    };

    private _companiesListSel: SelectController<readonly CompanyListEntry[]>;
    private _companiesLoadingSel: SelectController<boolean>;

    constructor() {
        super();
        this._companiesListSel = this.select((s) => companyListEntries(s.companies.list));
        this._companiesLoadingSel = this.select((s) => s.companies.loading);
    }

    static factories = [
        geoLayersOp,
        geoLayerFeaturesOp,
        geoMapSlice,
        geoAddressSuggestOp,
        geoAddressNearestOp,
        geoAddressesInZoneOp,
        geoRegionsResource,
        geoSourcesOp,
        geoStatsOp,
        geoCursorsOp,
        geoCursorResetOp,
        geoEnrichOp,
        geoEnrichRetryOp,
        geoImportStatusOp,
        geoImportRunOp,
        geoRouteOp,
        geoMatrixOp,
        geoOrderOp,
        geoIsochroneOp,
        geoAddressCreateOp,
        geoAddressUpdateOp,
        geoAddressRemoveOp,
        geoAddressRevertOp,
        geoOverridesOp,
        geoFeatureSuppressOp,
        geoFeatureUnsuppressOp,
        geoEdgeCloseOp,
        geoEdgeOpenOp,
    ];

    static override styles = [
        PlatformApp.styles,
        css`
            .main {
                flex: 1;
                min-width: 0;
                height: var(--app-vh, 100vh);
                display: flex;
                flex-direction: column;
                padding: var(--space-4);
                overflow: hidden;
            }
            platform-island {
                flex: 1;
                min-height: 0;
                min-width: 0;
            }
            @media (max-width: 767px) {
                .main { padding: 0; }
                .sidebar { position: absolute; width: 0; height: 0; overflow: visible; }
            }
        `,
    ];

    override getBaseUrl() { return '/geo'; }

    override getRoutes() { return []; }

    override getServiceEffects() {
        return [
            createRouterEffect({ baseUrl: '/geo', routes: GEO_ROUTES }),
        ];
    }

    override updated(changed: PropertyValues<this>) {
        super.updated(changed);
        const auth = this._authSelect.value;
        applyCompanyHostRedirectIfNeeded(
            auth,
            this._companiesListSel.value,
            Boolean(this._companiesLoadingSel.value),
            { loadCompanies: () => this.dispatch(COMPANIES_EVENTS.LOAD_REQUESTED, null) },
        );
    }

    override async getPlatformAssistantContextVariables(
        routeKey: string,
        _params: Record<string, string>,
    ) {
        return { geo_route: routeKey };
    }

    override renderRoute(routeKey: string | null) {
        let content;
        switch (routeKey) {
            case 'sources':
                content = html`<geo-sources-page></geo-sources-page>`;
                break;
            case 'addresses':
                content = html`<geo-addresses-page></geo-addresses-page>`;
                break;
            case 'route_lab':
                content = html`<geo-route-lab-page></geo-route-lab-page>`;
                break;
            case 'map_lab':
                content = html`<geo-map-lab-page></geo-map-lab-page>`;
                break;
            case 'overview':
            default:
                content = html`<geo-overview-page></geo-overview-page>`;
                break;
        }
        return html`
            <div class="sidebar"><geo-sidebar></geo-sidebar></div>
            <div class="main">
                <platform-island>${content}</platform-island>
            </div>
        `;
    }
}

customElements.define('geo-app', GeoApp);
