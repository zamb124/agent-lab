/**
 * graph-search-pill — поиск + режим (text/semantic/hybrid) + minScore + view-mode
 * (influence/related/path) для граф-страницы.
 *
 * Композиционный child-компонент: эмитит DOM-события `search-input`, `search-clear`,
 * `search-submit`, `search-mode-change`, `min-score-change`, `mode-change`, `refresh`.
 */

import { graphControls, graphSlider, graphFrame } from '../styles/graph-controls.styles.js';
import './graph-actions.js';
import '@platform/lib/components/platform-segmented-control.js';
import '@platform/lib/components/platform-modal-search-field.js';
import { html, css } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-icon.js';
import type {
    CSSResultGroup,
    PropertyDeclarations,
    TemplateResult,
} from 'lit';

import '@platform/lib/components/platform-price-chip.js';
import { ENTITY_RETRIEVAL_STAGES, SEARCH_MODES } from '../_helpers/entity-query.js';

function inputValue(event: Event): string {
    const input = event.target;
    if (!(input instanceof HTMLInputElement)) {
        throw new Error('graph-search-pill: input required');
    }
    return input.value;
}

export class NetworkleGraphSearchPill extends PlatformElement {
    static i18nNamespace = 'networkle';

    static override properties: PropertyDeclarations = {
        compact: { type: Boolean, reflect: true },
        query: { type: String },
        viewMode: { type: String, attribute: 'view-mode' },
        modes: { type: Array },
        searchMode: { type: String, attribute: 'search-mode' },
        minScore: { type: Number, attribute: 'min-score' },
    };
    declare compact: boolean;
    declare query: string;
    declare viewMode: string;
    declare modes: string[];
    declare searchMode: string;
    declare minScore: number;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        graphControls,
        graphSlider,
        css`
            :host {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                min-width: 0;
                pointer-events: none;
            }

            .pill {
                --price-chip-target: var(--graph-action-size, var(--control-height-dense));
                flex: none;
                width: clamp(16rem, 21cqi, 20rem);
                pointer-events: auto;
            }

            @media (pointer: coarse), (hover: none) {
                .pill { width: 20rem; }
            }

            .filter {
                flex: none;
                display: grid;
                gap: var(--space-2);
                pointer-events: auto;
            }
            .filter-label {
                font-size: var(--text-xs);
                font-weight: var(--font-semibold);
                color: var(--text-secondary);
            }
            :host(:not([compact])) .filter[slot="actions"] { width: max-content; }
            :host(:not([compact])) .filter[slot="actions"] .filter-label { display: none; }

            platform-segmented-control::part(group), .score-threshold {
                ${graphFrame}
                border-radius: var(--radius-full);
                min-height: var(--graph-bar-height);
            }
            platform-segmented-control::part(group) {
                width: 100%;
                justify-content: space-evenly;
            }
            .score-threshold {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                padding-inline: var(--space-3);
                color: var(--text-secondary);
                font-size: var(--text-xs);
                font-variant-numeric: tabular-nums;
                white-space: nowrap;
            }
            .score-threshold span { min-width: 6ch; text-align: end; }
            .score-threshold input {
                flex: 1;
                width: 5rem;
                --graph-track: var(--glass-border-medium);
            }
            :host([compact]) { flex-direction: column; align-items: stretch; }
            :host([compact]) .pill { width: 100%; }
            :host([compact]) .filter-label { display: none; }
            :host([compact]) .score-threshold::before { content: attr(title); }
            :host([compact]) .score-threshold input { min-width: 0; height: var(--graph-action-size); }
        `,
    ];

    constructor() {
        super();
        this.compact = false;
        this.query = '';
        this.viewMode = 'influence';
        this.modes = ['influence', 'related', 'path'];
        this.searchMode = 'hybrid';
        this.minScore = 0.0;
    }

    _onInput(e: CustomEvent<{ value: string }>) {
        this.emit('search-input', { query: e.detail.value });
    }

    _onKeydown(e: KeyboardEvent) {
        if (e.key === 'Escape') {
            this.emit('search-clear');
        }
        if (e.key === 'Enter') {
            this.emit('search-submit');
        }
    }

    _onMinScoreChange(e: Event) {
        this.emit('min-score-change', { minScore: parseFloat(inputValue(e)) });
    }

    _onClear() {
        this.emit('search-clear');
    }

    _onRefresh() {
        this.emit('refresh');
    }

    private modeGroup(
        label: string,
        selected: string,
        items: { value: string; label: string }[],
        eventName: 'mode-change' | 'search-mode-change',
    ): TemplateResult {
        return html`
            <div class="filter" slot="actions">
                <span class="filter-label">${label}</span>
                <platform-segmented-control density="compact" ?full-width=${this.compact} aria-label=${label}
                    .value=${selected} .items=${items}
                    @change=${(event: CustomEvent<{ value: string }>) => this.emit(eventName, { mode: event.detail.value })}
                ></platform-segmented-control>
            </div>
        `;
    }

    private renderFilters(): TemplateResult {
        const scoreLabel = this.t('graph.search_min_score');
        return html`
            ${this.modeGroup(this.t('graph.view_mode_label'), this.viewMode,
                this.modes.map(value => ({ value, label: this.t(`graph.view_mode_${value}`) })), 'mode-change')}
            ${this.modeGroup(this.t('graph.search_mode_label'), this.searchMode,
                SEARCH_MODES.map(value => ({ value, label: this.t(`entities.search_modes.${value}`) })), 'search-mode-change')}
            <div class="filter" slot="actions">
                <span class="filter-label">${scoreLabel}</span>
                <label class="score-threshold" title=${scoreLabel}>
                    <input class="slider" type="range" aria-label=${scoreLabel} min="0" max="1" step="0.05"
                        .value=${String(this.minScore)} @input=${this._onMinScoreChange} />
                    <span>≥ ${Math.round(this.minScore * 100)}%</span>
                </label>
            </div>
        `;
    }

    override render(): TemplateResult {
        const hasQuery = this.query.trim().length > 0;
        const actionLabel = this.t(hasQuery ? 'graph.search_clear' : 'graph.search_refresh_graph');

        return html`
            <platform-modal-search-field class="pill" layout="fill"
                .value=${this.query}
                .placeholder=${this.t('graph.search_placeholder_short')}
                @change=${this._onInput}
                @keydown=${this._onKeydown}
            >
                <platform-price-chip slot="suffix" action="retrieval" compact
                    ?text-only=${this.searchMode === 'text'} .retrieval=${ENTITY_RETRIEVAL_STAGES}></platform-price-chip>
                <button slot="suffix" class="btn ghost graph-action" type="button" title=${actionLabel}
                    aria-label=${actionLabel} @click=${hasQuery ? this._onClear : this._onRefresh}>
                    <platform-icon name=${hasQuery ? 'close' : 'refresh'} size="16"></platform-icon>
                </button>
            </platform-modal-search-field>
            ${this.compact ? this.renderFilters() : html`
                <networkle-graph-actions>${this.renderFilters()}</networkle-graph-actions>
            `}
        `;
    }
}

customElements.define('networkle-graph-search-pill', NetworkleGraphSearchPill);
