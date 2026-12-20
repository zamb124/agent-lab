/**
 * WorktrackerSidebar — навигация сервиса задач.
 */

import { PlatformServiceNavigation } from '@platform/lib/components/layout/platform-service-navigation.js';

const NAV_ITEMS = [
    { route: 'inbox', icon: 'inbox', label_key: 'sidebar.nav.inbox' },
    { route: 'my', icon: 'user', label_key: 'sidebar.nav.my' },
    { route: 'board', icon: 'list-check', label_key: 'sidebar.nav.board' },
    { route: 'queues', icon: 'layers', label_key: 'sidebar.nav.queues' },
];

export class WorktrackerSidebar extends PlatformServiceNavigation {
    static i18nNamespace = 'worktracker';

    private readonly routeKey = this.select(s => s.router.routeKey);
    private readonly counts = this.useOp('worktracker/work_item_counts');

    override render() {
        const current = this.routeKey.value;
        const total = this.counts.state.total_open_count;
        const items = NAV_ITEMS.map(item => item.route === 'inbox' && typeof total === 'number'
            ? { ...item, count: total }
            : item);
        return this.renderServiceSidebar(
            '/static/core/assets/service_logos/worktracker_logo.svg',
            this.t('sidebar.title'),
            this.renderRouteMenu(items, current === 'queue_detail' ? 'queues' : current),
        );
    }
}

customElements.define('worktracker-sidebar', WorktrackerSidebar);
