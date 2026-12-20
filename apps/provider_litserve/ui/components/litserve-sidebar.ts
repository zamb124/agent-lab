/**
 * LinnexModelsSidebar — навигация реестра системных моделей Linnex.
 *
 * Активный маршрут берётся из `state.router.routeKey`. Переходы — через
 * `this.navigate(routeKey)`. У сервиса один экран — реестр моделей.
 */

import { html } from 'lit';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import { PlatformServiceNavigation } from '@platform/lib/components/layout/platform-service-navigation.js';
import '@platform/lib/components/platform-icon.js';

interface LitserveNavItem {
    route: string;
    icon: string;
    label_key: string;
}

const NAV_ITEMS: LitserveNavItem[] = [
    { route: 'models', icon: 'database', label_key: 'sidebar.models' },
];

export class LinnexModelsSidebar extends PlatformServiceNavigation {
    static i18nNamespace = 'litserve';

    private _routeKeySel: SelectController<string | null>;

    constructor() {
        super();
        this._routeKeySel = this.select((s) => s.router.routeKey);
    }

    private _isActive(route: string) {
        const current = this._routeKeySel.value;
        if (!current && route === 'models') {
            return true;
        }
        return current === route;
    }

    private _renderNavItem(item: LitserveNavItem) {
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
            '/static/core/assets/service_logos/frontend_logo.svg',
            this.t('sidebar.title'),
            html`
                <nav>
                    ${NAV_ITEMS.map((item) => this._renderNavItem(item))}
                </nav>
            `,
        );
    }
}

customElements.define('litserve-sidebar', LinnexModelsSidebar);
