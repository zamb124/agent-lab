/**
 * Страница API Keys — управление API ключами компании.
 *
 * Источник данных — ресурс 'frontend/api_keys' (createResourceCollection),
 * подключённый через `this.useResource(...)`. Страница не знает про httpRequest,
 * не описывает селекторов, не дёргает CoreEvents и не импортирует объект ресурса.
 * Поле `lastSecret` живёт в том же slice (extraReducer ресурса) и показывается в
 * баннере до явного `dismissSecret()`.
 */
import { formatPlatformDate } from '@platform/lib/utils/format-platform-date.js';
import '@platform/lib/components/platform-button.js';
import { responsiveTableStyles } from '@platform/lib/styles/shared/records.styles.js';
import { html, css } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-empty-state.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';
import { FrontendCreateApiKeyModal } from '../../modals/create-api-key-modal.js';
import { FrontendEditApiKeyModal } from '../../modals/edit-api-key-modal.js';
import type {CSSResultGroup, TemplateResult} from 'lit';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import type { ApiKeyListItem } from '../../events/api-keys.types.js';

export class FrontendApiKeysPage extends PlatformPage {
    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        responsiveTableStyles,
        css`
            :host { display: block; container-type: inline-size; }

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

    constructor() {
        super();
        this._keys = this.useResource('frontend/api_keys', { autoload: true });
    }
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
        this._keys.remove(typeof key.key_id === 'string' ? key.key_id : '');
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

    _renderSecretBanner(lastSecret: any) {
        if (!lastSecret || !lastSecret.secret) return '';
        return html`
            <div class="secret-banner">
                <div class="head">
                    <span>${this.t('api_key_modal.success_title')}</span>
                    <button class="btn btn-ghost" @click=${this._dismissSecret}>×</button>
                </div>
                <div class="warning">
                    <strong>${this.t('api_key_modal.warning_lead')}</strong>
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
                hint=${this.t('api_keys_page.empty_description')}
            ></platform-empty-state>
        `;
    }

    _renderRow(k: ApiKeyListItem) {
        return html`
            <tr>
                <td data-label=${this.t('api_keys_page.col_name')}>${k.name}</td>
                <td data-label=${this.t('api_keys_page.col_key')}><code>${k.key_prefix || k.key_id}</code></td>
                <td data-label=${this.t('api_keys_page.col_scopes')}>
                    <div class="scopes-cell">
                        ${(Array.isArray(k.scopes) ? k.scopes : []).map((s: string) => html`<span class="scope-tag">${s}</span>`)}
                    </div>
                </td>
                <td data-label=${this.t('api_keys_page.col_created')}>${typeof k.created_at === 'string' || typeof k.created_at === 'number' ? formatPlatformDate(k.created_at, this.platformLocale) : ''}</td>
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

    override render(): TemplateResult {
        const list = this._keys.items;
        const loading = this._keys.loading;
        const lastSecret = this._keys.state.lastSecret;
        return html`
            <page-header
                title=${this.t('api_keys_page.title')}
                subtitle=${this.t('api_keys_page.subtitle')}
            >
                <platform-button slot="actions" icon="plus"
                    aria-label=${this.t('api_keys_page.create')}
                    variant="primary" @click=${this._create}></platform-button>
            </page-header>
            ${this._renderInfoBanner()}
            ${this._renderSecretBanner(lastSecret)}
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
