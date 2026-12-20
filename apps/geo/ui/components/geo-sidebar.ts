/**
 * GeoSidebar — навигация сервиса Geo.
 *
 * Active route подсвечивается по `state.router.routeKey`. Переходы — через
 * `this.navigate(routeKey)`.
 */

import { html } from 'lit';
import { PlatformServiceNavigation } from '@platform/lib/components/layout/platform-service-navigation.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import '@platform/lib/components/platform-icon.js';

const NAV_ITEMS = [
    { route: 'overview',  icon: 'globe',                label_key: 'sidebar.menu_overview' },
    { route: 'sources',   icon: 'layers',               label_key: 'sidebar.menu_sources' },
    { route: 'addresses', icon: 'pin',                  label_key: 'sidebar.menu_addresses' },
    { route: 'route_lab', icon: 'circular-connection',  label_key: 'sidebar.menu_route_lab' },
    { route: 'map_lab',   icon: 'pin',                  label_key: 'sidebar.menu_map_lab' },
];

export class GeoSidebar extends PlatformServiceNavigation {
    static i18nNamespace = 'geo';

    private _routeKeySel: SelectController<string | null>;

    constructor() {
        super();
        this._routeKeySel = this.select((s) => s.router.routeKey);
    }

    private _isActive(route: string) {
        return this._routeKeySel.value === route || (route === 'overview' && this._routeKeySel.value === null);
    }

    private _renderNavItem(item: { route: string; icon: string; label_key: string }) {
        return html`
            <button
                class="nav-item ${this._isActive(item.route) ? 'active' : ''}"
                @click=${() => this.navigate(item.route)}
            >
                <platform-icon name=${item.icon} size="18"></platform-icon>
                <span class="nav-label">${this.t(item.label_key)}</span>
            </button>
        `;
    }

    override render() {
        return this.renderServiceSidebar(
            '/static/core/assets/service_logos/geo_logo.svg',
            this.t('sidebar.title'),
            html`
                <nav>
                    ${NAV_ITEMS.map((item) => this._renderNavItem(item))}
                </nav>
            `,
        );
    }
}

customElements.define('geo-sidebar', GeoSidebar);
