/**
 * RagSidebar — навигация сервиса RAG.
 *
 * Active route подсвечивается по `state.router.routeKey`. Переходы — через
 * `this.navigate(routeKey)`. Триггерит первичную загрузку списка провайдеров
 * (`useResource('rag/providers')`) при монтировании; использует фабричный
 * `rag-provider-status` для отображения активного провайдера.
 */

import { html, css } from 'lit';
import { PlatformServiceNavigation } from '@platform/lib/components/layout/platform-service-navigation.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { OpController } from '@platform/lib/base/use-resource.js';
import '@platform/lib/components/platform-icon.js';
import './rag-provider-status.js';

const NAV_ITEMS = [
    { route: 'namespaces', icon: 'folder',   label_key: 'sidebar.menu_namespaces' },
    { route: 'search',     icon: 'eye',      label_key: 'sidebar.menu_search' },
    { route: 'settings',   icon: 'settings', label_key: 'sidebar.menu_settings' },
];

const NAMESPACE_DETAIL_PARENT = 'namespaces';

export class RagSidebar extends PlatformServiceNavigation {
    static i18nNamespace = 'rag';

    private _routeKeySel: SelectController<string | null>;
    private _providers: OpController;

    static override styles = [
        PlatformServiceNavigation.styles,
        css`
            .provider-section {
                margin-top: auto;
                padding-top: var(--space-4);
                border-top: 1px solid var(--glass-border-subtle);
            }
            platform-service-sidebar[collapsed] .provider-section { display: none; }
        `,
    ];

    constructor() {
        super();
        this._routeKeySel = this.select((s) => s.router.routeKey);
        this._providers = this.useOp('rag/providers');
    }

    override connectedCallback() {
        super.connectedCallback();
        if (!this._providers.lastResult && !this._providers.busy) {
            this._providers.run({});
        }
    }

    private _isActive(route: string) {
        const current = this._routeKeySel.value;
        if (route === NAMESPACE_DETAIL_PARENT) {
            return current === 'namespaces' || current === 'namespace_detail';
        }
        return current === route;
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
            '/static/core/assets/service_logos/rag_logo.svg',
            this.t('sidebar.title'),
            html`
                <nav>
                    ${NAV_ITEMS.map((item) => this._renderNavItem(item))}
                </nav>

                <div class="provider-section" data-hide-collapsed>
                    <rag-provider-status></rag-provider-status>
                </div>
            `,
        );
    }
}

customElements.define('rag-sidebar', RagSidebar);
