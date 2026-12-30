/**
 * office-file-toolbar — single-row explorer toolbar.
 */

import '@platform/lib/components/platform-button.js';
import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { surfaceActionStyles } from '@platform/lib/styles/shared/button.styles.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-segmented-control.js';
import '@platform/lib/components/platform-price-chip.js';
import { retrievalOverrides } from '@platform/lib/rag/pack_search_request_options.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/fields/platform-field.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';

export class OfficeFileToolbar extends PlatformElement {
    static i18nNamespace = 'documents';

    static override properties: PropertyDeclarations = {
        pageTitle: { type: String, attribute: 'page-title' },
        searchQuery: { type: String, attribute: 'search-query' },
        searchMode: { type: String, attribute: 'search-mode' },
        selectionSearch: { type: Boolean, attribute: "selection-search" },
        contentSearchAvailable: { type: Boolean, attribute: 'content-search-available' },
        searchOptions: { attribute: false },
        semanticSearchAvailable: { type: Boolean, attribute: 'semantic-search-available' },
        viewMode: { type: String, attribute: 'view-mode' },
        actionsDisabled: { type: Boolean, attribute: 'actions-disabled' },
        showBreadcrumbs: { type: Boolean, attribute: 'show-breadcrumbs' },
        breadcrumbs: { type: Array },
    };
    declare pageTitle: string;
    declare searchQuery: string;
    declare searchMode: string;
    declare selectionSearch: boolean;
    declare contentSearchAvailable: boolean;
    declare semanticSearchAvailable: boolean;
    declare searchOptions: Record<string, unknown>;
    declare viewMode: string;
    declare actionsDisabled: boolean;
    declare showBreadcrumbs: boolean;
    declare breadcrumbs: Record<string, unknown>[];

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        surfaceActionStyles,
        css`
            .toolbar { margin-bottom: 0; }
            .upload-tools { display: inline-flex; gap: var(--space-1); align-items: center; }
            .upload-tools platform-price-chip { margin: 0; }
            :host {
                display: block;
                min-height: var(--documents-explorer-toolbar-height);
                container-type: inline-size;
            }
            .breadcrumbs {
                display: flex;
                overflow: hidden;
                align-items: center;
                gap: var(--space-1);
                margin: 0;
                min-height: var(--space-5);
            }
            .crumb {
                flex: 0 1 auto;
                min-width: 0;
                border: none;
                background: transparent;
                color: var(--text-secondary);
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
                cursor: pointer;
                padding: 0;
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
            }
            .crumb.current {
                color: var(--text-primary);
                font-weight: var(--font-bold);
                cursor: default;
            }
            .crumb-sep { color: var(--text-tertiary); }
            .tools {
                display: flex;
                align-items: center;
                gap: var(--space-2);
            }
            .view-toggle::part(group) {
                padding: 0;
                gap: 0;
                border: 0;
            }
            .search-wrap {
                flex: 1 1 12rem;
                min-width: 0;
                max-width: 28rem;
            }
            .search-field { display: block; min-width: 0; width: 100%; }
            .search-mode-segment { flex: none; }
            @container (min-width: 768px) {
                .tools:has(.search-mode-segment) { width: min(38cqi, 28rem); }
            }
            .search-wrap:has(.search-mode-segment) {
                display: flex;
                gap: var(--space-2);
                align-items: center;
            }
            @container (max-width: 28rem) {
                .search-wrap:has(.search-mode-segment) {
                    height: auto;
                    flex-direction: column;
                    align-items: stretch;
                }
                .search-mode-segment::part(group) { margin-inline: auto; }
            }
            @container (max-width: 767px) {
                .search-wrap { max-width: none; }
            }
        `,
    ];

    constructor() {
        super();
        this.pageTitle = '';
        this.searchQuery = '';
        this.searchMode = 'files';
        this.contentSearchAvailable = false;
        this.semanticSearchAvailable = false;
        this.searchOptions = {};
        this.viewMode = 'list';
        this.actionsDisabled = false;
        this.showBreadcrumbs = false;
        this.breadcrumbs = [];
    }

    private _onBreadcrumbClick(crumb: Record<string, unknown>) {
        if (!crumb || typeof crumb !== 'object') return;
        if (crumb.current === true) return;
        this.emit('breadcrumb-navigate', { crumb });
    }

    private _onSearchChange(e: CustomEvent<{ value?: unknown }>) {
        const value = e.detail && typeof e.detail.value === 'string' ? e.detail.value : '';
        this.emit('search-change', { searchQuery: value });
    }

    private _setSearchMode(mode: string) {
        if (mode !== 'files' && mode !== 'literal' && mode !== 'semantic') return;
        if (mode === 'semantic' && this.semanticSearchAvailable !== true) return;
        this.emit('search-mode-change', { searchMode: mode });
    }

    private _setView(mode: string) {
        if (mode !== 'list' && mode !== 'grid') return;
        this.emit('view-change', { viewMode: mode });
    }

    private _upload() { this.emit('upload'); }
    private _createEmpty() { this.emit('create-empty'); }
    private _refresh() {
        this.emit('refresh');
    }
    override render(): TemplateResult {
        const crumbs = Array.isArray(this.breadcrumbs) ? this.breadcrumbs : [];
        const showIndexing = this.semanticSearchAvailable && !this.actionsDisabled;
        const upload = html`
            <platform-button slot=${showIndexing ? nothing : 'actions'} variant="primary" icon="upload" density="compact"
                ?icon-only=${showIndexing} aria-label=${this.t('list.upload')} ?disabled=${this.actionsDisabled}
                @click=${this._upload}></platform-button>
        `;
        return html`
            <page-header class="toolbar" .title=${this.pageTitle}>
                ${this.showBreadcrumbs && crumbs.length > 1 ? html`
                    <nav slot="breadcrumbs" class="breadcrumbs" aria-label=${this.t('breadcrumbs.aria')}>
                        ${crumbs.map((crumb: Record<string, unknown>, index: number) => html`
                            ${index > 0 ? html`<span class="crumb-sep">/</span>` : null}
                            <button
                                class="crumb ${crumb.current ? 'current' : ''}"
                                type="button"
                                aria-label=${typeof crumb.ariaLabel === 'string' && crumb.ariaLabel.length > 0
                                    ? crumb.ariaLabel
                                    : crumb.label}
                                ?disabled=${crumb.current === true}
                                @click=${() => this._onBreadcrumbClick(crumb)}
                            >
                                ${crumb.label}
                            </button>
                        `)}
                    </nav>
                ` : nothing}
                <div slot="tools" class="tools">
                <slot name="catalog"></slot>
                <div class="search-wrap">
                    <platform-field
                        class="search-field"
                        type="string"
                        input-type="search"
                        pill-density="dense"
                        mode="edit"
                        .placeholder=${this.searchMode === 'files' ? this.t('toolbar.searchPlaceholder') :
                            this.searchMode === 'literal' ? this.t(this.selectionSearch ? 'toolbar.selectionPlaceholder' : 'toolbar.literalPlaceholder') : this.t(this.selectionSearch ? 'toolbar.semanticSelectionPlaceholder' : 'toolbar.semanticPlaceholder')}
                        .value=${this.searchQuery}
                        @change=${this._onSearchChange}
                    >
                        ${this.semanticSearchAvailable && this.contentSearchAvailable ? html`
                            <platform-price-chip slot="suffix" action="retrieval" compact
                                ?text-only=${this.searchMode !== 'semantic'}
                                .retrieval=${retrievalOverrides(this.searchOptions)}></platform-price-chip>` : nothing}
                    </platform-field>
                        ${this.contentSearchAvailable ? html`
                            <platform-segmented-control class="search-mode-segment" density="compact"
                                aria-label=${this.t('toolbar.searchModeAria')}
                                .value=${this.searchMode}
                                .items=${[
                                    { value: 'files', label: this.t('toolbar.searchModeFiles') },
                                    { value: 'literal', label: this.t('toolbar.searchModeLiteral') },
                                    ...(this.semanticSearchAvailable ? [{ value: 'semantic', label: this.t('toolbar.searchModeSemantic') }] : []),
                                ]}
                                @change=${(e: CustomEvent<{ value: string }>) => this._setSearchMode(e.detail.value)}
                            ></platform-segmented-control>
                        ` : nothing}
                </div>
                </div>
                ${showIndexing ? html`
                    <div slot="actions" class="upload-tools">
                        <platform-price-chip action="indexing" compact></platform-price-chip>
                        ${upload}
                    </div>
                ` : nothing}
                ${this.searchMode === 'files' ? html`
                    <platform-segmented-control slot="actions" class="view-toggle" density="dense" icon-only
                        aria-label=${this.t('toolbar.viewToggleAria')}
                        .value=${this.viewMode}
                        .items=${[
                            { value: 'list', label: this.t('view.list'), icon: 'list' },
                            { value: 'grid', label: this.t('view.grid'), icon: 'apps' },
                        ]}
                        @change=${(e: CustomEvent<{ value: string }>) => this._setView(e.detail.value)}
                    ></platform-segmented-control>
                ` : nothing}
                ${showIndexing ? nothing : upload}
                <platform-button slot="actions" variant="secondary" icon="plus" density="compact"
                    aria-label=${this.t('list.newEmpty')} ?disabled=${this.actionsDisabled}
                    @click=${this._createEmpty}></platform-button>
                <platform-button slot="more" icon="refresh" aria-label=${this.t('toolbar.refresh')}
                    @click=${this._refresh}></platform-button>
            </page-header>
        `;
    }
}

customElements.define('office-file-toolbar', OfficeFileToolbar);
