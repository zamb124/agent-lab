/**
 * GeoSidebar — навигация сервиса Geo.
 *
 * Active route подсвечивается по `state.router.routeKey`. Переходы — через
 * `this.navigate(routeKey)`.
 */

import { PlatformServiceNavigation } from '@platform/lib/components/layout/platform-service-navigation.js';

const NAV_ITEMS = [
    { route: 'overview',  icon: 'globe',                label_key: 'sidebar.menu_overview' },
    { route: 'sources',   icon: 'layers',               label_key: 'sidebar.menu_sources' },
    { route: 'addresses', icon: 'pin',                  label_key: 'sidebar.menu_addresses' },
    { route: 'route_lab', icon: 'circular-connection',  label_key: 'sidebar.menu_route_lab' },
    { route: 'map_lab',   icon: 'pin',                  label_key: 'sidebar.menu_map_lab' },
];

export class GeoSidebar extends PlatformServiceNavigation {
    static i18nNamespace = 'geo';

    private readonly routeKey = this.select(s => s.router.routeKey);

    override render() {
        return this.renderServiceSidebar(
            '/static/core/assets/service_logos/geo_logo.svg',
            this.t('sidebar.title'),
            this.renderRouteMenu(NAV_ITEMS, this.routeKey.value ?? 'overview'),
        );
    }
}

customElements.define('geo-sidebar', GeoSidebar);
