/**
 * Поиск по базе знаний: по тексту страниц или по смыслу.
 *
 * Два канала разведены явным переключателем, а не «умным» режимом: текстовый
 * поиск находит точные формулировки, смысловой — близкие по значению
 * страницы, и пользователь сам выбирает, что ему нужно сейчас.
 */

import '@platform/lib/components/platform-price-chip.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-modal-search-field.js';
import { html, css } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import type { OpController } from '@platform/lib/base/use-resource.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

interface WikiSearchHit {
    wiki_page_id?: unknown;
    title?: unknown;
    snippet?: unknown;
    [key: string]: unknown;
}
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/platform-empty-state.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-segmented-control.js';

function missingAsEmpty(value: unknown): string {
    if (value === undefined || value === null) return '';
    return String(value);
}

function searchHits(value: unknown): WikiSearchHit[] {
    if (!isPlainRecord(value)) {
        throw new Error('wiki search: result.items required');
    }
    const rawItems = value.items;
    if (!Array.isArray(rawItems)) {
        throw new Error('wiki search: result.items required');
    }
    const items: WikiSearchHit[] = [];
    for (const row of rawItems) {
        if (!isPlainRecord(row)) {
            throw new Error('wiki search: hit must be an object');
        }
        const hit: WikiSearchHit = {};
        for (const [key, field] of Object.entries(row)) hit[key] = field;
        items.push(hit);
    }
    return items;
}


const MODE_LEXICAL = 'lexical';
const MODE_SEMANTIC = 'semantic';
const SEARCH_DEBOUNCE_MS = 250;
const RESULT_LIMIT = 30;

export class WikiSearchPage extends PlatformPage {
    static i18nNamespace = 'wiki';

    declare _query: string;
    declare _mode: string;
    declare _items: WikiSearchHit[];
    private _timer: number | null;
    private _seq: number;
    private _search: OpController;

    static override properties = {
        _query: { state: true },
        _mode: { state: true },
        _items: { state: true },
    };

    static override styles = [
        PlatformPage.styles,
        css`
            :host {
                display: block;
                height: 100%;
                overflow-y: auto;
            }

            .wrap {
                padding: var(--island-page-inset);
            }


            .search-modes {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-2);
                margin: var(--space-3) 0 var(--space-4);
            }

            .search-modes platform-price-chip { align-self: stretch; }

            .count {
                margin-bottom: var(--space-2);
                color: var(--text-tertiary);
                font-size: var(--text-xs);
            }

            .hit {
                display: block;
                width: 100%;
                padding: var(--space-3);
                border: none;
                border-radius: var(--radius-md);
                background: transparent;
                color: var(--text-primary);
                font-family: inherit;
                text-align: left;
                cursor: pointer;
            }

            .hit:hover {
                background: var(--wiki-surface-muted);
            }

            .hit-title {
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
            }

            .hit-snippet {
                margin-top: 2px;
                color: var(--text-secondary);
                font-size: var(--text-xs);
                overflow-wrap: anywhere;
            }

        `,
    ];

    constructor() {
        super();
        this._query = '';
        this._mode = MODE_LEXICAL;
        this._items = [];
        this._timer = null;
        this._seq = 0;
        this._search = this.useOp('wiki/search');
    }

    override disconnectedCallback() {
        super.disconnectedCallback();
        if (this._timer !== null) {
            clearTimeout(this._timer);
            this._timer = null;
        }
    }

    private _onInput(event: CustomEvent<{ value: string }>) {
        this._query = event.detail.value;
        this._schedule();
    }

    private _onModeChange(event: CustomEvent<{ value?: unknown }>) {
        this._mode = missingAsEmpty(event.detail.value);
        this._schedule();
    }

    private _schedule() {
        if (this._timer !== null) {
            clearTimeout(this._timer);
        }
        this._timer = window.setTimeout(() => {
            this._timer = null;
            void this._run();
        }, SEARCH_DEBOUNCE_MS);
    }

    private async _run(): Promise<void> {
        const query = this._query.trim();
        if (query === '') {
            this._items = [];
            return;
        }
        this._seq += 1;
        const seq = this._seq;
        const result = await this._search.run({ query, mode: this._mode, limit: RESULT_LIMIT });
        // Ответ на прошлый префикс не должен подменять текущую выдачу.
        if (seq !== this._seq) {
            return;
        }
        if (result === null) {
            this._items = [];
            return;
        }
        this._items = searchHits(result);
    }

    private _modeOptions() {
        return [
            { value: MODE_LEXICAL, label: this.t('search.mode_lexical') },
            { value: MODE_SEMANTIC, label: this.t('search.mode_semantic') },
        ];
    }

    override render() {
        return html`
            <div class="wrap">
                <page-header .title=${this.t('search.title')}></page-header>
                <platform-modal-search-field
                    layout="fill" data-wiki-search-input
                    .placeholder=${this.t('search.placeholder')}
                    .value=${this._query}
                    @change=${this._onInput}
                ></platform-modal-search-field>
                <div class="search-modes">
                    <platform-segmented-control
                        density="compact"
                        .value=${this._mode}
                        .items=${this._modeOptions()}
                        @change=${(event: CustomEvent<{ value?: unknown }>) => this._onModeChange(event)}
                    ></platform-segmented-control>
                    <platform-price-chip action="retrieval"
                        .retrieval=${this._mode === MODE_LEXICAL ? {semantic: false, rerank: false} : undefined}
                    ></platform-price-chip>
                </div>

                ${this._renderResults()}
            </div>
        `;
    }

    private _renderResults() {
        if (this._query.trim() === '') {
            return html`<platform-empty-state icon="search" hint=${this.t('search.hint')}></platform-empty-state>`;
        }
        if (this._search.busy && this._items.length === 0) {
            return html`<platform-empty-state loading></platform-empty-state>`;
        }
        if (this._items.length === 0) {
            return html`<platform-empty-state icon="search" hint=${this.t('search.empty')}></platform-empty-state>`;
        }
        return html`
            <div class="count">${this.t('search.results_count', { count: this._items.length })}</div>
            ${this._items.map((hit) => html`
                <button
                    class="hit"
                    type="button"
                    data-wiki-hit=${hit.wiki_page_id}
                    @click=${() => this.navigate('wiki_page', { pageId: missingAsEmpty(hit.wiki_page_id) })}
                >
                    <div class="hit-title">${hit.title === '' ? this.t('page.untitled') : hit.title}</div>
                    ${hit.snippet === '' ? '' : html`<div class="hit-snippet">${hit.snippet}</div>`}
                </button>
            `)}
        `;
    }
}

customElements.define('wiki-search-page', WikiSearchPage);
