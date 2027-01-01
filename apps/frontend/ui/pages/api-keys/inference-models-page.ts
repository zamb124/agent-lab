/**
 * LinnexLocalModelsPage — реестр системных моделей Linnex.
 *
 * Использует фабрику `frontend/local_models` (createResourceCollection)
 * и операцию `frontend/local_model_retry` (createAsyncOp). Доступ к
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

const KIND_ENUM_VALUES = ['embedding', 'rerank', 'stt', 'tts', 'vad', 'chat'];

export class LinnexLocalModelsPage extends PlatformPage {
    static i18nNamespace = 'inference';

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
                border-radius: var(--radius-lg);
                box-shadow: var(--glass-shadow-subtle);
                padding: var(--space-4);
            }
            .add-card {
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(min(100%, 180px), 1fr));
                gap: var(--space-3);
                align-items: end;
            }
            .add-card > strong, .add-card > .meta-value { grid-column: 1 / -1; }
            .add-card > platform-button { grid-column: -2 / -1; justify-self: end; }
            .token-limits {
                grid-column: 1 / -1;
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(min(100%, 220px), 1fr));
                gap: var(--space-3);
                align-items: center;
                padding: var(--space-3);
                border-radius: var(--radius-lg);
                background: var(--glass-solid-subtle);
            }
            .token-limits > * { min-width: 0; }
            .token-limits output { font-variant-numeric: tabular-nums; }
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
            .status-warming,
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
    private _cancel: OpController;
    declare private _threshold: number;
    declare private _rate: number;
    private _locale: SelectController<string>;

    declare private _adding: boolean;
    declare private _revision: string;
    declare private _filename: string;
    declare private _sha256: string;
    declare private _bytes: number;
    declare private _contextLength: number;
    declare private _maxTokens: number;
    declare private _hostMib: number;
    declare private _gpuMib: number;
    declare private _parallelSlots: number;
    declare private _editing: ResourceItem | null;
    declare private _voice: string;
    declare private _language: string;
    declare private _backend: string;

    static override properties = {
        _adding: { state: true },
        _threshold: { state: true },
        _rate: { state: true },
        _revision: { state: true },
        _filename: { state: true },
        _sha256: { state: true },
        _bytes: { state: true },
        _contextLength: { state: true },
        _maxTokens: { state: true },
        _hostMib: { state: true },
        _gpuMib: { state: true },
        _parallelSlots: { state: true },
        _editing: { state: true },
        _voice: { state: true },
        _language: { state: true },
        _backend: { state: true },
        _kind: { state: true },
        _hfModelId: { state: true },
        _apiModelId: { state: true },
    };

    constructor() {
        super();
        this._adding = false;
        this._resetArtifact();
        this._kind = 'embedding';
        this._editing = null;
        this._voice = 'serena';
        this._language = 'ru';
        this._backend = 'gigaam';
        this._hfModelId = '';
        this._apiModelId = '';
        this._models = this.useResource('frontend/local_models', { autoload: true });
        this._threshold = 0.5;
        this._rate = 16000;
        this._cancel = this.useOp('frontend/local_model_cancel');
        this._retry = this.useOp('frontend/local_model_retry');
        this._locale = this.select((state) => {
            const locale = state.i18n.locale;
            if (typeof locale !== 'string' || locale.length === 0) {
                throw new Error('linnex-local-models-page: i18n.locale is required');
            }
            return locale;
        });
    }

    private _refreshTimer?: number;

    override connectedCallback() {
        super.connectedCallback();
        this._refreshTimer = window.setInterval(() => {
            if (document.hidden || this._models.loading || this._models.refreshing) return;
            const pending = ['pending', 'downloading', 'warming', 'deleting'];
            if (this._models.items.some(item => pending.includes(String(item.status)) || pending.includes(String(item.candidate_status)))) {
                this._models.load();
            }
        }, 3000);
    }

    override disconnectedCallback() {
        window.clearInterval(this._refreshTimer);
        super.disconnectedCallback();
    }

    private _kindEnumConfig(): { values: { value: string; label: string }[] } {
        return {
            values: KIND_ENUM_VALUES.map((k) => ({
                value: k,
                label: this.t(`models.kind_${k}`),
            })),
        };
    }

    private _resetArtifact() {
        this._filename = '';
        this._sha256 = '';
        this._bytes = 0;
        this._contextLength = 0;
        this._maxTokens = 0;
        this._hostMib = 0;
        this._gpuMib = 0;
        this._parallelSlots = 1;
        this._revision = '';
    }

    private _onKindChange(event: CustomEvent<{ value?: unknown }>) {
        const v = event.detail && typeof event.detail.value === 'string' ? event.detail.value : '';
        if (!(KIND_ENUM_VALUES as readonly string[]).includes(v)) {
            throw new Error(`LinnexLocalModelsPage._onKindChange: invalid kind "${v}"`);
        }
        this._kind = v;
        this._rate = v === 'tts' ? 24000 : 16000;
        this._resetArtifact();
        this._hfModelId = v === 'vad' ? 'snakers4/silero-vad' : '';
    }

    private _onHfModelChange(event: CustomEvent<{ value?: unknown }>) {
        const v = event.detail && typeof event.detail.value === 'string' ? event.detail.value : '';
        if (v.trim() !== this._hfModelId.trim()) this._resetArtifact();
        this._hfModelId = v;
    }

    private _onApiModelChange(event: CustomEvent<{ value?: unknown }>) {
        const v = event.detail && typeof event.detail.value === 'string' ? event.detail.value : '';
        this._apiModelId = v;
    }

    private _start(item: ResourceItem | null) {
        this._editing = item;
        this._adding = true;
        const params = item?.params as Record<string, unknown> | undefined;
        this._kind = String(item?.kind ?? 'embedding');
        this._apiModelId = String(item?.api_model_id ?? '');
        this._hfModelId = String(item?.hf_model_id ?? '');
        this._revision = String(params?.revision ?? '');
        this._filename = String(params?.filename ?? '');
        this._sha256 = String(params?.sha256 ?? '');
        this._bytes = Number(params?.size_bytes ?? 0);
        this._contextLength = Number(params?.context_length ?? 0);
        this._maxTokens = Number(params?.max_tokens ?? 0);
        this._hostMib = Number(params?.host_mib ?? 0);
        this._gpuMib = Number(params?.gpu_mib ?? 0);
        this._parallelSlots = Number(params?.parallel_slots ?? 1);
        this._voice = String(params?.voice ?? 'serena');
        this._language = String(params?.synthesis_locale ?? 'ru');
        this._threshold = Number(params?.threshold ?? 0.5);
        this._rate = Number(params?.sample_rate ?? (this._kind === 'tts' ? 24000 : 16000));
        this._backend = String(params?.backend ?? 'gigaam');
        void this.updateComplete.then(() => this.renderRoot.querySelector('.add-card')?.scrollIntoView({block: 'nearest'}));
    }

    private async _rollback(item: ResourceItem) {
        const source = String(item.previous_source) + ' · ' + String(item.previous_revision).slice(0, 12);
        if (await platformConfirm(this.t('models.restore_confirm', { source }), {
            title: this.t('models.restore'), confirmText: this.t('models.restore'), cancelText: this.t('cancel', {}, 'common'),
        })) {
            this._models.create({
                kind: item.kind, api_model_id: item.api_model_id, hf_model_id: item.previous_source,
                expected_generation: item.generation, rollback: true,
            });
        }
    }

    private _setCapacity(windowTokens: number, slots: number) {
        if (windowTokens === this._contextLength && slots === this._parallelSlots) return;
        this._contextLength = windowTokens;
        this._parallelSlots = slots;
        // The measured peak covers one specific KV cache allocation.
        this._gpuMib = 0;
        this._hostMib = 0;
    }

    private get _validLimits() {
        return Number.isSafeInteger(this._contextLength) && this._contextLength >= 2048 && this._contextLength <= 2147483647
            && Number.isSafeInteger(this._maxTokens) && this._maxTokens >= 32 && this._maxTokens < this._contextLength;
    }

    private _renderTokenLimits() {
        const invalid = !this._validLimits && !!(this._contextLength && this._maxTokens);
        return html`<div class="token-limits">
            <platform-field type="integer" mode="edit" .label=${this.t('models.context_length')}
                .value=${this._contextLength || null} .config=${{ min: 2048, max: 2147483647, step: 1 }}
                @change=${(e: CustomEvent<{ value: number }>) => { this._setCapacity(Number(e.detail.value), this._parallelSlots); }}></platform-field>
            <platform-field type="integer" mode="edit" .label=${this.t('models.max_tokens')}
                .value=${this._maxTokens || null} .config=${{ min: 32, step: 1 }}
                @change=${(e: CustomEvent<{ value: number }>) => { this._maxTokens = Number(e.detail.value); }}></platform-field>
            <output class=${invalid ? 'error-text' : 'meta-value'} aria-live="polite">
                ${this._validLimits
                    ? this.t('models.input_capacity', { count: (this._contextLength - this._maxTokens).toLocaleString(this.platformLocale) })
                    : this.t('models.limits_hint')}
            </output>
        </div>`;
    }

    private get _validCapacity() {
        return Number.isSafeInteger(this._parallelSlots) && this._parallelSlots >= 1 && this._parallelSlots <= 8
            && this._parallelSlots * this._contextLength <= 2147483647
            && (this._parallelSlots === 1 || [this._gpuMib, this._hostMib].every(v => Number.isSafeInteger(v) && v > 0));
    }

    private _renderCapacity() {
        const parallel = this._parallelSlots > 1;
        return html`<div class="token-limits capacity">
            <platform-field type="integer" mode="edit" .label=${this.t('models.parallel_slots')}
                .value=${this._parallelSlots} .config=${{ min: 1, max: 8, step: 1 }}
                @change=${(e: CustomEvent<{ value: number }>) => { this._setCapacity(this._contextLength, Number(e.detail.value)); }}></platform-field>
            ${parallel ? html`
                <platform-field type="integer" mode="edit" .label=${this.t('models.gpu_mib')}
                    .value=${this._gpuMib || null} .config=${{ min: 1, step: 1 }}
                    @change=${(e: CustomEvent<{ value: number }>) => { this._gpuMib = Number(e.detail.value); }}></platform-field>
                <platform-field type="integer" mode="edit" .label=${this.t('models.host_mib')}
                    .value=${this._hostMib || null} .config=${{ min: 1, step: 1 }}
                    @change=${(e: CustomEvent<{ value: number }>) => { this._hostMib = Number(e.detail.value); }}></platform-field>
            ` : nothing}
            <output class=${this._validCapacity ? 'meta-value' : 'error-text'} aria-live="polite">
                ${this.t(parallel ? 'models.parallel_hint' : 'models.single_hint')}
            </output>
        </div>`;
    }

    private get _validProfile() {
        if (!this._hfModelId.trim() || !this._apiModelId.trim()) return false;
        if (this._kind === 'vad') return this._threshold >= 0 && this._threshold <= 1;
        if (this._kind !== 'chat') return true;
        return /^[a-z0-9][a-z0-9._/-]{0,127}$/.test(this._apiModelId.trim())
            && /^[\w-]+\/[\w][\w.-]+$/.test(this._hfModelId.trim())
            && /^[a-f0-9]{40}$/.test(this._revision.trim())
            && /^[a-f0-9]{64}$/.test(this._sha256.trim())
            && /^[\w-][\w.-]*\.gguf$/.test(this._filename.trim())
            && Number.isSafeInteger(this._bytes) && this._bytes > 0 && this._validLimits && this._validCapacity;
    }

    private async _addModel() {
        if (!this._validProfile) return;
        const hfModelId = this._hfModelId.trim();
        const apiModelId = this._apiModelId.trim();
        const id = await this._models.createAndWait({
            kind: this._kind,
            hf_model_id: hfModelId,
            api_model_id: apiModelId,
            ...(this._editing ? { expected_generation: this._editing.generation } : {}),
            params: {
                ...(this._kind !== 'vad' ? { revision: this._revision.trim() || null } : {}),
                ...(this._kind === 'chat' ? {
                    filename: this._filename.trim(), sha256: this._sha256.trim(), size_bytes: this._bytes,
                    context_length: this._contextLength, max_tokens: this._maxTokens,
                    ...(this._parallelSlots > 1 ? {
                        parallel_slots: this._parallelSlots, gpu_mib: this._gpuMib, host_mib: this._hostMib,
                    } : {}),
                } : {}),
                ...(this._kind === 'stt' ? { backend: this._backend } : {}),
                ...(this._kind === 'vad' ? { threshold: this._threshold } : {}),
                ...(['tts', 'vad'].includes(this._kind) ? { sample_rate: this._rate } : {}),
                ...(this._kind === 'tts' ? { voice: this._voice.trim(), synthesis_locale: this._language.trim() } : {}),
            },
        });
        if (id === null) return;
        this._resetArtifact();
        this._hfModelId = '';
        this._apiModelId = '';
        this._adding = false;
        this._editing = null;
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

    private _placementError(code: unknown) {
        switch (code) {
            case 'engine_stopped': return this.t('models.engine_stopped');
            case 'memory_exhausted': return this.t('models.memory_exhausted');
            case 'disk_exhausted': return this.t('models.disk_exhausted');
            case 'download_failed': return this.t('models.download_failed');
            case 'warmup_failed': return this.t('models.warmup_failed');
            default: return this.t('models.placement_failed');
        }
    }

    private _renderModelCard(item: ResourceItem) {
        const id = String(item.model_id);
        const name = String(item.api_model_id);
        const params = item.params as Record<string, unknown> | undefined;
        return html`
            <article class="model-card">
                <div class="model-header">
                    <h3 class="model-title">${name}</h3>
                    <span class="badge status-${item.status}">${this.t(`models.status_${item.status}`)}</span>
                </div>

                <div class="meta-row">
                    <span class="meta-label">${this.t('models.kind')}</span>
                    <p class="meta-value">${this.t(`models.kind_${item.kind}`)}</p>
                </div>

                <div class="meta-row">
                    <span class="meta-label">${this.t('models.hf_model')}</span>
                    <p class="meta-value">${item.hf_model_id}</p>
                </div>

                <div class="meta-row">
                    <span class="meta-label">${this.t('models.revision')}</span>
                    <p class="meta-value" title=${String(item.artifact_revision ?? '')}>${String(item.artifact_revision ?? '—').slice(0, 12)}</p>
                </div>
                <div class="meta-row">
                    <span class="meta-label">${this.t('models.route')}</span>
                    <p class="meta-value">${this.t(item.routable ? 'models.open' : 'models.closed')}</p>
                </div>
                ${item.kind === 'chat' ? html`
                    <div class="meta-row">
                        <span class="meta-label">GGUF</span>
                        <p class="meta-value" title=${String(params?.sha256 ?? '')}>${params?.filename}</p>
                    </div>
                    <div class="meta-row">
                        <span class="meta-label">${this.t('models.tokens')}</span>
                        <p class="meta-value">${params?.context_length} / ${params?.max_tokens}</p>
                    </div>
                    <div class="meta-row">
                        <span class="meta-label">${this.t('models.parallel_slots')}</span>
                        <p class="meta-value">${params?.parallel_slots ?? 1}</p>
                    </div>
                    <p class="meta-value">${this.t(item.local_fallback
                        ? (item.routable ? 'models.fallback' : 'models.fallback_pending')
                        : 'models.unassigned')}</p>
                ` : nothing}
                ${item.error
                    ? html`
                          <div class="meta-row">
                              <span class="meta-label">${this.t('models.error')}</span>
                              <p role="status" class="error-text">${this._placementError(item.error)}</p>
                          </div>
                      `
                    : ''}

                ${item.candidate_status && item.candidate_status !== 'idle' ? html`
                    <div role="status" class="meta-value">
                        ${this.t('models.replacement')} · ${item.candidate_source}
                        <span class="badge status-${item.candidate_status}">${this.t(`models.status_${item.candidate_status}`)}</span>
                        ${item.candidate_id && item.status === 'ready' ? html`
                            <platform-button variant="ghost" ?disabled=${this._cancel.busy}
                                @click=${() => this._cancel.run({ model_id: id, candidate_id: item.candidate_id })}>
                                ${this.t(item.candidate_error ? 'models.dismiss' : 'models.cancel')}
                            </platform-button>` : nothing}
                        ${item.candidate_error ? html`<p class="error-text">${this._placementError(item.candidate_error)}</p>` : nothing}
                    </div>` : nothing}
                ${item.status === 'ready' && item.kind === 'embedding' ? html`<p class="meta-value">${this.t('models.reindex')}</p>` : nothing}
                ${item.routable && item.kind !== 'embedding' && ['idle', 'failed'].includes(String(item.candidate_status)) ? html`
                    <div class="model-header">
                        <platform-button toolbar density="compact" variant="ghost" @click=${() => this._start(item)}>${this.t('models.replace')}</platform-button>
                        ${item.previous_source ? html`<platform-button toolbar density="compact" variant="ghost" @click=${() => this._rollback(item)}>${this.t('models.restore')}</platform-button>` : nothing}
                    </div>` : nothing}
                <div class="model-footer">
                    <div class="meta-row">
                        <span class="meta-label">${this.t('models.updated_at')}</span>
                        <p class="meta-value">${formatPlatformDateTime(item.updated_at, this._locale.value)}</p>
                    </div>
                    ${item.status === 'failed' ? html`
                        <platform-button icon-only variant="ghost" icon="refresh"
                            aria-label=${this.t('models.retry') + ' · ' + name}
                            ?disabled=${this._retry.busy}
                            @click=${() => this._retry.run({ model_id: id })}></platform-button>
                    ` : nothing}
                    <platform-button icon-only variant="ghost" danger icon="trash"
                        aria-label=${this.t('models.delete') + ' · ' + name}
                        @click=${() => this._deleteModel(id, name)}></platform-button>
                </div>
            </article>
        `;
    }

    override render() {
        const items = this._models.items.filter(item => item.status !== 'deleted');
        const showForm = this._adding || (items.length === 0 && !this._models.loading && this._models.error === null);
        return html`
            <page-header
                title=${this.t('models.title')}
                subtitle=${this.t('models.subtitle')}
            >
                <a slot="actions" href="/ai-router">${this.t('models.back')}</a>
                <platform-button slot="actions" icon="refresh" variant="ghost" aria-label=${this.t('models.refresh')}
                    ?disabled=${this._models.loading} @click=${() => this._models.load()}></platform-button>
                ${items.length ? html`
                    <platform-button slot="actions" icon=${this._adding ? 'close' : 'plus'}
                        aria-label=${this._adding ? this.t('close', {}, 'common') : this.t('models.add')}
                        aria-expanded=${String(this._adding)}
                        @click=${() => { if (this._adding) { this._adding = false; this._editing = null; } else this._start(null); }}></platform-button>
                ` : nothing}
            </page-header>
            <div class="page-body">
                ${showForm ? html`
                    <section class="add-card">
                        ${this._editing ? html`<strong>${this.t('models.replace')} · ${this._apiModelId}</strong>` : html`<platform-field
                            type="enum"
                            mode="edit"
                            .label=${this.t('models.kind')}
                            .value=${this._kind}
                            .config=${this._kindEnumConfig()}
                            @change=${(event: CustomEvent<{ value?: unknown }>) => this._onKindChange(event)}
                        ></platform-field>`}
                        ${this._kind === 'vad' ? html`<span class="meta-value">${this._hfModelId}</span>` : html`<platform-field
                            type="string"
                            mode="edit"
                            .label=${this.t('models.hf_model')}
                            .placeholder=${this.t('models.hf_placeholder')}
                            .value=${this._hfModelId}
                            @change=${(event: CustomEvent<{ value?: unknown }>) => this._onHfModelChange(event)}
                        ></platform-field>`}
                        ${this._editing ? nothing : html`<platform-field
                            type="string"
                            mode="edit"
                            .label=${this.t('models.api_model')}
                            .placeholder=${this.t('models.api_placeholder')}
                            .value=${this._apiModelId}
                            @change=${(event: CustomEvent<{ value?: unknown }>) => this._onApiModelChange(event)}
                        ></platform-field>`}
                        ${this._kind === 'tts' ? html`
                            <platform-field type="string" mode="edit" .label=${this.t('models.voice')} .value=${this._voice}
                                @change=${(e: CustomEvent<{ value: string }>) => { this._voice = e.detail.value; }}></platform-field>
                            <platform-field type="string" mode="edit" .label=${this.t('models.language')} .value=${this._language}
                                @change=${(e: CustomEvent<{ value: string }>) => { this._language = e.detail.value; }}></platform-field>
                        ` : nothing}
                        ${this._kind === 'stt' ? html`
                            <platform-field type="enum" mode="edit" .label=${this.t('models.engine')} .value=${this._backend}
                                .config=${{ values: ['gigaam', 'whisper', 'huggingface_ctc'].map(value => ({ value, label: value })) }}
                                @change=${(e: CustomEvent<{ value: string }>) => { this._backend = e.detail.value; }}></platform-field>` : nothing}
                        ${this._kind === 'vad' ? html`
                            <platform-field type="number" mode="edit" .label=${this.t('models.threshold')} .value=${this._threshold}
                                .config=${{ min: 0, max: 1, step: 0.01 }}
                                @change=${(e: CustomEvent<{ value: number }>) => { this._threshold = Number(e.detail.value); }}></platform-field>
                        ` : nothing}
                        ${['tts', 'vad'].includes(this._kind) ? html`
                            <platform-field type="enum" mode="edit" .label=${this.t('models.rate')} .value=${String(this._rate)}
                                .config=${{ values: (this._kind === 'vad' ? [8000, 16000] : [8000, 16000, 24000, 44100, 48000])
                                    .map(rate => ({ value: String(rate), label: String(rate) })) }}
                                @change=${(e: CustomEvent<{ value: string }>) => { this._rate = Number(e.detail.value); }}></platform-field>
                        ` : nothing}
                        ${this._kind === 'vad' ? nothing : html`<platform-field type="string" mode="edit"
                            .label=${this.t('models.revision')} .value=${this._revision}
                            @change=${(event: CustomEvent<{ value?: string }>) => { this._revision = event.detail.value ?? ''; }}
                        ></platform-field>`}
                        ${this._kind === 'chat' ? html`
                            <platform-field type="string" mode="edit" .label=${this.t('models.filename')} .value=${this._filename}
                                @change=${(e: CustomEvent<{ value: string }>) => { this._filename = e.detail.value; }}></platform-field>
                            <platform-field type="string" mode="edit" label="SHA-256" .value=${this._sha256}
                                @change=${(e: CustomEvent<{ value: string }>) => { this._sha256 = e.detail.value.trim().toLowerCase(); }}></platform-field>
                            <platform-field type="number" mode="edit" .label=${this.t('models.size_bytes')} .value=${this._bytes}
                                @change=${(e: CustomEvent<{ value: number }>) => { this._bytes = Number(e.detail.value); }}></platform-field>
                            <span class="meta-value">${this.t('models.gguf_hint')}</span>
                            ${this._renderTokenLimits()}
                            ${this._renderCapacity()}
                        ` : nothing}
                        <platform-button ?disabled=${!this._validProfile}
                            @click=${() => this._addModel()}>${this.t(this._editing ? 'models.publish' : 'models.add')}</platform-button>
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
