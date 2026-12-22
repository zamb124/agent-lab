/**
 * NetworkleNamespacesPage — страница со всеми namespace компании.
 *
 * Маршрут: `/networkle/namespaces` (parent: `settings`).
 *
 * Источники данных:
 *   - useResource('networkle/namespaces', { autoload: true }) — список namespace.
 *
 * UI: page-header + кнопка «Создать пространство» → modal `networkle.namespace`
 * (mode='create'); сетка пространств:
 *   - «Настройки» → navigate('namespace', { itemId: name }) — отдельная страница
 *     `namespace-detail-page` с полным редактированием namespace и его типов.
 *   - выбор карточки → setPlatformNamespaceSelection + navigate('notes').
 */

import { createMemoryBank } from '../_helpers/namespace-name.js';
import '@platform/lib/components/platform-button.js';
import { html, css, nothing } from 'lit';
import { consumeMemoryEntry } from '@platform/lib/utils/memory-entry.js';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { requireNamespaceName, setPlatformNamespaceSelection } from '@platform/lib/utils/platform-namespace.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-empty-state.js';
import { pickerGridStyles } from '@platform/lib/components/platform-picker-card.js';
import type {
    CSSResultGroup,
    PropertyValues,
    TemplateResult,
} from 'lit';
import type {
    ResourceController,
} from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { AuthUser } from '@platform/lib/events/reducers/auth.js';

const NAMESPACES_NAME = 'networkle/namespaces';

const NETWORKLE_INTEGRATION_ICON_BASE = '/networkle/ui/static/assets/integrations';

/** URL круглой иконки провайдера; файл обязателен: assets/integrations/{provider_id}.svg */
function networkleIntegrationIconHref(providerId: unknown): string {
    if (typeof providerId !== 'string' || providerId.length === 0) {
        throw new Error('networkleIntegrationIconHref: providerId required');
    }
    return `${NETWORKLE_INTEGRATION_ICON_BASE}/${encodeURIComponent(providerId)}.svg`;
}

export class NetworkleNamespacesPage extends PlatformPage {
    static i18nNamespace = 'networkle';

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        pickerGridStyles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                width: 100%;
                height: 100%;
                min-height: 0;
                overflow: hidden;
            }


            .body {
                flex: 1;
                min-height: 0;
                padding: 0;
                overflow-y: auto;
            }

            platform-empty-state { margin-top: var(--space-8); }

            .card-integrations {
                display: flex;
                flex-wrap: wrap;
                justify-content: flex-start;
                gap: 6px;
                flex-shrink: 0;
            }
            .integration-icon-wrap {
                width: 32px;
                height: 32px;
                border-radius: 50%;
                overflow: hidden;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                background: var(--glass-solid-strong);
                border: 1px solid var(--glass-border-medium);
            }
            .integration-icon {
                width: 70%;
                height: 70%;
                object-fit: contain;
                display: block;
            }
        `,
    ];

    private _namespaces: ResourceController;
    private _authSel: SelectController<AuthUser | null>;

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        if (this._authSel.value?.company_id && consumeMemoryEntry()) this.openModal('networkle.namespace', createMemoryBank);
    }

    constructor() {
        super();
        this._namespaces = this.useResource(NAMESPACES_NAME, { autoload: true });
        this._authSel = this.select((s) => s.auth.user);
    }

    _onCreate() {
        this.openModal('networkle.namespace', { mode: 'create' });
    }

    _onEdit(name: string) {
        this.navigate('namespace', { itemId: name });
    }

    _onOpenNamespace(name: string) {
        const user = this._authSel.value;
        if (!user || typeof user.company_id !== 'string') {
            throw new Error('NetworkleNamespacesPage._onOpenNamespace: company_id required');
        }
        setPlatformNamespaceSelection(user.company_id, name);
        this.navigate('notes');
    }

    _connectedIntegrationBadges(ns: Record<string, unknown>) {
        const raw = ns.integration_badges;
        if (!Array.isArray(raw)) {
            throw new Error('NetworkleNamespacesPage: integration_badges required');
        }
        return raw.filter(
            (b) =>
                b
                && b.connected === true
                && typeof b.provider_id === 'string'
                && b.provider_id.length > 0,
        );
    }

    override render(): TemplateResult {
        const items = this._namespaces.items;
        const loading = this._namespaces.loading && items.length === 0;
        return html`
            <page-header
                title=${this.t('namespaces_page.title')}
                subtitle=${this.t('namespaces_page.subtitle')}
            >
                <platform-button slot="actions" icon="book-open" aria-label=${this.t('routes.memory')}
                    variant="secondary" @click=${() => this.navigate('memory')}>
                    ${this.t('routes.memory')}
                </platform-button>
                <platform-button slot="actions" icon="plus"
                    aria-label=${this.t('namespaces_page.action_create')}
                    variant="primary" @click=${() => this._onCreate()}></platform-button>
            </page-header>
            <div class="body">
                ${loading
                    ? html`<platform-empty-state loading></platform-empty-state>`
                    : items.length === 0
                        ? html`<platform-empty-state
                            icon="folder"
                            title=${this.t('namespaces_page.empty_message')}
                        ></platform-empty-state>`
                        : html`
                            <div class="picker-grid picker-grid--rows">
                                ${items.map((ns) => this._renderCard(ns))}
                            </div>
                        `}
            </div>
        `;
    }

    _renderCard(ns: Record<string, unknown>): TemplateResult {
        const description = typeof ns.description === 'string' && ns.description.length > 0
            ? ns.description
            : '';
        const badges = this._connectedIntegrationBadges(ns);
        const nsName = requireNamespaceName(ns.name);
        return html`
            <platform-picker-card row icon="folder" .title=${nsName}
                .subtitle=${description || this.t('namespaces_page.empty_description')}
                aria-label=${`${this.t('namespaces_page.action_open')} ${nsName}`}
                @select=${() => this._onOpenNamespace(nsName)}>
                <platform-button slot="action" icon-only icon="settings" variant="ghost"
                    aria-label=${`${this.t('namespaces_page.action_settings')} · ${nsName}`}
                    @click=${() => this._onEdit(nsName)}></platform-button>
                ${badges.length > 0
                    ? html`
                        <div
                            class="card-integrations"
                            aria-label=${this.t('namespaces_page.integrations_connected')}
                        >
                            ${badges.map(
                                (b) => html`
                                    <span class="integration-icon-wrap" title=${b.provider_id}>
                                        <img
                                            class="integration-icon"
                                            src=${networkleIntegrationIconHref(b.provider_id)}
                                            alt=""
                                            loading="lazy"
                                            decoding="async"
                                        />
                                    </span>
                                `,
                            )}
                        </div>
                    `
                    : nothing}
            </platform-picker-card>
        `;
    }
}

customElements.define('networkle-namespaces-page', NetworkleNamespacesPage);
