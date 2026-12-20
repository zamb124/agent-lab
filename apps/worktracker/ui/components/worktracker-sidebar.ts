/**
 * WorktrackerSidebar — навигация сервиса задач.
 */

import { html, css } from 'lit';
import { PlatformServiceNavigation } from '@platform/lib/components/layout/platform-service-navigation.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { OpController } from '@platform/lib/base/use-resource.js';
import '@platform/lib/components/platform-icon.js';

const NAV_ITEMS = [
    { route: 'inbox', icon: 'inbox', label_key: 'sidebar.nav.inbox' },
    { route: 'my', icon: 'user', label_key: 'sidebar.nav.my' },
    { route: 'board', icon: 'list-check', label_key: 'sidebar.nav.board' },
    { route: 'queues', icon: 'layers', label_key: 'sidebar.nav.queues' },
];

export class WorktrackerSidebar extends PlatformServiceNavigation {
    static i18nNamespace = 'worktracker';

    static override styles = [
        PlatformServiceNavigation.styles,
        css`
            .nav-badge {
                margin-left: auto;
                min-width: 18px;
                height: 18px;
                padding: 0 5px;
                border-radius: var(--radius-full);
                background: var(--accent);
                color: var(--text-on-accent);
                font-size: 11px;
                font-weight: var(--font-semibold);
                display: inline-flex;
                align-items: center;
                justify-content: center;
            }
            platform-service-sidebar[collapsed] .nav-badge { display: none; }
        `,
    ];
    private _routeKeySel: SelectController<unknown>;
    private _countsOp: OpController;

    constructor() {
        super();
        this._routeKeySel = this.select((s) => s.router.routeKey);
        this._countsOp = this.useOp('worktracker/work_item_counts');
    }

    private _isActive(route: string) {
        const current = this._routeKeySel.value;
        if (route === 'queues') {
            return current === 'queues' || current === 'queue_detail';
        }
        return current === route;
    }

    private _renderNavItem(item: { route: string; icon: string; label_key: string }) {
        let badge = null;
        if (item.route === 'inbox') {
            const total = this._countsOp.state.total_open_count;
            if (typeof total === 'number' && total > 0) {
                badge = html`<span class="nav-badge">${total > 99 ? '99+' : total}</span>`;
            }
        }
        return html`
            <button
                class="nav-item ${this._isActive(item.route) ? 'active' : ''}"
                @click=${() => this.navigate(item.route, {})}
            >
                <platform-icon name=${item.icon} size="18"></platform-icon>
                <span class="nav-label">${this.t(item.label_key)}</span>
                ${badge}
            </button>
        `;
    }

    override render() {
        return this.renderServiceSidebar(
            '/static/core/assets/service_logos/worktracker_logo.svg',
            this.t('sidebar.title'),
            html`
                <nav>
                    ${NAV_ITEMS.map((item) => this._renderNavItem(item))}
                </nav>
            `,
        );
    }
}

customElements.define('worktracker-sidebar', WorktrackerSidebar);
