/**
 * office-catalog-semantic-search-results — Google-like SERP for catalog semantic search.
 */

import { renderSearchPassage, searchPassageStyles } from '@platform/lib/components/search-passage.js';
import { html, css } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-empty-state.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';

export class OfficeCatalogSemanticSearchResults extends PlatformElement {
    static i18nNamespace = 'documents';

    static override properties: PropertyDeclarations = {
        items: { type: Array },
        loading: { type: Boolean },
        partial: { type: Boolean },
        failed: { type: Boolean },
        searched: { type: Number },
        query: { type: String },
    }
    declare items: Record<string, unknown>[];
    declare loading: boolean;
    declare partial: boolean;
    declare query: string;
    declare failed: boolean;
    declare searched: number | null;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        searchPassageStyles,
        css`
            :host {
                display: block;
            }
            .results {
                padding-block-start: var(--space-2);
                display: flex;
                flex-direction: column;
                gap: var(--space-4);
            }
        `,
    ];

    constructor() {
        super();
        this.items = [];
        this.loading = false;
        this.partial = false;
        this.query = '';
    }

    private _openResult(item: Record<string, unknown>) {
        if (!item || typeof item !== 'object') {
            return;
        }
        const fileId = typeof item.file_id === 'string' ? item.file_id : '';
        if (fileId.length === 0) {
            throw new Error('office-catalog-semantic-search-results: file_id required');
        }
        this.emit('result-open', { fileId });
    }

    private _context(item: Record<string, unknown>): string {
        const catalog = typeof item.catalog_title === 'string' ? item.catalog_title : '';
        const page = item.page;
        if (typeof page !== 'number') return catalog;
        const location = typeof item.line === 'number'
            ? this.t('semantic_search.location', { page, line: item.line })
            : this.t('search_passage.page', { page }, 'platform');
        return [catalog, location].filter(Boolean).join(' · ');
    }

    private _snippet(item: Record<string, unknown>, query: string) {
        const text = typeof item.snippet === 'string' ? item.snippet : '';
        if (typeof item.line !== 'number') return text;
        const start = text.toLowerCase().indexOf(query.toLowerCase());
        if (start < 0) return text;
        const end = start + query.length;
        return html`${text.slice(0, start)}<mark>${text.slice(start, end)}</mark>${text.slice(end)}`;
    }

    override render(): TemplateResult {
        if (this.loading) {
            return html`<platform-empty-state loading></platform-empty-state>`;
        }
        if (this.failed) {
            return html`<platform-empty-state icon="search" title=${this.t('semantic_search.failed')}></platform-empty-state>`;
        }
        const items = Array.isArray(this.items) ? this.items : [];
        const query = typeof this.query === 'string' ? this.query.trim() : '';
        if (query.length === 0) {
            return html`<platform-empty-state icon="search" title=${this.t('semantic_search.empty_query')}></platform-empty-state>`;
        }
        if (items.length === 0 && !this.partial) {
            return html`<platform-empty-state icon="search" title=${this.t('semantic_search.no_results')}></platform-empty-state>`;
        }
        return html`
            <div class="results">
                ${typeof this.searched === 'number' ? html`<div class="result-meta" role="status">${this.t('semantic_search.counts', { files: this.searched, hits: items.length })}</div>` : ''}
                ${this.partial ? html`<div class="result-meta" role="status">${this.t('semantic_search.partial')}</div>` : ''}
                ${items.map(item => renderSearchPassage(this, {
                    title: typeof item.title === 'string' ? item.title : '',
                    context: this._context(item),
                    content: this._snippet(item, query),
                    score: item.score,
                    onOpen: () => this._openResult(item),
                }))}
            </div>
        `;
    }
}

customElements.define('office-catalog-semantic-search-results', OfficeCatalogSemanticSearchResults);
