/**
 * LinnexModelsPage — реестр системных моделей Linnex.
 *
 * Использует фабрику `linnex_models/models` (createResourceCollection)
 * и операцию `linnex_models/model_retry` (createAsyncOp). Доступ к
 * фабрикам — только через helpers `PlatformPage`.
 */

import { html, css } from 'lit';
import { repeat } from 'lit/directives/repeat.js';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import type { OpController, ResourceController } from '@platform/lib/base/use-resource.js';
import type { ResourceItem } from '@platform/lib/events/factories/resource-collection.js';
import { buttonStyles } from '@platform/lib/styles/shared/button.styles.js';
import { formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';

import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-empty-state.js';

const KIND_ENUM_VALUES = ['embedding', 'rerank'];

export class LinnexModelsPage extends PlatformPage {
    static i18nNamespace = 'litserve';

    static override styles = [
        PlatformPage.styles,
        buttonStyles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                min-height: 0;
                flex: 1;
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
            @media (max-width: 767px) {
                .page-body {
                    padding: var(--island-page-inset-compact);
                    padding-top: 0;
                    padding-left: max(var(--island-page-inset-compact), env(safe-area-inset-left, 0px));
                    padding-right: max(var(--island-page-inset-compact), env(safe-area-inset-right, 0px));
                    padding-bottom: var(--island-page-inset-compact);
                }
            }
            .add-card {
                background: var(--glass-solid-medium);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-xl);
                box-shadow: var(--glass-shadow-subtle);
                padding: var(--space-4);
            }
            .add-grid {
                display: grid;
                grid-template-columns: 160px 1fr 1fr auto;
                gap: var(--space-3);
                align-items: end;
            }
            .add-grid platform-field { min-width: 0; }            .models-grid {
                display: grid;
                grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
                gap: var(--space-4);
            }
            .model-card {
                background: var(--glass-solid-medium);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-xl);
                box-shadow: var(--glass-shadow-subtle);
                padding: var(--space-4);
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
            }
            .model-header {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
            }
            .badge {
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
                word-break: break-word;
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
                word-break: break-word;
            }
            .error-text {
                margin: 0;
                font-size: var(--text-sm);
                color: var(--error);
                white-space: pre-wrap;
                word-break: break-word;
            }
            .actions {
                margin-top: auto;
                display: flex;
                gap: var(--space-2);
            }
            platform-empty-state { margin-top: var(--space-6); }
            @media (max-width: 900px) {
                .add-grid { grid-template-columns: 1fr; }
            }
        `,
    ];

    declare _kind: string;
    declare _hfModelId: string;
    declare _apiModelId: string;
    private _models: ResourceController;
    private _retry: OpController;
    private _locale: SelectController<string>;

    static override properties = {
        _kind: { state: true },
        _hfModelId: { state: true },
        _apiModelId: { state: true },
    };

    constructor() {
        super();
        this._kind = 'embedding';
        this._hfModelId = '';
        this._apiModelId = '';
        this._models = this.useResource('linnex_models/models', { autoload: true });
        this._retry = this.useOp('linnex_models/model_retry');
        this._locale = this.select((state) => {
            const locale = state.i18n.locale;
            if (typeof locale !== 'string' || locale.length === 0) {
                throw new Error('linnex-models-page: i18n.locale is required');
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
            throw new Error(`LinnexModelsPage._onKindChange: invalid kind "${v}"`);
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
    }

    private _retryModel(modelId: string) {
        this._retry.run({ model_id: modelId });
    }

    private _deleteModel(modelId: string) {
        this._models.remove(modelId);
    }

    private _statusClass(status: unknown) {
        return `status-${status}`;
    }

    private _renderModelCard(item: ResourceItem) {
        return html`
            <article class="model-card">
                <div class="model-header">
                    <h3 class="model-title">${item.api_model_id}</h3>
                    <span class="badge ${this._statusClass(item.status)}">${item.status}</span>
                </div>

                <div class="meta-row">
                    <span class="meta-label">${this.t('models.kind')}</span>
                    <p class="meta-value">${item.kind}</p>
                </div>

                <div class="meta-row">
                    <span class="meta-label">${this.t('models.hf_model')}</span>
                    <p class="meta-value">${item.hf_model_id}</p>
                </div>

                <div class="meta-row">
                    <span class="meta-label">${this.t('models.updated_at')}</span>
                    <p class="meta-value">${formatPlatformDateTime(item.updated_at, this._locale.value)}</p>
                </div>

                ${item.error
                    ? html`
                          <div class="meta-row">
                              <span class="meta-label">${this.t('models.error')}</span>
                              <p class="error-text">${item.error}</p>
                          </div>
                      `
                    : ''}

                <div class="actions">
                    <button class="btn btn-secondary" @click=${() => this._retryModel(item.model_id === undefined || item.model_id === null ? '' : String(item.model_id))}>
                        ${this.t('models.retry')}
                    </button>
                    <button class="btn btn-danger" @click=${() => this._deleteModel(item.model_id === undefined || item.model_id === null ? '' : String(item.model_id))}>
                        ${this.t('models.delete')}
                    </button>
                </div>
            </article>
        `;
    }

    override render() {
        const items = this._models.items;
        const loading = this._models.loading;
        return html`
            <page-header
                title=${this.t('models.title')}
                subtitle=${this.t('models.subtitle')}
            ></page-header>
            <div class="page-body">
                <section class="add-card">
                    <div class="add-grid">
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
                        <button class="btn btn-primary" @click=${() => this._addModel()}>
                            ${this.t('models.add')}
                        </button>
                    </div>
                </section>

                ${loading
                    ? html`<platform-empty-state loading></platform-empty-state>`
                    : ''}

                ${!loading && items.length === 0
                    ? html`<platform-empty-state icon="agent" title=${this.t('models.empty')}></platform-empty-state>`
                    : ''}

                <section class="models-grid">
                    ${repeat(items, (item) => String(item.model_id), (item) => this._renderModelCard(item))}
                </section>
            </div>
        `;
    }
}

customElements.define('linnex-models-page', LinnexModelsPage);
