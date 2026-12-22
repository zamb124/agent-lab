/**
 * Страница API Keys — управление API ключами компании.
 *
 * Источник данных — ресурс 'frontend/api_keys' (createResourceCollection),
 * подключённый через `this.useResource(...)`. Страница не знает про httpRequest,
 * не описывает селекторов, не дёргает CoreEvents и не импортирует объект ресурса.
 * Поле `lastSecret` живёт в том же slice (extraReducer ресурса) и показывается в
 * баннере до явного `dismissSecret()`.
 */
import { formatPlatformCurrencyRub } from '@platform/lib/utils/format-platform-number.js';
import { instantMilliseconds } from '@platform/lib/utils/instant.js';
import { formatPlatformDate, formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import '@platform/lib/components/platform-button.js';
import { responsiveTableStyles } from '@platform/lib/styles/shared/records.styles.js';
import { html, css } from 'lit';
import { consumeMemoryEntry } from '@platform/lib/utils/memory-entry.js';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-empty-state.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';
import { RouterProjectLimitsModal } from '../../modals/router-project-limits-modal.js';
import { FrontendCreateApiKeyModal } from '../../modals/create-api-key-modal.js';
import { FrontendEditApiKeyModal } from '../../modals/edit-api-key-modal.js';
import type { CSSResultGroup, PropertyValues, TemplateResult } from 'lit';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import type { ApiKeyListItem, Money } from '@platform/lib/events/wire/frontend.gen.js';

const PROJECT_PAGE_SIZE = 6;

export class FrontendApiKeysPage extends PlatformPage {
    static override properties = {
        routerOnly: { type: Boolean, attribute: 'router-only' },
        _projectQuery: { state: true },
        _projectCount: { state: true },
    };
    declare _projectQuery: string;
    declare _projectCount: number;
    declare routerOnly: boolean;

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        responsiveTableStyles,
        css`
            :host { display: block; container-type: inline-size; }

            .key-modes {
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(min(100%, 20rem), 1fr));
                gap: var(--space-4);
                margin-block: var(--space-4);
            }
            .key-modes article {
                display: flex; flex-direction: column; align-items: flex-start; gap: var(--space-3);
                padding: var(--space-5);
                background: var(--glass-solid-medium);
                border: 1px solid var(--glass-border-medium);
                border-radius: var(--radius-lg);
            }
            .mode-actions { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-4); }
            .projects { margin-block: var(--space-5); }
            .projects header { display: flex; align-items: center; flex-wrap: wrap; justify-content: space-between; }
            .projects article {
                display: grid;
                grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1.5fr) auto;
                align-items: center; gap: var(--space-3);
                padding-block: var(--space-4); border-bottom: 1px solid var(--glass-border-medium);
                overflow-wrap: anywhere; font-variant-numeric: tabular-nums;
            }
            .projects strong { color: var(--text-primary); }
            .projects small { display: block; color: var(--text-secondary); line-height: 1.6; }
            @container (max-width: 46rem) {
                .projects article { grid-template-columns: 1fr; justify-items: start; }
            }
            .projects h2, .key-modes h2 { color: var(--text-primary); margin: 0; font-size: var(--text-lg); }
            .key-modes p { margin: 0; flex: 1; color: var(--text-secondary); line-height: 1.5; }
            .key-modes a { display: inline-flex; align-items: center; min-height: 44px; color: var(--text-primary); }
            .info-banner {
                display: flex; gap: var(--space-3);
                padding: var(--space-3) var(--space-4);
                background: var(--glass-solid-medium);
                border: 1px solid var(--glass-border-subtle);
                border-left: 3px solid var(--info);
                border-radius: var(--radius-md);
                margin-bottom: var(--space-4);
                color: var(--text-secondary);
                font-size: var(--text-sm);
            }
            .info-banner strong { color: var(--text-primary); margin-right: var(--space-1); }

            .secret-banner {
                display: flex; flex-direction: column; gap: var(--space-2);
                padding: var(--space-4);
                background: color-mix(in srgb, var(--info) 8%, transparent);
                border: 1px solid color-mix(in srgb, var(--info) 40%, transparent);
                border-radius: var(--radius-lg);
                margin-bottom: var(--space-4);
            }
            .secret-banner .head {
                display: flex; align-items: center; justify-content: space-between;
                color: var(--text-primary); font-weight: var(--font-semibold);
            }
            .secret-banner .warning { color: var(--warning); font-size: var(--text-xs); }
            .secret-banner .secret {
                display: flex; align-items: center; gap: var(--space-2);
                padding: var(--space-2) var(--space-3);
                background: var(--glass-solid-strong);
                border: 1px solid var(--glass-border-medium);
                border-radius: var(--radius-md);
                font-family: var(--font-mono); font-size: var(--text-sm);
                color: var(--text-primary);
                word-break: break-all;
            }
            .secret-banner .actions { display: flex; gap: var(--space-2); }

            .records-table td { font-size: var(--text-sm); }
            code { font-family: var(--font-mono); color: var(--text-secondary); }

            platform-empty-state { margin-top: var(--space-4); }

            .router-access { display: grid; gap: var(--space-1); overflow-wrap: anywhere; }
            .router-access summary { cursor: pointer; color: var(--text-primary); padding-block: var(--space-2); }
            .router-access small { color: var(--text-secondary); }
            .scopes-cell { display: flex; flex-wrap: wrap; gap: var(--space-1); }
            .scope-tag {
                padding: 2px 8px;
                background: var(--glass-solid-medium);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-full);
                font-size: var(--text-xs); color: var(--text-secondary);
            }
        `,
    ];

    private readonly _company = this.select(state => state.auth.user?.company_id);

    private readonly _canAdmin = this.select(state => state.auth.user?.canAdmin === true);
    private _loadedCompany: string | null = null;

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        const company = this.routerOnly && this._canAdmin.value ? this._company.value : null;
        if (company && company !== this._loadedCompany) {
            this._projectQuery = '';
            this._projectCount = PROJECT_PAGE_SIZE;
            this._projects.load();
        }
        this._loadedCompany = company ?? null;
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        if (!this.routerOnly && this._company.value && consumeMemoryEntry()) this.openModal(FrontendCreateApiKeyModal, { preset: 'memory' });
    }

    constructor() {
        super();
        this._projectQuery = '';
        this._projectCount = PROJECT_PAGE_SIZE;
        this._keys = this.useResource('frontend/api_keys', { autoload: true });
    }
    private readonly _projects = this.useResource('frontend/router_project_limits');
    private _keys: ControllerFor<'frontend/api_keys'>;


    _create() {
        this.openModal(FrontendCreateApiKeyModal);
    }

    _rename(key: ApiKeyListItem) {
        this.openModal(FrontendEditApiKeyModal, { item: key });
    }

    async _revoke(key: ApiKeyListItem) {
        const keyName = typeof key.name === 'string' ? key.name : '';
        const ok = await platformConfirm(
            this.t('api_keys_page.confirm_revoke', { name: keyName }),
            {
                title: this.t('api_keys_page.revoke_title'),
                variant: 'danger',
                confirmText: this.t('api_keys_page.revoke'),
                cancelText: this.t('api_key_modal.cancel'),
                confirmVariant: 'danger',
            },
        );
        if (!ok) return;
        if (await this._keys.removeAndWait(key.key_id) && this.routerOnly && key.router_policy) this._projects.load();
    }

    _copySecret(secret: string) {
        this.copyToClipboard(secret, {
            success_i18n_key: 'api_key_modal.toast_key_copied',
            error_i18n_key: 'api_key_modal.err_copy_failed',
        });
    }

    _dismissSecret() {
        this._keys.dismissSecret(null);
    }

    _renderInfoBanner() {
        return html`
            <div class="info-banner">
                <span><strong>${this.t('api_keys_page.info_lead')}</strong>${this.t('api_keys_page.info_body')}</span>
            </div>
        `;
    }

    _renderSecretBanner(lastSecret: ControllerFor<'frontend/api_keys'>['state']['lastSecret']) {
        if (!lastSecret || !lastSecret.secret) return '';
        return html`
            <div class="secret-banner">
                <div class="head">
                    <span>${this.t('api_key_modal.success_title')}</span>
                    <button class="btn btn-ghost" aria-label=${this.t('api_keys_page.hide')}
                        @click=${this._dismissSecret}>×</button>
                </div>
                <div class="warning">
                    <strong>${this.t('api_keys_page.info_lead')}</strong>
                    ${this.t('api_keys_page.info_body')}
                </div>
                <div class="secret">
                    <code>${lastSecret.secret}</code>
                </div>
                <div class="actions">
                    <button class="btn btn-primary" @click=${() => this._copySecret(lastSecret.secret)}>
                        ${this.t('api_keys_page.copy_title')}
                    </button>
                </div>
            </div>
        `;
    }

    _renderEmpty() {
        return html`
            <platform-empty-state
                icon="key"
                title=${this.t('api_keys_page.empty_title')}
                hint=${this.t(this.routerOnly ? 'router_console.empty' : 'api_keys_page.empty_description')}
            ></platform-empty-state>
        `;
    }

    private _amount(value: Money) {
        return formatPlatformCurrencyRub(Number(value), this.platformLocale, { maximumFractionDigits: 12 });
    }

    private _budget({ router_policy: policy, router_budget: budget }: ApiKeyListItem) {
        if (policy?.billing_mode !== 'managed') return '';
        return html`
            <small>${policy.daily_limit_rub == null ? this.t('api_key_modal.limit_placeholder')
                : this.t('api_keys_page.daily') + ' · ' + this._amount(policy.daily_limit_rub)}</small>
            ${budget ? html`
                ${budget.remaining_rub == null ? '' : html`<strong>
                    ${this.t('api_keys_page.remaining')} · ${this._amount(budget.remaining_rub)}
                </strong>`}
                <small>${this.t('api_keys_page.charged')} · ${this._amount(budget.charged_rub)}</small>
                <small>${this.t('api_keys_page.held')} · ${this._amount(budget.held_rub)}</small>
                <small>${this.t('api_keys_page.reset')} · ${formatPlatformDateTime(budget.resets_at, this.platformLocale)}</small>
            ` : ''}
        `;
    }

    _renderRow(k: ApiKeyListItem) {
        const policy = k.router_policy;
        return html`
            <tr>
                <td data-label=${this.t('api_keys_page.col_name')}>${k.name}</td>
                <td data-label=${this.t('api_keys_page.col_key')}><code>${k.key_prefix || k.key_id}</code></td>
                <td data-label=${this.t('api_keys_page.col_scopes')}>
                    ${policy ? html`<div class="router-access">
                        <strong>${this.t('api_key_modal.' + policy.billing_mode)} · ${policy.project_id}</strong>
                        <small>${this.t(instantMilliseconds(policy.expires_at) > Date.now()
                            ? 'api_key_modal.expires' : 'api_key_modal.expired')}
                            ${formatPlatformDateTime(policy.expires_at, this.platformLocale)}</small>
                        ${this._budget(k)}
                        <details>
                            <summary>${this.t('api_keys_page.access')} (${policy.models.length} / ${policy.methods.length})</summary>
                            <div>${policy.methods.join(', ')}</div>
                            <div>${policy.models.join(', ')}</div>
                        </details>
                    </div>` : html`<div class="scopes-cell">
                        ${k.scopes.map(s => html`<span class="scope-tag">${s}</span>`)}
                    </div>`}
                </td>
                <td data-label=${this.t('api_keys_page.col_created')}>${formatPlatformDate(k.created_at, this.platformLocale)}</td>
                <td class="record-controls">
                    <div class="record-actions">
                        <button class="btn btn-ghost" @click=${() => this._rename(k)}>
                            ${this.t('api_keys_page.edit_title')}
                        </button>
                        <button class="btn btn-ghost btn-danger" @click=${() => this._revoke(k)}>
                            ${this.t('api_keys_page.revoke')}
                        </button>
                    </div>
                </td>
            </tr>
        `;
    }

    private _routerHeader() {
        return html`
            <page-header title=${this.t('routes.product-ai-router')} subtitle=${this.t('router_console.subtitle')}></page-header>
            <div class="key-modes">
                ${(['byok', 'managed'] as const).map(preset => html`
                    <article>
                        <h2>${this.t('router_console.' + preset)}</h2>
                        <p>${this.t('api_key_modal.' + preset + '_hint')}</p>
                        <div class="mode-actions">
                            <platform-button variant=${preset === 'byok' ? 'primary' : 'secondary'}
                                data-mode=${preset} @click=${() => this.openModal(FrontendCreateApiKeyModal, { preset })}>
                                ${this.t('router_console.create_' + preset)}
                            </platform-button>
                            <a href=${preset === 'byok' ? '/settings?tab=ai_providers' : '/billing'}>
                                ${this.t(preset === 'byok' ? 'settings_page.tab_ai_providers' : 'console_sidebar.billing')}
                            </a>
                        </div>
                    </article>
                `)}
            </div>
        `;
    }

    private _projectList() {
        const { items, loading, refreshing, error } = this._projects;
        const busy = loading || refreshing;
        const query = items.length > PROJECT_PAGE_SIZE ? this._projectQuery.trim().toLowerCase() : '';
        const matches = query ? items.filter(item => item.project_id.toLowerCase().includes(query)) : items;
        if (!items.length && !error && !loading) return '';
        return html`<section class="projects" aria-busy=${busy}>
            <header>
                <h2>${this.t('router_limits.heading')}</h2>
                <platform-button density="compact" variant="secondary" .disabled=${busy}
                    @click=${() => { this._projects.load(); this._keys.load(); }}>
                    ${this.t('router_limits.refresh')}
                </platform-button>
            </header>
            ${items.length > PROJECT_PAGE_SIZE && !error ? html`
                <platform-field type="string" mode="edit" data-field="project-search"
                    .label=${this.t('router_limits.search')} .value=${this._projectQuery}
                    @change=${(event: CustomEvent<{value: string}>) => {
                        this._projectQuery = event.detail.value;
                        this._projectCount = PROJECT_PAGE_SIZE;
                    }}></platform-field>
                ${matches.length ? '' : html`<p role="status">${this.t('router_limits.no_match')}</p>`}
            ` : ''}
            ${error ? html`<p role="alert">${this.t('router_limits.load_failed')}</p>` : matches.slice(0, this._projectCount).map(item => html`
                <article data-project=${item.project_id}>
                    <div>
                        <strong>${item.project_id}</strong>
                        <small>${this.t('api_keys_page.reset')} · ${formatPlatformDateTime(item.managed.resets_at, this.platformLocale)}</small>
                    </div>
                    <div>
                        <strong>${this.t('router_console.byok')}</strong>
                        <small>${this.t('router_limits.admitted')} · ${item.byok_admissions}</small>
                        <small>${item.byok_remaining === null ? this.t('router_limits.unlimited')
                            : this.t('router_limits.remaining') + ' · ' + item.byok_remaining + ' / ' + item.byok_daily_requests}</small>
                    </div>
                    <div>
                        <strong>${this.t('router_console.managed')}</strong>
                        <small>${this.t('api_keys_page.charged')} · ${this._amount(item.managed.charged_rub)}
                            · ${this.t('api_keys_page.held')} · ${this._amount(item.managed.held_rub)}</small>
                        <small>${item.managed.remaining_rub === null || item.managed_daily_limit_rub === null
                            ? this.t('router_limits.unlimited')
                            : this.t('router_limits.remaining') + ' · ' + this._amount(item.managed.remaining_rub)
                                + ' / ' + this._amount(item.managed_daily_limit_rub)}</small>
                    </div>
                    <platform-button density="compact" variant="secondary" .disabled=${busy}
                        @click=${() => this.openModal(RouterProjectLimitsModal, { item })}>
                        ${this.t('router_limits.edit')}
                    </platform-button>
                </article>`)}
            ${!error && matches.length > this._projectCount ? html`
                <platform-button variant="secondary" data-action="more-projects"
                    @click=${() => { this._projectCount += PROJECT_PAGE_SIZE; }}>
                    ${this.t('router_limits.more')} · ${this._projectCount} / ${matches.length}
                </platform-button>
            ` : ''}
        </section>`;
    }

    override render(): TemplateResult {
        if (this.routerOnly && !this._canAdmin.value) {
            return html`
                <page-header title=${this.t('routes.product-ai-router')}></page-header>
                <platform-empty-state icon="lock" title=${this.t('access_page.forbidden_title')}
                    hint=${this.t('router_limits.admin')}></platform-empty-state>
            `;
        }
        const list = this.routerOnly ? this._keys.items.filter(item => item.router_policy) : this._keys.items;
        const loading = this._keys.loading;
        const lastSecret = this._keys.state.lastSecret;
        return html`
            ${this.routerOnly ? this._routerHeader() : html`<page-header
                title=${this.t('api_keys_page.title')}
                subtitle=${this.t('api_keys_page.subtitle')}
            >
                <platform-button slot="actions" icon="plus"
                    aria-label=${this.t('api_keys_page.create')}
                    variant="primary" @click=${this._create}></platform-button>
            </page-header>`}
            ${lastSecret && list.some(item => item.key_id === lastSecret.key_id)
                ? this._renderSecretBanner(lastSecret) : this._renderInfoBanner()}
            ${this.routerOnly ? this._projectList() : ''}
            ${loading && list.length === 0
                ? html`<platform-empty-state loading></platform-empty-state>`
                : list.length === 0
                    ? this._renderEmpty()
                    : html`
                        <table class="records-table">
                            <thead><tr>
                                <th>${this.t('api_keys_page.col_name')}</th>
                                <th>${this.t('api_keys_page.col_key')}</th>
                                <th>${this.t('api_keys_page.col_scopes')}</th>
                                <th>${this.t('api_keys_page.col_created')}</th>
                                <th></th>
                            </tr></thead>
                            <tbody>
                                ${list.map((k) => this._renderRow(k))}
                            </tbody>
                        </table>
                    `
            }
        `;
    }
}

customElements.define('frontend-api-keys-page', FrontendApiKeysPage);
