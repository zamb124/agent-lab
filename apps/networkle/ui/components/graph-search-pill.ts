/**
 * graph-search-pill — поиск + режим (text/semantic/hybrid) + minScore + view-mode
 * (influence/related/path) для граф-страницы.
 *
 * Композиционный child-компонент: эмитит DOM-события `search-input`, `search-clear`,
 * `search-submit`, `search-mode-change`, `min-score-change`, `mode-change`, `refresh`.
 */

import { compactGraphPanel } from '../styles/networkle-shared.styles.js';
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
        query: { type: String },
        viewMode: { type: String, attribute: 'view-mode' },
        modes: { type: Array },
        searchMode: { type: String, attribute: 'search-mode' },
        minScore: { type: Number, attribute: 'min-score' },
    };
    declare query: string;
    declare viewMode: string;
    declare modes: string[];
    declare searchMode: string;
    declare minScore: number;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: flex;
                align-items: center;
                flex-wrap: wrap;
                gap: 8px;
                pointer-events: none;
            }

            :host {
                --graph-control-height: var(--control-height-compact);
            }

            .pill {
                width: 244px;
                max-width: 100%;
                pointer-events: auto;
            }

            .pill-icon-btn {
                width: 32px;
                height: 32px;
                border: none;
                background: transparent;
                color: var(--text-secondary);
                cursor: pointer;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                flex-shrink: 0;
            }

            .pill-icon-btn:hover { color: var(--text-primary); }

            .mode-pills {
                display: flex;
                align-items: center;
                gap: 4px;
                pointer-events: auto;
            }

            .mode-pill {
                display: inline-flex;
                align-items: center;
                height: var(--graph-control-height);
                box-sizing: border-box;
                padding: 0 12px;
                border-radius: 999px;
                border: 1px solid var(--glass-border-subtle);
                background: var(--glass-solid-subtle);
                backdrop-filter: blur(6px);
                color: var(--text-secondary);
                font-size: 12px;
                cursor: pointer;
                transition: background 0.14s, color 0.14s;
            }

            .mode-pill:hover {
                background: var(--glass-solid-medium);
                color: var(--text-primary);
            }

            .mode-pill.active {
                background: var(--accent-subtle);
                border-color: var(--accent);
                color: var(--text-primary);
            }

            .search-mode-toggle {
                display: flex;
                align-items: center;
                gap: 2px;
                height: var(--graph-control-height);
                box-sizing: border-box;
                pointer-events: auto;
                background: var(--glass-solid-subtle);
                border: 1px solid var(--glass-border-subtle);
                border-radius: 999px;
                padding: 2px;
                backdrop-filter: blur(6px);
            }

            .search-mode-btn {
                display: inline-flex;
                align-items: center;
                padding: 4px 9px;
                border-radius: 999px;
                border: none;
                background: transparent;
                color: var(--text-secondary);
                font-size: 11px;
                cursor: pointer;
                transition: background 0.14s, color 0.14s;
            }

            .search-mode-btn:hover {
                color: var(--text-primary);
                background: var(--glass-solid-medium);
            }

            .search-mode-btn.active {
                background: var(--accent-subtle);
                color: var(--text-primary);
            }

            .score-threshold {
                display: flex;
                align-items: center;
                gap: 6px;
                height: var(--graph-control-height);
                box-sizing: border-box;
                pointer-events: auto;
                background: var(--glass-solid-subtle);
                border: 1px solid var(--glass-border-subtle);
                border-radius: 999px;
                padding: 0 12px;
                backdrop-filter: blur(6px);
            }

            .score-threshold-label {
                font-size: 11px;
                color: var(--text-secondary);
                white-space: nowrap;
                min-width: 30px;
                text-align: right;
            }

            .score-threshold input[type="range"] { width: 72px; }

            @media (max-width: 1199px) {
                .pill { width: 204px; }
            }

            ${compactGraphPanel(css`
                :host { --graph-control-height: var(--platform-bottom-nav-tap-target); }
                .pill, .mode-pills, .search-mode-toggle, .score-threshold { width: 100%; }
                .score-threshold { order: 1; }
                .score-threshold::before { content: attr(title); font-size: var(--text-xs); color: var(--text-secondary); }
                .score-threshold input[type="range"] { flex: 1; min-width: 0; height: 100%; accent-color: var(--accent); }
                .mode-pill, .search-mode-btn {
                    flex: 1;
                    justify-content: center;
                    padding: 0 var(--space-1);
                    font-size: var(--text-sm);
                    min-height: var(--graph-control-height);
                }
                .search-mode-toggle { height: auto; }
                .pill-icon-btn { width: var(--platform-bottom-nav-tap-target); height: var(--platform-bottom-nav-tap-target); }
            `)}
        `,
    ];

    constructor() {
        super();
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

    _onSearchModeChange(mode: string) {
        this.emit('search-mode-change', { mode });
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

    _onModeChange(mode: string) {
        this.emit('mode-change', { mode });
    }

    override render(): TemplateResult {
        const hasQuery = this.query.trim().length > 0;

        return html`
            <platform-modal-search-field class="pill" layout="fill"
                .value=${this.query}
                .placeholder=${this.t('graph.search_placeholder_short')}
                @change=${this._onInput}
                @keydown=${this._onKeydown}
            >
                <platform-price-chip slot="suffix" action="retrieval" compact
                    ?text-only=${this.searchMode === 'text'} .retrieval=${ENTITY_RETRIEVAL_STAGES}></platform-price-chip>
                ${hasQuery
                    ? html`<button slot="suffix" class="pill-icon-btn" type="button" title=${this.t('graph.search_clear')} @click=${this._onClear}>
                        <platform-icon name="close" size="16"></platform-icon>
                    </button>`
                    : html`<button slot="suffix" class="pill-icon-btn" type="button" title=${this.t('graph.search_refresh_graph')} @click=${this._onRefresh}>
                        <platform-icon name="refresh" size="16"></platform-icon>
                    </button>`
                }
            </platform-modal-search-field>
            <div class="score-threshold" title=${this.t('graph.search_min_score')}>
                <input
                    type="range"
                    aria-label=${this.t('graph.search_min_score')}
                    min="0"
                    max="1"
                    step="0.05"
                    .value=${String(this.minScore)}
                    @input=${this._onMinScoreChange}
                />
                <span class="score-threshold-label">≥ ${Math.round(this.minScore * 100)}%</span>
            </div>
            <div class="search-mode-toggle">
                ${SEARCH_MODES.map((mode) => html`
                    <button
                        class="search-mode-btn ${this.searchMode === mode ? 'active' : ''}"
                        type="button"
                        aria-pressed=${String(this.searchMode === mode)}
                        title=${this.t(`graph.search_mode_${mode}`)}
                        @click=${() => this._onSearchModeChange(mode)}
                    >${this.t(`entities.search_modes.${mode}`)}</button>
                `)}
            </div>
            <div class="mode-pills">
                ${this.modes.map((mode) => html`
                    <button
                        class="mode-pill ${this.viewMode === mode ? 'active' : ''}"
                        type="button"
                        aria-pressed=${String(this.viewMode === mode)}
                        @click=${() => this._onModeChange(mode)}
                    >${this.t(`graph.view_mode_${mode}`)}</button>
                `)}
            </div>
        `;
    }
}

customElements.define('networkle-graph-search-pill', NetworkleGraphSearchPill);
