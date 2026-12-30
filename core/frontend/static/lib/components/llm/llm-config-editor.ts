/**
 * <platform-llm-config-editor> — единый core-компонент конфигурации LLM-провайдера.
 *
 * Настройки компании по capability. Провайдеры и модели поступают из каталога компании.
 *
 * API свойств:
 *   .config           = { provider, api_key, base_url, folder_id, extra_request_headers, model, ... }
 *                       — текущее значение, эмитится через 'change' { config }.
 *   .capability       = строка.
 *   .providerCatalog  = [{ value, label, kind, custom_id?, models?, tooltip_key? }].
 *   .platformModel    = string | null   — платформенная модель только для чтения.
 *   .costOrigin       = 'platform' | 'company' | null.
 *   .keyMasked        = string | null   — текущий замаскированный ключ ('**** abcd').
 *   .clearable        = boolean         — показывать кнопку «Сбросить override».
 *   .readOnly         = boolean.
 *
 * Events:
 *   - 'change'          { config }
 *   - 'clear-override'  {} — родитель шлёт DELETE для capability.
 */

import '../platform-price-chip.js';
import { companyQuotes, providerBadge } from '../../utils/company-prices.js';
import { modelOptionBadge } from './model-registry.js';
import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-button.js';

import { availableFirst, catalogChoice, catalogChoices, flowUIText } from '../../flow-ui/utils/text.js';
import {
    catalogOption, completeFallbacks, fallbackDrafts, LINNEX_LLM_FREE_MODEL, LINNEX_LLM_PROVIDER,
    matchesFallbackPayer, modelEnumConfig, stepRoute, usesCompanyConnection, type FallbackDraft,
} from './model-choice.js';

interface ProviderModelOption {
    value?: unknown;
    label?: unknown;
    dimension?: unknown;
    mrl_output_dimension?: unknown;
}

interface ProviderCatalogItem {
    value?: string;
    label?: string;
    kind?: string;
    custom_id?: string;
    models?: Array<string | ProviderModelOption>;
    tooltip_key?: string;
    byok_allowed?: boolean;
}

type FieldChangeDetail = { value?: unknown };

function textOrEmpty(value: unknown): string {
    return typeof value === 'string' ? value : '';
}

function blankToNull(value: string): string | null {
    return value.length === 0 ? null : value;
}

