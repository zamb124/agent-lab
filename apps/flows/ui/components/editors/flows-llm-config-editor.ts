/**
 * flows-llm-config-editor — единая форма LLM-конфига.
 *
 * Используется в:
 *   - LLM ноде (`NodeLLMConfig`, `cfg.llm`)
 *   - LLM ресурсе (`LLMResourceConfig`, `resource.config`)
 *
 * Поля точно соответствуют [NodeLLMConfig / LLMResourceConfig]
 * (apps/flows/src/models/node_config.py, apps/flows/src/models/resource.py):
 *   provider, model, fallback_models, temperature, max_tokens,
 *   top_p, top_k, frequency_penalty, presence_penalty, seed,
 *   reasoning_effort, extra_request_body.
 *   Для `llm_node` слой базы из resources: закрепление одного LLM из каталога в
 *   `flows-base-node-editor` выставляет `llm_resource_key`; при одном LLM в merge ветки
 *   и пустом ключе база выводится в рантайме (`infer_unique_llm_resource_key_from_merged_maps`).
 *   Поле `llm_resource_key` в этой форме не редактируется.
 *
 * Свойства (API):
 *   - config: object  // текущее значение
 *   - readOnly: boolean  // только просмотр (без запросов списков и change)
 *
 * События (emit):
 *   - 'change' { config }  // полный объект (мерж с предыдущим)
 */

import { inlineAlert, inlineNotice } from '@platform/lib/styles/shared/records.styles.js';
import { watchProviderSettings } from '@platform/lib/components/llm/provider-settings-link.js';
import { availableFirst, catalogChoice, flowUIText } from '@platform/lib/flow-ui/utils/text.js';
import { catalogKey } from '../../events/llm-catalog.js';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, css, nothing } from 'lit';
import { describeModel } from '@platform/lib/components/llm/model-registry.js';
import {
    completeFallbacks, fallbackDrafts, matchesFallbackPayer, usesCompanyConnection, LINNEX_LLM_FREE_MODEL, LINNEX_LLM_PROVIDER, modelChoice, modelEnumConfig,
} from '@platform/lib/components/llm/model-choice.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-help-hint.js';
import '@platform/lib/components/platform-json-editor.js';
import { isPlainObject } from '../../_helpers/flows-resolvers.js';
import { formatJsonPretty } from '@platform/lib/utils/json-format.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';

const REASONING_LEVELS = Object.freeze(['', 'none', 'minimal', 'low', 'medium', 'high', 'xhigh']);
const DEFAULT_LLM_CAPABILITY = 'llm_chat';

type StepRoute = 'byok' | 'managed' | 'free' | 'inherit' | 'choose';

function stepRoute(provider: string, allowInheritance: boolean): StepRoute {
    if (!provider) return allowInheritance ? 'inherit' : 'choose';
    if (provider === LINNEX_LLM_PROVIDER) return 'free';
    return usesCompanyConnection(provider) ? 'byok' : 'managed';
}

