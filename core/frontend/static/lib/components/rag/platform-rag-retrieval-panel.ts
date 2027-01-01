/**
 * platform-rag-retrieval-panel — переиспользуемая панель advanced RAG retrieval overrides.
 */

import { responsiveColumns } from '../../styles/shared/grid.styles.js';
import '../platform-price-chip.js';
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../../platform-element/index.js';
import { isPlainRecord } from '../../events/payload.js';

function isFieldChange(event: Event): event is CustomEvent<{ value?: unknown }> {
    return event instanceof CustomEvent;
}
import '../fields/platform-field.js';
import { defaultRetrievalPanelValue, retrievalStages } from '../../rag/pack_search_request_options.js';

const RETRIEVAL_MODE_VALUES = Object.freeze(['platform', 'hybrid', 'semantic', 'lexical']);

export class PlatformRagRetrievalPanel extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        value: { type: Object },
        platformDefaults: { type: Object },
        disabled: { type: Boolean },
        showPlatformDefaultsToggle: { type: Boolean, attribute: 'show-platform-defaults-toggle' },
        compact: { type: Boolean },
    };
    declare value: Record<string, unknown>;
    declare platformDefaults: Record<string, unknown> | null;
    declare disabled: boolean;
    declare showPlatformDefaultsToggle: boolean;
    declare compact: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
            }
            .panel {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
            }
            .panel.compact {
                gap: var(--space-2);
            }
            .title {
                font-size: var(--text-sm);
                font-weight: var(--font-semibold);
                color: var(--text-secondary);
            }
            .grid {
                display: grid;
                ${responsiveColumns('auto-fill', 200)}
                gap: var(--space-3);
            }
            .grid.compact {
                ${responsiveColumns('auto-fill', 160)}
                gap: var(--space-2);
            }
        `,
    ];

    constructor() {
        super();
        this.value = defaultRetrievalPanelValue();
        this.platformDefaults = null;
        this.disabled = false;
        this.showPlatformDefaultsToggle = true;
        this.compact = false;
    }

    _panelValue(): Record<string, unknown> {
        if (this.value && typeof this.value === 'object' && !Array.isArray(this.value)) {
            return { ...defaultRetrievalPanelValue(), ...this.value };
        }
        return defaultRetrievalPanelValue();
    }

    _defaults(): Record<string, unknown> | null {
        if (this.platformDefaults && typeof this.platformDefaults === 'object' && !Array.isArray(this.platformDefaults)) {
            return this.platformDefaults;
        }
        return null;
    }

    _placeholderNumber(key: string): string {
        const defaults = this._defaults();
        if (defaults) {
            const raw = defaults[key];
            if (typeof raw === 'number' && Number.isFinite(raw)) {
                return String(raw);
            }
        }
        return this.t('rag_retrieval_panel.placeholder_platform_default');
    }

    _defaultRetrievalMode(): 'hybrid' | 'semantic' | 'lexical' | null {
        const defaults = this._defaults();
        if (!defaults) {
            return null;
        }
        const channels = defaults.channels;
        if (!isPlainRecord(channels)) {
            return null;
        }
        const semantic = channels.semantic === true;
        const lexical = channels.lexical === true;
        if (semantic && lexical) {
            return 'hybrid';
        }
        if (lexical) {
            return 'lexical';
        }
        if (semantic) {
            return 'semantic';
        }
        return null;
    }

    _inheritLabel(baseLabel: string, display: string | null | undefined): string {
        if (typeof display !== 'string' || display.length === 0) {
            return baseLabel;
        }
        return this.t('rag_retrieval_panel.inherit_effective', { value: display });
    }

    _emitValue(next: Record<string, unknown>): void {
        this.dispatchEvent(new CustomEvent('change', {
            detail: { value: next },
            bubbles: true,
            composed: true,
        }));
    }

    _onFieldChange(e: Event, field: string, normalize: (ev: CustomEvent<{ value?: unknown }>) => unknown): void {
        e.stopPropagation();
        if (!isFieldChange(e)) {
            throw new Error('platform-rag-retrieval-panel: field change must be a CustomEvent');
        }
        this._patch(field, normalize(e));
    }

    _patch(field: string, rawValue: unknown): void {
        const current = this._panelValue();
        if (this.disabled || (this.showPlatformDefaultsToggle && current.usePlatformDefaults === true
            && field !== 'usePlatformDefaults') || current[field] === rawValue) return;
        const next = { ...current, [field]: rawValue };
        this._emitValue(next);
    }

    _retrievalModeEnumConfig(): { values: { value: string; label: string }[] } {
        const defaultMode = this._defaultRetrievalMode();
        const platformLabel = this._inheritLabel(
            this.t('rag_retrieval_panel.retrieval_mode_platform'),
            defaultMode ? this.t(`rag_retrieval_panel.retrieval_mode_${defaultMode}`) : null,
        );
        return {
            values: RETRIEVAL_MODE_VALUES.map((mode) => ({
                value: mode,
                label: mode === 'platform'
                    ? platformLabel
                    : this.t(`rag_retrieval_panel.retrieval_mode_${mode}`),
            })),
        };
    }

    _rerankEnumConfig(): { values: { value: string; label: string }[] } {
        const defaults = this._defaults();
        let rerankDisplay: string | null = null;
        if (defaults && typeof defaults.rerank === 'boolean') {
            rerankDisplay = defaults.rerank
                ? this.t('rag_retrieval_panel.rerank_enabled')
                : this.t('rag_retrieval_panel.rerank_disabled');
        }
        return {
            values: [
                {
                    value: '',
                    label: this._inheritLabel(
                        this.t('rag_retrieval_panel.rerank_inherit'),
                        rerankDisplay,
                    ),
                },
                { value: 'true', label: this.t('rag_retrieval_panel.rerank_enabled') },
                { value: 'false', label: this.t('rag_retrieval_panel.rerank_disabled') },
            ],
        };
    }

    override render(): TemplateResult {
        const panel = this._panelValue();
        const disabledByDefaults = this.showPlatformDefaultsToggle && panel.usePlatformDefaults === true;
        const fieldsDisabled = this.disabled || disabledByDefaults;
        const panelClass = this.compact ? 'panel compact' : 'panel';
        const gridClass = this.compact ? 'grid compact' : 'grid';

        return html`
            <div class=${panelClass}>
                <div class="title">${this.t('rag_retrieval_panel.title')}<platform-price-chip action="retrieval"
                    .retrieval=${retrievalStages(panel, this._defaults())}></platform-price-chip></div>
                ${this.showPlatformDefaultsToggle ? html`
                    <platform-field
                        type="boolean"
                        mode="edit"
                        .label=${this.t('rag_retrieval_panel.platform_defaults')}
                        .value=${panel.usePlatformDefaults === true}
                        ?disabled=${this.disabled}
                        @change=${(e: Event) => this._onFieldChange(e, 'usePlatformDefaults', (ev: CustomEvent<{ value?: unknown }>) => ev.detail && ev.detail.value === true)}
                    ></platform-field>
                ` : ''}
                <div class=${gridClass}>
                    <platform-field
                        type="enum"
                        mode="edit"
                        .label=${this.t('rag_retrieval_panel.retrieval_mode')}
                        .hint=${this.t('rag_retrieval_panel.hint_retrieval_mode')}
                        .value=${typeof panel.retrievalMode === 'string' ? panel.retrievalMode : 'platform'}
                        .config=${this._retrievalModeEnumConfig()}
                        ?disabled=${fieldsDisabled}
                        @change=${(e: Event) => this._onFieldChange(e, 'retrievalMode', (ev: CustomEvent<{ value?: unknown }>) => (
                            ev.detail && typeof ev.detail.value === 'string' ? ev.detail.value : 'platform'
                        ))}
                    ></platform-field>
                    <platform-field
                        type="string"
                        mode="edit"
                        .label=${this.t('rag_retrieval_panel.rrf_k')}
                        .hint=${this.t('rag_retrieval_panel.hint_rrf_k')}
                        .value=${typeof panel.rrfK === 'string' ? panel.rrfK : ''}
                        .placeholder=${this._placeholderNumber('rrf_k')}
                        ?disabled=${fieldsDisabled}
                        @change=${(e: Event) => this._onFieldChange(e, 'rrfK', (ev: CustomEvent<{ value?: unknown }>) => (
                            ev.detail && typeof ev.detail.value === 'string' ? ev.detail.value : ''
                        ))}
                    ></platform-field>
                    <platform-field
                        type="string"
                        mode="edit"
                        .label=${this.t('rag_retrieval_panel.per_channel_top_k')}
                        .hint=${this.t('rag_retrieval_panel.hint_per_channel_top_k')}
                        .value=${typeof panel.perChannelTopK === 'string' ? panel.perChannelTopK : ''}
                        .placeholder=${this._placeholderNumber('per_channel_top_k')}
                        ?disabled=${fieldsDisabled}
                        @change=${(e: Event) => this._onFieldChange(e, 'perChannelTopK', (ev: CustomEvent<{ value?: unknown }>) => (
                            ev.detail && typeof ev.detail.value === 'string' ? ev.detail.value : ''
                        ))}
                    ></platform-field>
                    <platform-field
                        type="enum"
                        mode="edit"
                        .label=${this.t('rag_retrieval_panel.rerank')}
                        .hint=${this.t('rag_retrieval_panel.hint_rerank')}
                        .value=${typeof panel.rerank === 'string' ? panel.rerank : ''}
                        .config=${this._rerankEnumConfig()}
                        ?disabled=${fieldsDisabled}
                        @change=${(e: Event) => this._onFieldChange(e, 'rerank', (ev: CustomEvent<{ value?: unknown }>) => (
                            ev.detail && typeof ev.detail.value === 'string' ? ev.detail.value : ''
                        ))}
                    ></platform-field>
                    <platform-field
                        type="string"
                        mode="edit"
                        .label=${this.t('rag_retrieval_panel.rerank_max_candidates')}
                        .hint=${this.t('rag_retrieval_panel.hint_rerank_max_candidates')}
                        .value=${typeof panel.rerankMaxCandidates === 'string' ? panel.rerankMaxCandidates : ''}
                        .placeholder=${this._placeholderNumber('rerank_max_candidates')}
                        ?disabled=${fieldsDisabled}
                        @change=${(e: Event) => this._onFieldChange(e, 'rerankMaxCandidates', (ev: CustomEvent<{ value?: unknown }>) => (
                            ev.detail && typeof ev.detail.value === 'string' ? ev.detail.value : ''
                        ))}
                    ></platform-field>
                    <platform-field
                        type="string"
                        mode="edit"
                        .label=${this.t('rag_retrieval_panel.freshness_weight')}
                        .hint=${this.t('rag_retrieval_panel.hint_freshness_weight')}
                        .value=${typeof panel.freshnessWeight === 'string' ? panel.freshnessWeight : ''}
                        .placeholder=${this._placeholderNumber('freshness_weight')}
                        ?disabled=${fieldsDisabled}
                        @change=${(e: Event) => this._onFieldChange(e, 'freshnessWeight', (ev: CustomEvent<{ value?: unknown }>) => (
                            ev.detail && typeof ev.detail.value === 'string' ? ev.detail.value : ''
                        ))}
                    ></platform-field>
                    <platform-field
                        type="string"
                        mode="edit"
                        .label=${this.t('rag_retrieval_panel.freshness_half_life_days')}
                        .hint=${this.t('rag_retrieval_panel.hint_freshness_half_life_days')}
                        .value=${typeof panel.freshnessHalfLifeDays === 'string' ? panel.freshnessHalfLifeDays : ''}
                        .placeholder=${this._placeholderNumber('freshness_half_life_days')}
                        ?disabled=${fieldsDisabled}
                        @change=${(e: Event) => this._onFieldChange(e, 'freshnessHalfLifeDays', (ev: CustomEvent<{ value?: unknown }>) => (
                            ev.detail && typeof ev.detail.value === 'string' ? ev.detail.value : ''
                        ))}
                    ></platform-field>
                </div>
            </div>
        `;
    }
}

customElements.define('platform-rag-retrieval-panel', PlatformRagRetrievalPanel);