function isRecord(value: unknown): value is Record<string, unknown> {
    return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isProviderModelOption(item: unknown): item is ProviderModelOption {
    return isRecord(item);
}

export class PlatformLlmConfigEditor extends PlatformElement {
    static i18nNamespace = 'frontend';

    static override properties: PropertyDeclarations = {
        config: { type: Object },
        capability: { type: String },
        providerCatalog: { type: Array },
        providerFixed: { type: Boolean },
        platformModel: { type: String },
        costOrigin: { type: String },
        keyMasked: { type: String },
        clearable: { type: Boolean },
        readOnly: { type: Boolean },
    };
    declare config: Record<string, unknown>;
    declare capability: string;
    declare providerCatalog: ProviderCatalogItem[];
    declare providerFixed: boolean;
    declare platformModel: string | null;
    declare costOrigin: string | null;
    declare keyMasked: string | null;
    declare clearable: boolean;
    declare readOnly: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host { display: block; container-type: inline-size; min-width: 0; width: 100%; box-sizing: border-box; }
            .row { display: flex; flex-direction: column; gap: var(--space-3); width: 100%; min-width: 0; }
            .header {
                display: flex; align-items: center; justify-content: space-between; gap: var(--space-3);
                margin-bottom: var(--space-2);
            }
            .actions { display: flex; gap: var(--space-2); align-items: center; }
            .help { color: var(--text-tertiary); font-size: var(--text-xs); }
            .fallback-policy {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
                padding: var(--space-3);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-lg);
                background: var(--glass-solid-subtle);
                min-width: 0;
            }
            .fallback-head {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-3);
                min-width: 0;
            }
            .fallback-title {
                font-size: var(--text-xs);
                font-weight: 700;
                letter-spacing: 0;
                text-transform: uppercase;
                color: var(--text-secondary);
            }
            .fallback-list {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
                min-width: 0;
            }
            .fallback-item {
                display: flex;
                align-items: flex-start;
                gap: var(--space-2);
                min-width: 0;
            }
            .fallback-grid {
                display: grid;
                grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
                gap: var(--space-2);
                flex: 1;
                min-width: 0;
            }
            .fallback-actions {
                display: flex;
                align-items: center;
                gap: var(--space-1);
                flex-shrink: 0;
                padding-top: 2px;
            }
            .fallback-empty {
                color: var(--text-tertiary);
                font-size: var(--text-sm);
            }
            @container (max-width: 560px) {
                .fallback-item { flex-direction: column; }
                .fallback-grid { grid-template-columns: 1fr; width: 100%; }
                .fallback-actions { padding-top: 0; }
            }
        `,
    ];

    constructor() {
        super();
        this.config = {};
        this.capability = '';
        this.providerCatalog = [];
        this.providerFixed = false;
        this.platformModel = '';
        this.costOrigin = null;
        this.keyMasked = null;
        this.clearable = false;
        this.readOnly = false;
    }

    _isLinnexLlmProvider(value: unknown): boolean {
        return value === LINNEX_LLM_PROVIDER;
    }

    _isEmbeddingCapability(): boolean {
        return this.capability === 'embedding';
    }

    _supportsFallbackPolicy(): boolean {
        const provider = typeof this.config?.provider === 'string' ? this.config.provider : '';
        return (
            (
                this.capability.startsWith('llm_')
                || this.capability === 'image_gen'
                || this.capability === 'image_edit'
            )
            && provider.length > 0
        );
    }

    _emitChange(patch: Record<string, unknown>): void {
        if (this.config === undefined || this.config === null) {
            throw new Error('platform-llm-config-editor: config required');
        }
        const next = { ...this.config, ...patch };
        this.config = next;
        this.dispatchEvent(new CustomEvent('change', { detail: { config: next }, bubbles: true, composed: true }));
    }

    _onProviderChange(e: CustomEvent<FieldChangeDetail>): void {
        if (!e.detail || typeof e.detail.value !== 'string') {
            throw new Error('platform-llm-config-editor: provider change expects detail.value string');
        }
        const value = e.detail.value;
        const currentProvider = textOrEmpty(this.config?.provider);
        const patch: Record<string, unknown> = { provider: value };
        if (this.readOnly || this.providerFixed || value === currentProvider
            || !this._providerEnumConfig().values.some(item => item.value === value && !item.disabledReason)) return;
        // Provider-specific settings and credentials must never follow a new destination.
        patch.api_key = null;
        patch.base_url = null;
        patch.folder_id = null;
        patch.extra_request_headers = null;
        patch.fallback_models = [];
        patch.voice = null;
        patch.language = null;
        patch.sample_rate = null;
        patch.model = null;
        patch.dimension = null;
        patch.mrl_output_dimension = null;
        this._emitChange(patch);
    }

    _onApiKeyChange(e: CustomEvent<FieldChangeDetail>): void {
        if (!e.detail || typeof e.detail.value !== 'string') {
            throw new Error('platform-llm-config-editor: api_key change expects detail.value string');
        }
        this._emitChange({ api_key: blankToNull(e.detail.value) });
    }

    _onBaseUrlChange(e: CustomEvent<FieldChangeDetail>): void {
        if (!e.detail || typeof e.detail.value !== 'string') {
            throw new Error('platform-llm-config-editor: base_url change expects detail.value string');
        }
        this._emitChange({ base_url: blankToNull(e.detail.value) });
    }

    _onModelChange(e: CustomEvent<FieldChangeDetail>): void {
        if (!e.detail || typeof e.detail.value !== 'string') {
            throw new Error('platform-llm-config-editor: model change expects detail.value string');
        }
        const value = blankToNull(e.detail.value);
        const provider = textOrEmpty(this.config?.provider);
        if (value !== null && !this._modelOptionsForProvider(provider).some(item => item.value === value && !item.disabledReason)) return;
        const patch: Record<string, unknown> = { model: value };
        if (this._isEmbeddingCapability()) {
            const selected = this._selectedProviderModels()
                .find((item): item is ProviderModelOption =>
                    isProviderModelOption(item) && item.value === value);
            if (selected) {
                patch.dimension = Number.isFinite(selected.dimension) ? selected.dimension : null;
                patch.mrl_output_dimension = Number.isFinite(selected.mrl_output_dimension)
                    ? selected.mrl_output_dimension
                    : null;
            }
        }
        this._emitChange(patch);
    }

    _onDimensionChange(e: CustomEvent<FieldChangeDetail>): void {
        if (!e.detail || (e.detail.value !== null && typeof e.detail.value !== 'number')) {
            throw new Error('platform-llm-config-editor: embedding dimension expects numeric detail.value');
        }
        this._emitChange({ dimension: e.detail.value === null || e.detail.value === 0 ? null : e.detail.value });
    }

    _onMrlOutputDimensionChange(e: CustomEvent<FieldChangeDetail>): void {
        if (!e.detail || (e.detail.value !== null && typeof e.detail.value !== 'number')) {
            throw new Error('platform-llm-config-editor: embedding mrl_output_dimension expects numeric detail.value');
        }
        this._emitChange({ mrl_output_dimension: e.detail.value === null || e.detail.value === 0 ? null : e.detail.value });
    }

    _onClear(): void {
        this.dispatchEvent(new CustomEvent('clear-override', { detail: {}, bubbles: true, composed: true }));
    }

    _catalog(): ProviderCatalogItem[] {
        return Array.isArray(this.providerCatalog) ? this.providerCatalog : [];
    }

    private readonly session = this.select(s => s.auth);
    private readonly prices = this.useOp('frontend/billing_quotes');

    private get priceAction() {
        return this.capability.startsWith('voice_') ? this.capability.slice(6)
            : this.capability === 'embedding' || this.capability === 'rerank' ? this.capability : 'model';
    }

    private _payment(provider: string, model?: string) {
        const ownKey = provider === this.config?.provider && this.costOrigin === 'company';
        const action = this.priceAction;
        if (action === 'model' || ownKey || usesCompanyConnection(provider)) {
            return modelOptionBadge(provider, this.platformLocale, ownKey);
        }
        const snapshot = companyQuotes(this.session.value, this.prices.lastResult);
        return providerBadge(snapshot, action, provider, this.platformLocale, key => this.t(key, null, 'billing'), model);
    }

    _providerEnumConfig() {
        return {
            values: catalogChoices(this._catalog().map(catalogOption), this.platformLocale)
                .map(item => ({ ...item, badge: this._payment(item.value) })),
            disabledGroup: flowUIText(this.platformLocale, 'model_locked_group'),
        };
    }

    _selectedProviderCatalogItem(): ProviderCatalogItem | null {
        const provider = typeof this.config?.provider === 'string' ? this.config.provider : '';
        const found = this._catalog().find((p) => p && p.value === provider);
        return found === undefined ? null : found;
    }

    _selectedProviderModels(): Array<string | ProviderModelOption> {
        const provider = typeof this.config?.provider === 'string' ? this.config.provider : '';
        return this._providerModelsFor(provider);
    }

    _providerModelsFor(provider: string): Array<string | ProviderModelOption> {
        const selected = this._catalog().find((p) => p && p.value === provider);
        return Array.isArray(selected?.models) ? selected.models : [];
    }

    _modelOptionsForProvider(provider: string) {
        return catalogChoices(this._providerModelsFor(provider).map(catalogOption), this.platformLocale)
            .map(item => ({ ...item, badge: this._payment(provider, item.value) }));
    }

    _fallbackModels(): FallbackDraft[] {
        return fallbackDrafts(this.config?.fallback_models);
    }

    _updateFallbackModels(items: FallbackDraft[]): void {
        this._emitChange({ fallback_models: items.length ? items : null });
    }

    private _fallbackProviders() {
        return this._catalog().map(item => {
            const option = catalogChoice(catalogOption(item), this.platformLocale);
            if (option.disabledReason || matchesFallbackPayer(option.value, this.costOrigin === 'company')) return option;
            return { ...option, disabledReason: flowUIText(this.platformLocale, 'model_same_payer') };
        }).sort(availableFirst);
    }

    _addFallbackModel(): void {
        const entries = this._fallbackModels();
        if (!this._fallbackProviders().some(item => !item.disabledReason) || !completeFallbacks(entries)) return;
        this._updateFallbackModels([...entries, {}]);
    }

    _removeFallbackModel(index: number): void {
        const next = this._fallbackModels();
        next.splice(index, 1);
        this._updateFallbackModels(next);
    }

    _moveFallbackModel(from: number, to: number): void {
        const next = this._fallbackModels();
        if (from < 0 || from >= next.length || to < 0 || to >= next.length) {
            return;
        }
        const [item] = next.splice(from, 1);
        if (!item) {
            return;
        }
        next.splice(to, 0, item);
        this._updateFallbackModels(next);
    }

    _onFallbackProviderChange(index: number, e: CustomEvent<FieldChangeDetail>): void {
        if (!e.detail || typeof e.detail.value !== 'string') {
            throw new Error('platform-llm-config-editor: fallback provider change expects detail.value string');
        }
        const provider = e.detail.value;
        const next = this._fallbackModels();
        if (!next[index] || next[index].provider === provider) return;
        if (!this._fallbackProviders().some(item => item.value === provider && !item.disabledReason)) return;
        next[index] = { provider };
        this._updateFallbackModels(next);
    }

    _onFallbackModelChange(index: number, e: CustomEvent<FieldChangeDetail>): void {
        if (!e.detail || typeof e.detail.value !== 'string') {
            throw new Error('platform-llm-config-editor: fallback model change expects detail.value string');
        }
        const next = this._fallbackModels();
        const provider = next[index]?.provider;
        if (!provider || !this._fallbackProviders().some(item => item.value === provider && !item.disabledReason)
            || !this._modelOptionsForProvider(provider).some(item => item.value === e.detail.value && !item.disabledReason)) return;
        next[index] = { ...next[index], model: e.detail.value };
        this._updateFallbackModels(next);
    }

    _providerHint(provider: string): string {
        if (this._isLinnexLlmProvider(provider)) {
            return this.t('settings_page.ai_providers.linnex_llms_provider_tooltip');
        }
        return '';
    }

    _modelHint(provider: string, model: unknown): string {
        if (this._isLinnexLlmProvider(provider) && model === LINNEX_LLM_FREE_MODEL) {
            return this.t('settings_page.ai_providers.linnex_llms_free_tooltip');
        }
        if (this.capability === 'voice_stt' || this.capability === 'voice_tts' || this.capability === 'voice_vad') {
            return this.t('settings_page.ai_providers.voice_model_help');
        }
        if (!this._isLinnexLlmProvider(provider) && !usesCompanyConnection(provider)) {
            return this.t('settings_page.ai_providers.model_required_help');
        }
        return this.t('settings_page.ai_providers.model_override_help');
    }

    _selectedEmbeddingModelOption(model: unknown): ProviderModelOption | null {
        if (!this._isEmbeddingCapability() || !model) {
            return null;
        }
        const found = this._selectedProviderModels()
            .find((item): item is ProviderModelOption =>
                isProviderModelOption(item) && item.value === model);
        return found === undefined ? null : found;
    }

    override render(): TemplateResult {
        const provider = typeof this.config?.provider === 'string' ? this.config.provider : '';
        const isCustom = usesCompanyConnection(provider);
        const isLinnexLlm = this._isLinnexLlmProvider(provider);
        const selectedProvider = this._selectedProviderCatalogItem();
        const byokAllowed = selectedProvider ? selectedProvider.byok_allowed !== false : true;
        const showByok = byokAllowed && !isCustom && !isLinnexLlm;
        const showFallbackPolicy = this._supportsFallbackPolicy();
        const modelValue = typeof this.config?.model === 'string' ? this.config.model : '';
        const disabledGroup = flowUIText(this.platformLocale, 'model_locked_group');
        const modelOptions = this._modelOptionsForProvider(provider);
        const hasModels = modelOptions.length > 0;
        const fallbackModels = this._fallbackModels();
        const fallbackProviderOptions = this._fallbackProviders();
        const embeddingModelOption = this._selectedEmbeddingModelOption(modelValue);
        const embeddingDimension = this.config && Number.isFinite(this.config.dimension)
            ? this.config.dimension
            : (embeddingModelOption && Number.isFinite(embeddingModelOption.dimension)
                ? embeddingModelOption.dimension
                : null);
        const embeddingMrlDimension = this.config && Number.isFinite(this.config.mrl_output_dimension)
            ? this.config.mrl_output_dimension
            : (embeddingModelOption && Number.isFinite(embeddingModelOption.mrl_output_dimension)
                ? embeddingModelOption.mrl_output_dimension
                : null);
        const priceAction = this.priceAction;
        return html`
            <div class="row" @change=${(event: Event) => event.stopPropagation()}>
                <div class="header">
                    <platform-price-chip draft .action=${priceAction} .provider=${provider} .model=${modelValue} .capability=${this.capability}
                        .modelRoute=${priceAction === 'model' ? stepRoute(provider, true) : undefined}
                        .external=${this.costOrigin === 'company'}></platform-price-chip>
                    <div class="actions">
                        ${this.clearable
                            ? html`<platform-button
                                  variant="ghost"
                                  ?disabled=${this.readOnly}
                                  @click=${this._onClear}
                              >${this.t('settings_page.ai_providers.clear_override')}</platform-button>`
                            : ''}
                    </div>
                </div>
                ${this.providerFixed ? html`<strong>${selectedProvider?.label || provider}</strong>` : html`<platform-field
                    type="enum"
                    mode="edit"
                    label=${this.t('settings_page.ai_providers.provider_label')}
                    .hint=${this._providerHint(provider)}
                    ?disabled=${this.readOnly}
                    .value=${provider}
                    .config=${this._providerEnumConfig()}
                    @change=${this._onProviderChange}
                ></platform-field>`}
                ${this.platformModel
                    ? html`
                          <platform-field
                              type="string"
                              mode="view"
                              label=${this.t('settings_page.ai_providers.platform_model_label')}
                              .value=${this.platformModel}
                          ></platform-field>
                          <small class="help">${this.t('settings_page.ai_providers.platform_model_help')}</small>
                      `
                    : ''}
                <platform-field
                    type="enum"
                    mode="edit"
                    label=${this.t('settings_page.ai_providers.model_override_label')}
                    .hint=${modelOptions.find(item => item.value === modelValue)?.disabledReason ?? this._modelHint(provider, modelValue)}
                    .value=${modelValue}
                    .config=${{ ...modelEnumConfig(provider, modelOptions), disabledGroup }}
                    ?disabled=${this.readOnly || !hasModels}
                    @change=${this._onModelChange}
                ></platform-field>
                ${provider && !hasModels ? html`
                    <small class="help" role="status">${this.t('settings_page.ai_providers.no_models')}</small>
                ` : ''}
                ${this._isEmbeddingCapability()
                    ? html`
                          <platform-field
                              type="number"
                              mode=${hasModels ? 'view' : 'edit'}
                              label=${this.t('settings_page.ai_providers.embedding_dimension_label')}
                              .value=${embeddingDimension}
                              ?disabled=${this.readOnly || hasModels}
                              @change=${this._onDimensionChange}
                          ></platform-field>
                          <platform-field
                              type="number"
                              mode=${hasModels ? 'view' : 'edit'}
                              label=${this.t('settings_page.ai_providers.embedding_mrl_dimension_label')}
                              .value=${embeddingMrlDimension}
                              ?disabled=${this.readOnly || hasModels}
                              @change=${this._onMrlOutputDimensionChange}
                          ></platform-field>
                          <small class="help">${this.t('settings_page.ai_providers.embedding_dimension_help')}</small>
                      `
                    : ''}
                ${showByok
                    ? html`
                          <platform-field
                              type="string"
                              input-type="password"
                              mode="edit"
                              label=${this.t('settings_page.ai_providers.api_key_label')}
                              .value=${textOrEmpty(this.config?.api_key)}
                              .placeholder=${textOrEmpty(this.keyMasked)}
                              ?disabled=${this.readOnly}
                              @change=${this._onApiKeyChange}
                          ></platform-field>
                          <small class="help">${this.t(this.keyMasked
                              ? 'settings_page.ai_providers.api_key_help'
                              : 'settings_page.ai_providers.api_key_new_help')}</small>
                          ${this.capability.startsWith('voice_') ? nothing : html`<platform-field
                              type="string"
                              input-type="url"
                              mode="edit"
                              label=${this.t('settings_page.ai_providers.base_url_label')}
                              .value=${textOrEmpty(this.config?.base_url)}
                              ?disabled=${this.readOnly}
                              @change=${this._onBaseUrlChange}
                          ></platform-field>`}
                      `
                    : ''}
                ${showFallbackPolicy
                    ? html`
                          <div class="fallback-policy">
                              <div class="fallback-head">
                                  <div class="fallback-title">
                                      ${this.t('settings_page.ai_providers.fallback_models_label')}
                                  </div>
                                  <platform-button icon="plus" aria-label=${this.t('settings_page.ai_providers.fallback_add')}
                                      variant="secondary"
                                      ?disabled=${this.readOnly || !fallbackProviderOptions.some(item => !item.disabledReason) || !completeFallbacks(fallbackModels)}
                                      @click=${this._addFallbackModel}
                                  >
                                      ${this.t('settings_page.ai_providers.fallback_add')}
                                  </platform-button>
                              </div>
                              ${fallbackModels.length === 0
                                  ? html`
                                        <div class="fallback-empty">
                                            ${this.t('settings_page.ai_providers.fallback_empty')}
                                        </div>
                                    `
                                  : html`
                                        <div class="fallback-list">
                                            ${fallbackModels.map((item, index) => {
                                                const selected = fallbackProviderOptions.find(option => option.value === item.provider);
                                                const fallbackOptions = item.provider && selected && !selected.disabledReason
                                                    ? this._modelOptionsForProvider(item.provider) : [];
                                                return html`
                                                    <div class="fallback-item">
                                                        <div class="fallback-grid">
                                                            <platform-field
                                                                type="enum"
                                                                mode="edit"
                                                                label=${this.t('settings_page.ai_providers.fallback_provider_label')}
                                                                .value=${item.provider ?? ''}
                                                                .config=${{ values: fallbackProviderOptions, disabledGroup, allowBlank: false }}
                                                                ?disabled=${this.readOnly}
                                                                @change=${(e: CustomEvent<FieldChangeDetail>) => this._onFallbackProviderChange(index, e)}
                                                            ></platform-field>
                                                            <platform-field
                                                                type="enum"
                                                                mode="edit"
                                                                label=${this.t('settings_page.ai_providers.fallback_model_label')}
                                                                .value=${item.model ?? ''}
                                                                .config=${{ values: fallbackOptions, disabledGroup, allowBlank: false }}
                                                                ?disabled=${this.readOnly || !fallbackOptions.length}
                                                                .hint=${!item.provider || selected?.disabledReason || fallbackOptions.length ? '' : this.t('settings_page.ai_providers.no_models')}
                                                                @change=${(e: CustomEvent<FieldChangeDetail>) => this._onFallbackModelChange(index, e)}
                                                            ></platform-field>
                                                        </div>
                                                        ${selected?.disabledReason ? html`<small role="status">${selected.disabledReason}</small>` : ''}
                                                        <div class="fallback-actions">
                                                            <platform-button
                                                                variant="ghost"
                                                                icon-only icon="chevron-up" aria-label=${this.t('settings_page.ai_providers.fallback_move_up')}
                                                                ?disabled=${this.readOnly || index === 0}
                                                                @click=${() => this._moveFallbackModel(index, index - 1)}
                                                            ></platform-button>
                                                            <platform-button
                                                                variant="ghost"
                                                                icon-only icon="chevron-down" aria-label=${this.t('settings_page.ai_providers.fallback_move_down')}
                                                                ?disabled=${this.readOnly || index === fallbackModels.length - 1}
                                                                @click=${() => this._moveFallbackModel(index, index + 1)}
                                                            ></platform-button>
                                                            <platform-button
                                                                variant="ghost"
                                                                icon-only icon="trash" aria-label=${this.t('settings_page.ai_providers.fallback_remove')}
                                                                ?disabled=${this.readOnly}
                                                                @click=${() => this._removeFallbackModel(index)}
                                                            ></platform-button>
                                                        </div>
                                                    </div>
                                                `;
                                            })}
                                        </div>
                                    `}
                          </div>
                          <small class="help">${this.t('settings_page.ai_providers.fallback_models_help')}</small>
                      `
                    : ''}
            </div>
        `;
    }
}

if (!customElements.get('platform-llm-config-editor')) {
    customElements.define('platform-llm-config-editor', PlatformLlmConfigEditor);
}
