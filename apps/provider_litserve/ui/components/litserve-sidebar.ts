/**
 * LinnexLocalModelsSidebar — навигация реестра системных моделей Linnex.
 *
 * Активный маршрут берётся из `state.router.routeKey`. Переходы — через
 * `this.navigate(routeKey)`. У сервиса один экран — реестр моделей.
 */

import { PlatformServiceNavigation } from '@platform/lib/components/layout/platform-service-navigation.js';

const NAV_ITEMS = [
    { route: 'models', icon: 'database', label_key: 'sidebar.models' },
];

export class LinnexLocalModelsSidebar extends PlatformServiceNavigation {
    static i18nNamespace = 'litserve';

    private readonly routeKey = this.select(s => s.router.routeKey);

    override render() {
        return this.renderServiceSidebar(
            '/static/core/assets/service_logos/frontend_logo.svg',
            this.t('sidebar.title'),
            this.renderRouteMenu(NAV_ITEMS, this.routeKey.value || 'models'),
        );
    }
}

customElements.define('litserve-sidebar', LinnexLocalModelsSidebar);