export class FlowsLlmConfigEditor extends PlatformElement {
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        config: { type: Object },
        capability: { type: String },
        readOnly: { type: Boolean },
        allowFallbacks: { type: Boolean, attribute: 'allow-fallbacks' },
        allowInheritance: { type: Boolean, attribute: false },
        primaryRoute: { attribute: false },
        _showAdvanced: { state: true },
        _draggedFallbackIndex: { state: true },
    }
    declare config: Record<string, unknown> | null;
    declare capability: string;
    declare readOnly: boolean;
    declare allowFallbacks: boolean;
    declare allowInheritance: boolean;
    declare primaryRoute: StepRoute | undefined;
    declare _showAdvanced: boolean;
    declare _draggedFallbackIndex: number | null;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                container-type: inline-size;
                min-width: 0;
                width: 100%;
                box-sizing: border-box;
            }
            .grid {
                display: grid;
                grid-template-columns: repeat(2, minmax(0, 1fr));
                gap: var(--space-3);
                width: 100%;
                min-width: 0;
                box-sizing: border-box;
            }
            @container (max-width: 480px) {
                .grid {
                    grid-template-columns: minmax(0, 1fr);
                }
            }
            .field {
                display: flex;
                flex-direction: column;
                gap: 4px;
                min-width: 0;
                max-width: 100%;
            }
            .catalog-alert { ${inlineAlert} }
            .connection { ${inlineNotice} }
            .catalog-alert, .connection { flex-wrap: wrap; align-items: center; }
            .connection-copy { display: grid; gap: var(--space-1); flex: 1 1 11rem; min-width: 0; }
            .connection-copy small { color: var(--text-secondary); font-size: var(--text-xs); }
            .connection-title { display: flex; align-items: center; gap: var(--space-2); font-weight: var(--font-semibold); }
            .full { grid-column: 1 / -1; }
            .llm-config {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
                width: 100%;
                min-width: 0;
                box-sizing: border-box;
            }
            .advanced-wrap {
                margin: 0;
                padding-top: var(--space-3);
                border-top: 1px solid var(--glass-border-subtle);
                width: 100%;
                min-width: 0;
                box-sizing: border-box;
            }
            details.advanced {
                margin: 0;
                padding: 0;
                border: none;
                border-radius: 0;
                background: transparent;
                width: 100%;
                min-width: 0;
                box-sizing: border-box;
            }
            summary.advanced-summary {
                cursor: pointer;
                font-size: var(--text-xs);
                font-weight: var(--font-medium);
                letter-spacing: 0.02em;
                text-transform: uppercase;
                color: var(--text-secondary);
                user-select: none;
                padding: 2px 0;
                list-style: none;
                display: flex;
                align-items: center;
                gap: 6px;
            }
            summary.advanced-summary::-webkit-details-marker {
                display: none;
            }
            summary.advanced-summary::before {
                content: '';
                display: inline-block;
                width: 0;
                height: 0;
                margin-top: 1px;
                border-style: solid;
                border-width: 4px 0 4px 6px;
                border-color: transparent transparent transparent var(--text-tertiary);
                transition: transform var(--motion-duration-micro) ease;
            }
            details.advanced[open] summary.advanced-summary::before {
                transform: rotate(90deg);
            }
            details.advanced[open] summary.advanced-summary {
                color: var(--text-primary);
                margin-bottom: var(--space-3);
            }
            .extra {
                margin-top: var(--space-1);
            }
            .fallbacks {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                min-width: 0;
            }
            .fallbacks-head {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
                min-width: 0;
            }
            .fallbacks-title {
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
                color: var(--text-primary);
                display: inline-flex;
                align-items: center;
                gap: var(--space-1);
            }
            .extra-label-wrap {
                display: inline-flex;
                align-items: center;
                gap: var(--space-1);
                font-size: var(--text-sm);
                color: var(--text-secondary);
            }
            .fallbacks-list {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                min-width: 0;
            }
            .fallback-item {
                border: 1px solid var(--glass-border-subtle);
                border-radius: 8px;
                background: var(--glass-bg-subtle);
                min-width: 0;
                overflow: clip;
            }
            .fallback-item.drag-over {
                border-color: var(--accent);
            }
            .fallback-summary {
                display: grid;
                grid-template-columns: auto auto minmax(0, 1fr) auto;
                align-items: center;
                gap: var(--space-2);
                padding: var(--space-2);
                cursor: pointer;
                list-style: none;
                min-width: 0;
            }
            .fallback-summary::-webkit-details-marker {
                display: none;
            }
            .fallback-summary::before {
                content: '';
                width: 0;
                height: 0;
                border-style: solid;
                border-width: 4px 0 4px 6px;
                border-color: transparent transparent transparent var(--text-tertiary);
                transition: transform var(--motion-duration-micro) ease;
            }
            .fallback-item[open] > .fallback-summary::before {
                transform: rotate(90deg);
            }
            .fallback-drag-handle {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                color: var(--text-tertiary);
                cursor: grab;
                width: 28px;
                height: 28px;
            }
            .fallback-drag-handle:active {
                cursor: grabbing;
            }
            .fallback-drag-handle platform-icon {
                --icon-size: 16px;
            }
            .fallback-label {
                min-width: 0;
                display: flex;
                flex-direction: column;
                gap: 2px;
            }
            .fallback-label-main {
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
                color: var(--text-primary);
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }
            .fallback-label-sub {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }
            .fallback-actions {
                display: inline-flex;
                align-items: center;
                gap: 2px;
            }
            .fallback-body {
                padding: 0 var(--space-2) var(--space-2);
            }
            .fallback-empty {
                color: var(--text-tertiary);
                font-size: var(--text-sm);
                padding: var(--space-2) 0;
            }
        `,
    ];
    private _models: ControllerFor<'flows/models_list'>;
    private _providers: ControllerFor<'flows/providers_list'>;

    constructor() {
        super();
        this.config = null;
        this.capability = DEFAULT_LLM_CAPABILITY;
        this.readOnly = false;
        this.allowFallbacks = true;
        this.allowInheritance = false;
        this._showAdvanced = false;
        this._draggedFallbackIndex = null;
        this._models = this.useOp('flows/models_list');
        this._providers = this.useOp('flows/providers_list');
    }

    private get _providerCatalog() {
        return this._providers.state.byQuery[catalogKey(this.capability)];
    }

    private get _modelCatalog() {
        return this._models.state.byQuery[catalogKey(this.capability, this._readString('provider'))];
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (this.readOnly) return;
        const reload = changed.has('capability') || changed.has('readOnly');
        if (!this._providerCatalog || (reload && !this._providerCatalog.pending)) void this._providers.run({ capability: this.capability });
        const provider = this._readString('provider');
        const previous = changed.get('config');
        const changedProvider = changed.has('config') && (!previous || previous.provider !== provider);
        if (provider && (!this._modelCatalog || ((reload || changedProvider) && !this._modelCatalog.pending))) {
            void this._models.run({ capability: this.capability, provider });
        }
    }

    private readonly _watchSettings = watchProviderSettings(this, () => this._reloadCatalog(false));

    private _reloadCatalog(errorsOnly: boolean) {
        if (this.readOnly) return;
        const capability = this.capability;
        const provider = this._readString('provider');
        if (!errorsOnly || this._providerCatalog?.error) void this._providers.run({ capability });
        if (provider && (!errorsOnly || this._modelCatalog?.error)) void this._models.run({ capability, provider });
    }

    _readString(field: string) {
        if (!isPlainObject(this.config)) return '';
        const value = this.config[field];
        return typeof value === 'string' ? value : '';
    }

    _readNumberField(field: string) {
        if (!isPlainObject(this.config)) return null;
        const value = this.config[field];
        return typeof value === 'number' && Number.isFinite(value) ? value : null;
    }

    _emitPatch(patch: Record<string, unknown>) {
        const base = isPlainObject(this.config) ? this.config : {};
        const next = { ...base, ...patch };
        this.emit('change', { config: next });
    }

    _onString(field: string, value: unknown) {
        if (field === 'model' && typeof value !== 'string') return;
        if (field === 'model' && value && (
            !this._modelCatalog?.options.some(o => o.value === value && !o.unavailableReason)
            || !this._providerChoices().some(o => o.value === this._readString('provider') && !o.disabledReason)
            || (this.primaryRoute && this._readString('provider') === LINNEX_LLM_PROVIDER && value === LINNEX_LLM_FREE_MODEL)
        )) return;
        const text = typeof value === 'string' ? value : '';
        if (text.length === 0) {
            const base = isPlainObject(this.config) ? this.config : {};
            const next: Record<string, unknown> = { ...base };
            delete next[field];
            this.emit('change', { config: next });
            return;
        }
        this._emitPatch({ [field]: text });
    }

    _onNumberField(field: string, detailValue: unknown) {
        if (detailValue === null || detailValue === undefined) {
            const base = isPlainObject(this.config) ? this.config : {};
            const next: Record<string, unknown> = { ...base };
            delete next[field];
            this.emit('change', { config: next });
            return;
        }
        if (typeof detailValue !== 'number' || !Number.isFinite(detailValue)) return;
        this._emitPatch({ [field]: detailValue });
    }

    _onJson(field: string, parsed: unknown) {
        const base = isPlainObject(this.config) ? this.config : {};
        const next: Record<string, unknown> = { ...base };
        if (parsed === null || parsed === undefined) {
            delete next[field];
        } else {
            next[field] = parsed;
        }
        this.emit('change', { config: next });
    }

    _fallbackModels() {
        return fallbackDrafts(this.config?.fallback_models);
    }

    _emitFallbackModels(items: Record<string, unknown>[]) {
        this._onJson('fallback_models', items.length > 0 ? items : null);
    }

    _addFallbackModel() {
        const items = this._fallbackModels();
        if (completeFallbacks(items)) this._emitFallbackModels([...items, {}]);
    }

    _updateFallbackModel(idx: number, nextConfig: unknown) {
        const items = this._fallbackModels();
        if (idx < 0 || idx >= items.length) return;
        if (!isPlainObject(nextConfig)) return;
        this._emitFallbackModels(items.map((item, i) => (i === idx ? nextConfig : item)));
    }

    _removeFallbackModel(idx: number) {
        const items = this._fallbackModels();
        this._emitFallbackModels(items.filter((_, i) => i !== idx));
    }

    _isLinnexLlmProvider(provider: string) {
        return provider === LINNEX_LLM_PROVIDER;
    }

    private _providerChoices() {
        const primary = this.primaryRoute;
        return (this._providerCatalog?.options ?? []).map(entry => {
            const option = catalogChoice(entry, this.platformLocale);
            if (!primary || primary === 'inherit' || primary === 'choose' || option.disabledReason) return option;
            const fallback = stepRoute(option.value, false);
            if (primary === 'free' && fallback !== 'free') {
                return { ...option, disabledReason: this.t('llm_config_editor.free_reserve_only') };
            }
            if (!matchesFallbackPayer(option.value, primary === 'byok')) {
                return { ...option, disabledReason: flowUIText(this.platformLocale, 'model_same_payer') };
            }
            return option;
        }).sort(availableFirst);
    }

    _onProviderChange(value: unknown) {
        const base = isPlainObject(this.config) ? this.config : {};
        if (typeof value !== 'string' || value === base.provider) return;
        const provider = value;
        if (provider && !this._providerChoices().some(o => o.value === provider && !o.disabledReason)) return;
        const next: Record<string, unknown> = { ...base, provider };
        delete next.model;
        delete next.extra_request_body;
        if (!provider) delete next.provider;
        this.emit('change', { config: next });
    }

    _moveFallbackModel(from: number, to: number) {
        const items = this._fallbackModels();
        if (from === to || from < 0 || to < 0 || from >= items.length || to >= items.length) return;
        const next = [...items];
        const [item] = next.splice(from, 1);
        if (item === undefined) {
            throw new Error('flows-llm-config-editor: fallback model required');
        }
        next.splice(to, 0, item);
        this._emitFallbackModels(next);
    }

    _onFallbackDragStart(idx: number, e: Event) {
        if (this.readOnly) return;
        if (!(e instanceof DragEvent) || e.dataTransfer === null) {
            throw new Error('flows-llm-config-editor: drag data required');
        }
        this._draggedFallbackIndex = idx;
        e.dataTransfer.effectAllowed = 'move';
        e.dataTransfer.setData('text/plain', String(idx));
    }

    _onFallbackDragOver(e: Event) {
        if (this.readOnly) return;
        e.preventDefault();
        if (!(e instanceof DragEvent) || !(e.currentTarget instanceof HTMLElement) || e.dataTransfer === null) {
            throw new Error('flows-llm-config-editor: drag target required');
        }
        e.currentTarget.classList.add('drag-over');
        e.dataTransfer.dropEffect = 'move';
    }

    _onFallbackDragLeave(e: Event) {
        if (!(e.currentTarget instanceof HTMLElement)) {
            throw new Error('flows-llm-config-editor: drag target required');
        }
        e.currentTarget.classList.remove('drag-over');
    }

    _onFallbackDrop(idx: number, e: Event) {
        if (this.readOnly) return;
        e.preventDefault();
        if (!(e instanceof DragEvent) || !(e.currentTarget instanceof HTMLElement) || e.dataTransfer === null) {
            throw new Error('flows-llm-config-editor: drag target required');
        }
        e.currentTarget.classList.remove('drag-over');
        const raw = e.dataTransfer.getData('text/plain');
        const parsed = Number.parseInt(raw, 10);
        const fromIndex = Number.isInteger(parsed) ? parsed : this._draggedFallbackIndex;
        if (typeof fromIndex === 'number') {
            this._moveFallbackModel(fromIndex, idx);
        }
        this._draggedFallbackIndex = null;
    }

    _onFallbackDragEnd() {
        this._draggedFallbackIndex = null;
        for (const el of this.renderRoot.querySelectorAll('.fallback-item.drag-over')) {
            el.classList.remove('drag-over');
        }
    }

    _fallbackTitle(item: unknown, idx: number) {
        const model = isPlainObject(item) && typeof item.model === 'string' ? item.model.trim() : '';
        return model.length > 0 ? model : this.t('llm_config_editor.fallback_untitled', { index: idx + 1 });
    }

    _fallbackProviderLabel(item: unknown) {
        const provider = isPlainObject(item) && typeof item.provider === 'string' ? item.provider.trim() : '';
        return provider.length > 0 ? provider : this.t('llm_config_editor.fallback_select_provider');
    }

    _providerHint(provider: string) {
        if (provider === LINNEX_LLM_PROVIDER) {
            return this.t('llm_config_editor.linnex_llms_provider_tooltip');
        }
        return this.t('llm_config_editor.provider_hint');
    }

    _modelHint(provider: string, model: string) {
        if (provider === LINNEX_LLM_PROVIDER && model === LINNEX_LLM_FREE_MODEL) return this.t('llm_config_editor.free_hint');
        if (!provider && this.allowInheritance) return this.t('llm_config_editor.inherit_hint');
        return this.t('llm_config_editor.model_hint');
    }

    _hint(key: string) {
        return this.t(`llm_config_editor.${key}_hint`);
    }

    override render(): TemplateResult {
        const fieldMode = this.readOnly ? 'view' : 'edit';
        const cfg = this.config && typeof this.config === 'object' ? this.config : {};
        const provider = this._readString('provider');
        const model = this._readString('model');
        const fallbackModels = this._fallbackModels();
        const imageNode = this.capability === 'image_gen' || this.capability === 'image_edit';
        const reasoning = this._readString('reasoning_effort');
        const linnexLlm = this._isLinnexLlmProvider(provider);
        const extraJson = cfg.extra_request_body && typeof cfg.extra_request_body === 'object'
            ? formatJsonPretty(cfg.extra_request_body)
            : '{}';
        const providers = this._providerCatalog;
        const models = this._modelCatalog;
        const emptyProvider = this.t(this.allowInheritance ? 'llm_config_editor.inherit' : 'llm_config_editor.fallback_select_provider');
        const emptyModel = !provider && this.allowInheritance ? emptyProvider : this.t('llm_config_editor.field_model_pick');
        const providerOptions = this._providerChoices();
        const modelOptions = (models?.options ?? []).map(item => ({
            ...item, ...describeModel({ provider, model: item.value }, item, this.platformLocale),
        })).sort(availableFirst);
        const providerEnumValues = [{ value: '', label: emptyProvider }, ...providerOptions];
        const modelEnumValues = [
            { value: '', label: emptyModel },
            ...modelOptions.filter(item => !(this.primaryRoute && linnexLlm && item.value === LINNEX_LLM_FREE_MODEL)),
        ];
        const providerRow = providerEnumValues.find(o => o.value === provider);
        const modelRow = modelOptions.find(o => o.value === model);
        const providerReason = providerRow?.disabledReason
            ?? (!providerRow && provider && providers?.options.length ? flowUIText(this.platformLocale, 'model_provider_missing') : undefined);
        const incomplete = modelChoice(cfg) === 'incomplete';
        const reason = providerReason ?? (incomplete ? flowUIText(this.platformLocale, 'model_incomplete') : modelRow?.disabledReason)
            ?? (!modelRow && model && models?.options.length ? flowUIText(this.platformLocale, 'model_missing') : undefined);
        const error = providers?.error || models?.error;
        const loading = !providers || providers.pending || (provider && (!models || models.pending));
        const empty = !providers?.options.length ? this.t('llm_config_editor.no_providers')
            : provider && !models?.options.length ? this.t('llm_config_editor.no_models') : '';
        const route = stepRoute(provider, this.allowInheritance);
        const showIssue = reason && !loading && !error;
        const connectionLink = (id: string, label?: string) => html`<provider-settings-link
            .capability=${this.capability} .provider=${id} .connectionLabel=${label} .locale=${this.platformLocale}
            @provider-settings-open=${this._watchSettings}></provider-settings-link>`;
        const settingsLink = this.readOnly ? nothing : connectionLink(providerRow ? provider : '');
        const disabledGroup = flowUIText(this.platformLocale, 'model_locked_group');
        const disabledActions = new Map<string, TemplateResult>();
        if (!this.readOnly && !error && !loading) {
            for (const entry of providers?.options ?? []) {
                if (entry.unavailableReason && entry.value !== LINNEX_LLM_PROVIDER) {
                    disabledActions.set(entry.value, connectionLink(entry.value, entry.label));
                }
            }
        }
        const reasoningEnumValues = REASONING_LEVELS.map((lv) => (lv === ''
            ? { value: '', label: '—' }
            : { value: lv, label: lv }));
        return html`
            <div class="llm-config" @change=${(event: Event) => event.stopPropagation()}>
                <div class="grid">
                    <div class="field">
                        <platform-field
                            type="enum"
                            mode=${fieldMode}
                            .label=${this.t('llm_config_editor.provider')}
                            .hint=${this._providerHint(provider)}
                            .value=${provider}
                            .config=${{ values: providerEnumValues, disabledGroup, disabledActions }}
                            ?disabled=${!this.readOnly && !providers?.options.length}
                            @change=${this.readOnly
                                ? nothing
                                : (e: CustomEvent) => this._onProviderChange(e.detail.value)}
                        ></platform-field>
                    </div>
                    <div class="field">
                        <platform-field
                            type="enum"
                            mode=${fieldMode}
                            .label=${this.t('llm_config_editor.model')}
                            .hint=${this._modelHint(provider, model)}
                            .value=${model}
                            .config=${{ ...modelEnumConfig(provider, modelEnumValues), disabledGroup }}
                            ?disabled=${!this.readOnly && (!provider || !!providerReason || !!providers?.error || !models?.options.length)}
                            @change=${this.readOnly ? nothing : (e: CustomEvent) => this._onString('model', e.detail.value)}
                        ></platform-field>
                    </div>
                    ${this.readOnly ? nothing : error ? html`
                        <div class="catalog-alert full" role="alert">
                            <span class="connection-copy">${this.t('llm_config_editor.catalog_failed')} ${error}</span>
                            <platform-button variant="secondary" density="compact" @click=${() => this._reloadCatalog(true)}>
                                ${this.t('flows_sidebar.retry')}
                            </platform-button>
                            ${settingsLink}
                        </div>` : html`
                        <div class="connection full" role="status">
                            <div class="connection-copy">
                                <span class="connection-title">
                                    ${showIssue ? html`<platform-icon name="lock" size="16" aria-hidden="true"></platform-icon>` : nothing}
                                    ${loading ? this.t('llm_config_editor.catalog_loading') : reason || empty
                                        || this.t('llm_config_editor.route_' + route)}
                                </span>
                                ${loading || empty || showIssue ? nothing
                                    : html`<small>${this.t('llm_config_editor.route_' + route + '_hint')}</small>`}
                            </div>
                            ${settingsLink}
                        </div>
                    `}
                    <div class="field">
                        <platform-field
                            type="number"
                            mode=${fieldMode}
                            .label=${this.t('llm_config_editor.temperature')}
                            .hint=${this._hint('temperature')}
                            .placeholder=${this.t('llm_config_editor.placeholder_temperature')}
                            .value=${this._readNumberField('temperature')}
                            @change=${this.readOnly
                                ? nothing
                                : (e: CustomEvent) => this._onNumberField('temperature', e.detail.value)}
                        ></platform-field>
                    </div>
                    <div class="field">
                        <platform-field
                            type="integer"
                            mode=${fieldMode}
                            .label=${this.t('llm_config_editor.max_tokens')}
                            .hint=${this._hint('max_tokens')}
                            .placeholder=${this.t('llm_config_editor.placeholder_max_tokens')}
                            .value=${this._readNumberField('max_tokens')}
                            @change=${this.readOnly
                                ? nothing
                                : (e: CustomEvent) => this._onNumberField('max_tokens', e.detail.value)}
                        ></platform-field>
                    </div>
                </div>

                <div class="advanced-wrap">
                    <details
                        class="advanced"
                        ?open=${this._showAdvanced}
                        @toggle=${(e: Event) => {
                            const target = e.target;
                            if (!(target instanceof HTMLDetailsElement)) {
                                throw new Error('flows-llm-config-editor: details required');
                            }
                            this._showAdvanced = target.open;
                        }}
                    >
                        <summary class="advanced-summary">${this.t('llm_config_editor.advanced')}</summary>
                        <div class="grid">
                            ${this.allowFallbacks && (!imageNode || fallbackModels.length > 0)
                                ? html`
                                      <div class="field full">
                                          <div class="fallbacks">
                                              <div class="fallbacks-head">
                                                  <div class="fallbacks-title">
                                                      ${this.t('llm_config_editor.fallback_models')}
                                                      <platform-help-hint
                                                          .text=${this.t('llm_config_editor.fallback_models_hint')}
                                                      ></platform-help-hint>
                                                  </div>
                                                  ${this.readOnly || imageNode
                                                      ? ''
                                                      : html`
                                                            <platform-button
                                                                variant="ghost"
                                                                density="compact"
                                                                ?disabled=${!completeFallbacks(fallbackModels)}
                                                              @click=${() => this._addFallbackModel()}
                                                            >
                                                                <platform-icon name="plus"></platform-icon>
                                                                ${this.t('llm_config_editor.fallback_add')}
                                                            </platform-button>
                                                        `}
                                              </div>
                                              ${imageNode ? html`<div role="alert">${this.t('llm_config_editor.fallback_image')}</div>` : ''}
                                              ${fallbackModels.length === 0
                                                  ? html`
                                                        <div class="fallback-empty">
                                                            ${this.t('llm_config_editor.fallback_empty')}
                                                        </div>
                                                    `
                                                  : html`
                                                        <div class="fallbacks-list">
                                                            ${fallbackModels.map(
                                                                (item, idx) => html`
                                                                    <details
                                                                        class="fallback-item"
                                                                        @dragover=${(e: Event) => this._onFallbackDragOver(e)}
                                                                        @dragleave=${(e: Event) => this._onFallbackDragLeave(e)}
                                                                        @drop=${(e: Event) => this._onFallbackDrop(idx, e)}
                                                                    >
                                                                        <summary class="fallback-summary">
                                                                            <span
                                                                                class="fallback-drag-handle"
                                                                                title=${this.t('llm_config_editor.fallback_drag')}
                                                                                .draggable=${!this.readOnly}
                                                                                @click=${(e: Event) => e.stopPropagation()}
                                                                                @dragstart=${(e: Event) => this._onFallbackDragStart(idx, e)}
                                                                                @dragend=${() => this._onFallbackDragEnd()}
                                                                            >
                                                                                <platform-icon name="drag-handle"></platform-icon>
                                                                            </span>
                                                                            <span class="fallback-label">
                                                                                <span class="fallback-label-main">
                                                                                    ${this._fallbackTitle(item, idx)}
                                                                                </span>
                                                                                <span class="fallback-label-sub">
                                                                                    ${this._fallbackProviderLabel(item)}
                                                                                </span>
                                                                            </span>
                                                                            ${this.readOnly
                                                                                ? ''
                                                                                : html`
                                                                                      <span class="fallback-actions">
                                                                                          <platform-button
                                                                                              variant="ghost"
                                                                                              icon-only
                                                                                              density="dense"
                                                                                              title=${this.t('llm_config_editor.fallback_move_up')}
                                                                                              ?disabled=${idx === 0}
                                                                                              @click=${(e: Event) => {
                                                                                                  e.preventDefault();
                                                                                                  e.stopPropagation();
                                                                                                  this._moveFallbackModel(idx, idx - 1);
                                                                                              }}
                                                                                          >
                                                                                              <platform-icon name="arrow-up" .size=${15}></platform-icon>
                                                                                          </platform-button>
                                                                                          <platform-button
                                                                                              variant="ghost"
                                                                                              icon-only
                                                                                              density="dense"
                                                                                              title=${this.t('llm_config_editor.fallback_move_down')}
                                                                                              ?disabled=${idx === fallbackModels.length - 1}
                                                                                              @click=${(e: Event) => {
                                                                                                  e.preventDefault();
                                                                                                  e.stopPropagation();
                                                                                                  this._moveFallbackModel(idx, idx + 1);
                                                                                              }}
                                                                                          >
                                                                                              <platform-icon name="arrow-down" .size=${15}></platform-icon>
                                                                                          </platform-button>
                                                                                          <platform-button
                                                                                              variant="ghost"
                                                                                              icon-only
                                                                                              density="dense"
                                                                                              danger
                                                                                              title=${this.t('llm_config_editor.fallback_remove')}
                                                                                              @click=${(e: CustomEvent) => {
                                                                                                  e.preventDefault();
                                                                                                  e.stopPropagation();
                                                                                                  this._removeFallbackModel(idx);
                                                                                              }}
                                                                                          >
                                                                                              <platform-icon name="trash" .size=${15}></platform-icon>
                                                                                          </platform-button>
                                                                                      </span>
                                                                                  `}
                                                                        </summary>
                                                                        <div class="fallback-body">
                                                                            <flows-llm-config-editor
                                                                                .config=${item}
                                                                                .capability=${this.capability}
                                                                                .readOnly=${this.readOnly}
                                                                                .allowFallbacks=${false} .primaryRoute=${route}
                                                                                @change=${(e: CustomEvent) => {
                                                                                    e.stopPropagation();
                                                                                    this._updateFallbackModel(idx, e.detail.config);
                                                                                }}
                                                                            ></flows-llm-config-editor>
                                                                        </div>
                                                                    </details>
                                                                `,
                                                            )}
                                                        </div>
                                                    `}
                                          </div>
                                      </div>
                                  `
                                : ''}
                            <div class="field">
                                <platform-field
                                    type="number"
                                    mode=${fieldMode}
                                    .label=${this.t('llm_config_editor.top_p')}
                                    .hint=${this._hint('top_p')}
                                    .placeholder=${this.t('llm_config_editor.placeholder_top_p')}
                                    .value=${this._readNumberField('top_p')}
                                    @change=${this.readOnly
                                        ? nothing
                                        : (e: CustomEvent) => this._onNumberField('top_p', e.detail.value)}
                                ></platform-field>
                            </div>
                            <div class="field">
                                <platform-field
                                    type="integer"
                                    mode=${fieldMode}
                                    .label=${this.t('llm_config_editor.top_k')}
                                    .hint=${this._hint('top_k')}
                                    .placeholder=${this.t('llm_config_editor.placeholder_top_k')}
                                    .value=${this._readNumberField('top_k')}
                                    @change=${this.readOnly
                                        ? nothing
                                        : (e: CustomEvent) => this._onNumberField('top_k', e.detail.value)}
                                ></platform-field>
                            </div>
                            <div class="field">
                                <platform-field
                                    type="number"
                                    mode=${fieldMode}
                                    .label=${this.t('llm_config_editor.frequency_penalty')}
                                    .hint=${this._hint('frequency_penalty')}
                                    .placeholder=${this.t('llm_config_editor.placeholder_frequency_penalty')}
                                    .value=${this._readNumberField('frequency_penalty')}
                                    @change=${this.readOnly
                                        ? nothing
                                        : (e: CustomEvent) => this._onNumberField('frequency_penalty', e.detail.value)}
                                ></platform-field>
                            </div>
                            <div class="field">
                                <platform-field
                                    type="number"
                                    mode=${fieldMode}
                                    .label=${this.t('llm_config_editor.presence_penalty')}
                                    .hint=${this._hint('presence_penalty')}
                                    .placeholder=${this.t('llm_config_editor.placeholder_presence_penalty')}
                                    .value=${this._readNumberField('presence_penalty')}
                                    @change=${this.readOnly
                                        ? nothing
                                        : (e: CustomEvent) => this._onNumberField('presence_penalty', e.detail.value)}
                                ></platform-field>
                            </div>
                            <div class="field">
                                <platform-field
                                    type="integer"
                                    mode=${fieldMode}
                                    .label=${this.t('llm_config_editor.seed')}
                                    .hint=${this._hint('seed')}
                                    .placeholder=${this.t('llm_config_editor.placeholder_seed')}
                                    .value=${this._readNumberField('seed')}
                                    @change=${this.readOnly
                                        ? nothing
                                        : (e: CustomEvent) => this._onNumberField('seed', e.detail.value)}
                                ></platform-field>
                            </div>
                            <div class="field">
                                <platform-field
                                    type="enum"
                                    mode=${fieldMode}
                                    .label=${this.t('llm_config_editor.reasoning_effort')}
                                    .hint=${this._hint('reasoning_effort')}
                                    .value=${reasoning}
                                    .config=${{ values: reasoningEnumValues }}
                                    @change=${this.readOnly
                                        ? nothing
                                        : (e: CustomEvent) => this._onString('reasoning_effort', typeof e.detail.value === 'string' ? e.detail.value : '')}
                                ></platform-field>
                            </div>
                            ${this.readOnly || linnexLlm
                                ? ''
                                : html`
                                      <div class="field full extra">
                                          <p class="extra">${this.t('llm_config_editor.merge_layers_hint')}</p>
                                      </div>
                                  `}
                            ${linnexLlm || (!provider && !cfg.extra_request_body)
                                ? ''
                                : html`
                                      <div class="field full extra">
                                          <span class="extra-label-wrap">
                                              <span>${this.t('llm_config_editor.extra_request_body')}</span>
                                              <platform-help-hint
                                                  .text=${this.t('llm_config_editor.extra_request_body_hint')}
                                              ></platform-help-hint>
                                          </span>
                                          <platform-json-editor validate-json .showToolbar=${false}
                                              .value=${extraJson}
                                              .readonly=${this.readOnly}
                                              @change=${this.readOnly
                                                  ? nothing
                                                  : (e: CustomEvent) => {
                                                      if (e.detail && 'parsed' in e.detail) {
                                                          this._onJson('extra_request_body', e.detail.parsed);
                                                      }
                                                  }}
                                          ></platform-json-editor>
                                      </div>
                                  `}
                        </div>
                    </details>
                </div>
            </div>
        `;
    }
}

customElements.define('flows-llm-config-editor', FlowsLlmConfigEditor);
