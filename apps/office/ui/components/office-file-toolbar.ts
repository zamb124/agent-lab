/**
 * office-file-toolbar — single-row explorer toolbar.
 */

import { menuItem } from '@platform/lib/styles/shared/action-menu.styles.js';
import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { buttonStyles } from '@platform/lib/styles/shared/button.styles.js';
import '@platform/lib/components/layout/page-header.js';
import {
    documentsControlHostStyles,
    documentsToolbarControlStyles,
} from '../styles/documents-controls.styles.js';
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
        semanticSearchAvailable: { type: Boolean, attribute: 'semantic-search-available' },
        viewMode: { type: String, attribute: 'view-mode' },
        actionsDisabled: { type: Boolean, attribute: 'actions-disabled' },
        showBreadcrumbs: { type: Boolean, attribute: 'show-breadcrumbs' },
        breadcrumbs: { type: Array },
    }
    declare pageTitle: string;
    declare searchQuery: string;
    declare searchMode: string;
    declare selectionSearch: boolean;
    declare contentSearchAvailable: boolean;
    declare semanticSearchAvailable: boolean;
    declare viewMode: string;
    declare actionsDisabled: boolean;
    declare showBreadcrumbs: boolean;
    declare breadcrumbs: Record<string, unknown>[];
;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        buttonStyles,
        documentsControlHostStyles,
        documentsToolbarControlStyles,
        css`
            .toolbar { margin-bottom: 0; }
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
            .overflow-item { ${menuItem} }
            .command platform-icon { display: none; }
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
                .search-wrap .search-mode-btn { flex: 1; }
            }
            @container (max-width: 767px) {
                .search-wrap { max-width: none; }
                .command span { display: none; }
                .command platform-icon { display: inline-flex; }
                .toolbar .command {
                    width: var(--page-header-action-size);
                    padding: 0;
                }
                .view-toggle {
                    --documents-explorer-control-height: var(--page-header-action-size);
                }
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
                    ></platform-field>
                        ${this.contentSearchAvailable ? html`
                            <div
                                class="search-mode-segment"
                                role="group"
                                aria-label=${this.t('toolbar.searchModeAria')}
                                @click=${(e: Event) => e.stopPropagation()}
                            >
                                <button
                                    type="button"
                                    class="search-mode-btn ${this.searchMode === 'files' ? 'active' : ''}"
                                    aria-pressed="${this.searchMode === 'files'}"
                                    @click=${() => this._setSearchMode('files')}
                                >
                                    ${this.t('toolbar.searchModeFiles')}
                                </button>
                                <button
                                    type="button"
                                    class="search-mode-btn ${this.searchMode === 'literal' ? 'active' : ''}"
                                    aria-pressed="${this.searchMode === 'literal'}"
                                    @click=${() => this._setSearchMode('literal')}
                                >
                                    ${this.t('toolbar.searchModeLiteral')}
                                </button>
                                ${this.semanticSearchAvailable ? html`
                                <button
                                    type="button"
                                    class="search-mode-btn ${this.searchMode === 'semantic' ? 'active' : ''}"
                                    aria-pressed="${this.searchMode === 'semantic'}"
                                    @click=${() => this._setSearchMode('semantic')}
                                >
                                    ${this.t('toolbar.searchModeSemantic')}
                                </button>
                                ` : nothing}
                            </div>
                        ` : nothing}
                </div>
                </div>
                ${this.searchMode === 'files' ? html`
                <div slot="actions" class="view-toggle" role="group" aria-label=${this.t('toolbar.viewToggleAria')}>
                    <button
                        class="view-btn ${this.viewMode === 'list' ? 'active' : ''}"
                        type="button"
                        title=${this.t('view.list')}
                        @click=${() => this._setView('list')}
                    >
                        <platform-icon name="list" size="16"></platform-icon>
                    </button>
                    <button
                        class="view-btn ${this.viewMode === 'grid' ? 'active' : ''}"
                        type="button"
                        title=${this.t('view.grid')}
                        @click=${() => this._setView('grid')}
                    >
                        <platform-icon name="apps" size="16"></platform-icon>
                    </button>
                </div>
                ` : ''}
                <button slot="actions" class="btn btn-primary command" type="button"
                    title=${this.t('list.upload')} aria-label=${this.t('list.upload')}
                    ?disabled=${this.actionsDisabled} @click=${this._upload}>
                    <platform-icon name="upload" size="16"></platform-icon>
                    <span>${this.t('list.upload')}</span>
                </button>
                <button slot="actions" class="btn command" type="button"
                    title=${this.t('list.newEmpty')} aria-label=${this.t('list.newEmpty')}
                    ?disabled=${this.actionsDisabled} @click=${this._createEmpty}>
                    <platform-icon name="plus" size="16"></platform-icon>
                    <span>${this.t('list.newEmpty')}</span>
                </button>
                <button slot="more" class="overflow-item" type="button" @click=${this._refresh}>
                    <platform-icon name="refresh" size="16"></platform-icon>
                    ${this.t('toolbar.refresh')}
                </button>
            </page-header>
        `;
    }
}

customElements.define('office-file-toolbar', OfficeFileToolbar);
