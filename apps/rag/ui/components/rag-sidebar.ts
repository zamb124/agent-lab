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
import type { OpController } from '@platform/lib/base/use-resource.js';
import './rag-provider-status.js';

const NAV_ITEMS = [
    { route: 'namespaces', icon: 'folder',   label_key: 'sidebar.menu_namespaces' },
    { route: 'search',     icon: 'eye',      label_key: 'sidebar.menu_search' },
    { route: 'settings',   icon: 'settings', label_key: 'sidebar.menu_settings' },
];

export class RagSidebar extends PlatformServiceNavigation {
    static i18nNamespace = 'rag';

    private readonly routeKey = this.select(s => s.router.routeKey);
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
        this._providers = this.useOp('rag/providers');
    }

    override connectedCallback() {
        super.connectedCallback();
        if (!this._providers.lastResult && !this._providers.busy) {
            this._providers.run({});
        }
    }

    override render() {
        const current = this.routeKey.value;
        return this.renderServiceSidebar(
            '/static/core/assets/service_logos/rag_logo.svg',
            this.t('sidebar.title'),
            html`
                ${this.renderRouteMenu(NAV_ITEMS, current === 'namespace_detail' ? 'namespaces' : current)}
                <div class="provider-section" data-hide-collapsed>
                    <rag-provider-status></rag-provider-status>
                </div>
            `,
        );
    }
}

customElements.define('rag-sidebar', RagSidebar);
