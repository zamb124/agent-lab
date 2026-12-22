/**
 * LinnexLocalModelsPage — реестр системных моделей Linnex.
 *
 * Использует фабрику `linnex_local_models/models` (createResourceCollection)
 * и операцию `linnex_local_models/model_retry` (createAsyncOp). Доступ к
 * фабрикам — только через helpers `PlatformPage`.
 */

import { html, css, nothing } from 'lit';
import { repeat } from 'lit/directives/repeat.js';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import type { OpController, ResourceController } from '@platform/lib/base/use-resource.js';
import type { ResourceItem } from '@platform/lib/events/factories/resource-collection.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';
import '@platform/lib/components/platform-button.js';
import { formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';

import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/fields/platform-field.js';
import { renderEmptyCollection } from '@platform/lib/components/platform-empty-state.js';

const KIND_ENUM_VALUES = ['embedding', 'rerank'];

export class LinnexLocalModelsPage extends PlatformPage {
    static i18nNamespace = 'litserve';

    static override styles = [
        PlatformPage.styles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                min-height: 0;
                flex: 1;
            }
            page-header {
                margin: var(--island-page-inset) var(--island-page-inset) 0;
            }
            .page-body {
                display: flex;
                flex-direction: column;
                gap: var(--space-5);
                box-sizing: border-box;
                padding: var(--island-page-inset);
                flex: 1;
                min-height: 0;
            }
            .add-card, .model-card {
                background: var(--glass-solid-medium);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-xl);
                box-shadow: var(--glass-shadow-subtle);
                padding: var(--space-4);
            }
            .add-card {
                display: grid;
                grid-template-columns: 160px minmax(0, 1fr) minmax(0, 1fr) auto;
                gap: var(--space-3);
                align-items: end;
            }
            @media (prefers-reduced-motion: no-preference) {
                .add-card { animation: platformMotionEnterUp var(--motion-duration-enter) var(--motion-ease-decelerate); }
            }
            .models-grid {
                display: grid;
                grid-template-columns: repeat(auto-fill, minmax(min(100%, 320px), 1fr));
                gap: var(--space-3);
            }
            .model-card {
                min-width: 0;
                overflow-wrap: anywhere;
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
            }
            .model-header {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
            }
            .badge {
                flex-shrink: 0;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                border-radius: var(--radius-full);
                padding: 0 var(--space-3);
                height: 26px;
                font-size: var(--text-xs);
                font-weight: var(--font-semibold);
                border: 1px solid var(--border-subtle);
                color: var(--text-primary);
                background: var(--glass-solid-subtle);
            }
            .status-ready { border-color: var(--success); color: var(--success); }
            .status-failed { border-color: var(--error); color: var(--error); }
            .status-downloading,
            .status-pending { border-color: var(--warning); color: var(--warning); }
            .status-deleted { border-color: var(--text-tertiary); color: var(--text-tertiary); }
            .model-title {
                margin: 0;
                font-size: var(--text-base);
                color: var(--text-primary);
            }
            .meta-row { display: flex; flex-direction: column; gap: var(--space-1); }
            .meta-label {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                text-transform: uppercase;
                letter-spacing: var(--tracking-wide);
            }
            .meta-value {
                margin: 0;
                font-size: var(--text-sm);
                color: var(--text-primary);
            }
            .error-text {
                margin: 0;
                font-size: var(--text-sm);
                color: var(--error);
                white-space: pre-wrap;
            }
            .model-footer {
                margin-top: auto;
                display: flex;
                align-items: center;
                gap: var(--space-1);
            }
            .model-footer .meta-row { margin-inline-end: auto; }
            platform-empty-state { margin-top: var(--space-6); }
            @media (max-width: 900px) {
                .add-card { grid-template-columns: 1fr; }
                .add-card, .model-card { padding: var(--space-3); }
                .page-body { gap: var(--space-3); }
            }
        `,
    ];

    declare _kind: string;
    declare _hfModelId: string;
    declare _apiModelId: string;
    private _models: ResourceController;
    private _retry: OpController;
    private _locale: SelectController<string>;

    declare private _adding: boolean;

    static override properties = {
        _adding: { state: true },
        _kind: { state: true },
        _hfModelId: { state: true },
        _apiModelId: { state: true },
    };

    constructor() {
        super();
        this._adding = false;
        this._kind = 'embedding';
        this._hfModelId = '';
        this._apiModelId = '';
        this._models = this.useResource('linnex_local_models/models', { autoload: true });
        this._retry = this.useOp('linnex_local_models/model_retry');
        this._locale = this.select((state) => {
            const locale = state.i18n.locale;
            if (typeof locale !== 'string' || locale.length === 0) {
                throw new Error('linnex-local-models-page: i18n.locale is required');
            }
            return locale;
        });
    }

    private _kindEnumConfig(): { values: { value: string; label: string }[] } {
        return {
            values: KIND_ENUM_VALUES.map((k) => ({
                value: k,
                label: this.t(`models.kind_${k}`),
            })),
        };
    }

    private _onKindChange(event: CustomEvent<{ value?: unknown }>) {
        const v = event.detail && typeof event.detail.value === 'string' ? event.detail.value : '';
        if (!(KIND_ENUM_VALUES as readonly string[]).includes(v)) {
            throw new Error(`LinnexLocalModelsPage._onKindChange: invalid kind "${v}"`);
        }
        this._kind = v;
    }

    private _onHfModelChange(event: CustomEvent<{ value?: unknown }>) {
        const v = event.detail && typeof event.detail.value === 'string' ? event.detail.value : '';
        this._hfModelId = v;
    }

    private _onApiModelChange(event: CustomEvent<{ value?: unknown }>) {
        const v = event.detail && typeof event.detail.value === 'string' ? event.detail.value : '';
        this._apiModelId = v;
    }

    private _addModel() {
        const hfModelId = this._hfModelId.trim();
        const apiModelId = this._apiModelId.trim();
        if (!hfModelId) {
            throw new Error('hf_model_id is required');
        }
        if (!apiModelId) {
            throw new Error('api_model_id is required');
        }
        this._models.create({
            kind: this._kind,
            hf_model_id: hfModelId,
            api_model_id: apiModelId,
        });
        this._hfModelId = '';
        this._apiModelId = '';
        this._adding = false;
    }

    private async _deleteModel(id: string, name: string) {
        const confirmed = await platformConfirm(this.t('models.delete_confirm', { name }), {
            title: this.t('models.delete'),
            variant: 'danger',
            confirmVariant: 'danger',
            confirmText: this.t('models.delete'),
            cancelText: this.t('cancel', {}, 'common'),
        });
        if (confirmed === true) this._models.remove(id);
    }

    private _renderModelCard(item: ResourceItem) {
        const id = String(item.model_id);
        const name = String(item.api_model_id || id);
        return html`
            <article class="model-card">
                <div class="model-header">
                    <h3 class="model-title">${name}</h3>
                    <span class="badge status-${item.status}">${item.status}</span>
                </div>

                <div class="meta-row">
                    <span class="meta-label">${this.t('models.kind')}</span>
                    <p class="meta-value">${item.kind}</p>
                </div>

                <div class="meta-row">
                    <span class="meta-label">${this.t('models.hf_model')}</span>
                    <p class="meta-value">${item.hf_model_id}</p>
                </div>

                ${item.error
                    ? html`
                          <div class="meta-row">
                              <span class="meta-label">${this.t('models.error')}</span>
                              <p class="error-text">${item.error}</p>
                          </div>
                      `
                    : ''}

                <div class="model-footer">
                    <div class="meta-row">
                        <span class="meta-label">${this.t('models.updated_at')}</span>
                        <p class="meta-value">${formatPlatformDateTime(item.updated_at, this._locale.value)}</p>
                    </div>
                    <platform-button icon-only variant="ghost" icon="refresh"
                        aria-label=${this.t('models.retry') + ' · ' + name}
                        @click=${() => this._retry.run({ model_id: id })}></platform-button>
                    <platform-button icon-only variant="ghost" danger icon="trash"
                        aria-label=${this.t('models.delete') + ' · ' + name}
                        @click=${() => this._deleteModel(id, name)}></platform-button>
                </div>
            </article>
        `;
    }

    override render() {
        const items = this._models.items;
        const showForm = this._adding || (items.length === 0 && !this._models.loading && this._models.error === null);
        return html`
            <page-header
                title=${this.t('models.title')}
                subtitle=${this.t('models.subtitle')}
            >
                ${items.length ? html`
                    <platform-button slot="actions" icon=${this._adding ? 'close' : 'plus'}
                        aria-label=${this._adding ? this.t('close', {}, 'common') : this.t('models.add')}
                        aria-expanded=${String(this._adding)}
                        @click=${() => { this._adding = !this._adding; }}></platform-button>
                ` : nothing}
            </page-header>
            <div class="page-body">
                ${showForm ? html`
                    <section class="add-card">
                        <platform-field
                            type="enum"
                            mode="edit"
                            .label=${this.t('models.kind')}
                            .value=${this._kind}
                            .config=${this._kindEnumConfig()}
                            @change=${(event: CustomEvent<{ value?: unknown }>) => this._onKindChange(event)}
                        ></platform-field>
                        <platform-field
                            type="string"
                            mode="edit"
                            .label=${this.t('models.hf_model')}
                            .placeholder=${this.t('models.hf_placeholder')}
                            .value=${this._hfModelId}
                            @change=${(event: CustomEvent<{ value?: unknown }>) => this._onHfModelChange(event)}
                        ></platform-field>
                        <platform-field
                            type="string"
                            mode="edit"
                            .label=${this.t('models.api_model')}
                            .placeholder=${this.t('models.api_placeholder')}
                            .value=${this._apiModelId}
                            @change=${(event: CustomEvent<{ value?: unknown }>) => this._onApiModelChange(event)}
                        ></platform-field>
                        <platform-button ?disabled=${!this._hfModelId.trim() || !this._apiModelId.trim()}
                            @click=${() => this._addModel()}>${this.t('models.add')}</platform-button>
                    </section>
                ` : nothing}

                ${items.length === 0
                    ? renderEmptyCollection(this._models, {
                        icon: 'agent',
                        empty: this.t('models.empty'),
                        loading: this.t('models.loading'),
                        failed: this.t('models.load_failed'),
                        retry: this.t('models.retry'),
                    }, () => this._models.load())
                    : nothing}

                <section class="models-grid">
                    ${repeat(items, (item) => String(item.model_id), (item) => this._renderModelCard(item))}
                </section>
            </div>
        `;
    }
}

customElements.define('linnex-local-models-page', LinnexLocalModelsPage);
