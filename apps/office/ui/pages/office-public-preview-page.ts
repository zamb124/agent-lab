/**
 * OfficePublicPreviewPage — anonymous preview по /documents/p/:token.
 */

import { responsiveColumns } from '@platform/lib/styles/shared/grid.styles.js';
import { html, css } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { pageTitleStyles } from '@platform/lib/styles/shared/page-title.styles.js';
import '@platform/lib/components/platform-document-viewer-host.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/platform-empty-state.js';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import type { OpController } from '@platform/lib/base/use-resource.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

interface PublicResolveResult {
    resource_kind?: string;
    title?: string;
    [key: string]: unknown;
}

interface PublicOpenConfig {
    file_id?: string;
    [key: string]: unknown;
}

interface PublicCatalogItem {
    file_id?: string;
    title?: string;
    [key: string]: unknown;
}

function isPublicResolve(value: unknown): value is PublicResolveResult {
    return isPlainRecord(value);
}

function isPublicOpenConfig(value: unknown): value is PublicOpenConfig {
    return isPlainRecord(value);
}

function isPublicCatalogItem(value: unknown): value is PublicCatalogItem {
    return isPlainRecord(value);
}

function catalogItems(value: unknown): PublicCatalogItem[] {
    if (!isPlainRecord(value) || !Array.isArray(value.items)) {
        return [];
    }
    const rows: PublicCatalogItem[] = [];
    for (const item of value.items) {
        if (!isPublicCatalogItem(item)) {
            throw new Error('office-public-preview: catalog item must be an object');
        }
        rows.push(item);
    }
    return rows;
}

export class OfficePublicPreviewPage extends PlatformPage {
    static i18nNamespace = 'documents';

    static override properties: PropertyDeclarations = {
        token: { type: String },
        _errorKey: { state: true },
        _resolve: { state: true },
        _openConfig: { state: true },
        _catalogItems: { state: true },
    }
    declare token: string;
    declare _errorKey: string;
    declare _resolve: PublicResolveResult | null;
    declare _openConfig: PublicOpenConfig | null;
    declare _catalogItems: PublicCatalogItem[];
    private _publicResolve: OpController;

    private get _loading(): boolean {
        return this._publicResolve.busy || this._publicOpen.busy
            || this._publicCatalogItems.busy || this._publicCatalogBindingOpen.busy;
    }
    private _publicOpen: OpController;
    private _publicCatalogItems: OpController;
    private _publicCatalogBindingOpen: OpController;

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        pageTitleStyles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                width: 100%;
                height: 100%;
                min-height: 0;
                background: transparent;
            }
            .head {
                display: flex;
                align-items: center;
                gap: var(--space-3);
                padding: var(--island-page-inset);
                border-bottom: 1px solid var(--glass-border-subtle);
                background: var(--glass-solid-medium);
            }
            .head platform-icon { flex-shrink: 0; }
            h1.title {
                min-width: 0;
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }
            .body {
                flex: 1;
                min-height: 0;
                display: flex;
                flex-direction: column;
            }
            .catalog-grid {
                display: grid;
                ${responsiveColumns('auto-fill', 220)}
                gap: var(--space-3);
                padding: var(--island-page-inset);
            }
            .catalog-item {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                padding: var(--space-3);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-lg);
                background: var(--glass-solid-subtle);
                cursor: pointer;
                text-align: left;
            }
            .catalog-item:hover {
                background: var(--glass-solid-medium);
            }
            .viewer-shell {
                flex: 1;
                min-height: 0;
            }
            .status {
                padding: var(--island-page-inset);
                color: var(--text-secondary);
            }
            .error {
                padding: var(--island-page-inset);
                color: var(--error);
            }
            @media (max-width: 767px) {
                .head,
                .catalog-grid,
                .status,
                .error {
                    padding: var(--island-page-inset);
                }
            }
        `,
    ];

    constructor() {
        super();
        this.token = '';
        this._errorKey = '';
        this._resolve = null;
        this._openConfig = null;
        this._catalogItems = [];
        this._publicResolve = this.useOp('office/public_resolve');
        this._publicOpen = this.useOp('office/public_open');
        this._publicCatalogItems = this.useOp('office/public_catalog_items');
        this._publicCatalogBindingOpen = this.useOp('office/public_catalog_binding_open');
    }

    override willUpdate(changed: PropertyValues): void {
        super.willUpdate(changed);
        if (changed.has('token')) {
            void this._load();
        }
    }

    private async _load(): Promise<void> {
        const token = this.token.trim();
        this._errorKey = '';
        this._openConfig = null;
        this._catalogItems = [];
        if (token.length === 0) {
            this._errorKey = 'public_preview.invalidToken';
            return;
        }
        const resolve = await this._publicResolve.run({ token });
        if (!isPublicResolve(resolve)) {
            this._errorKey = 'public_preview.notFound';
            return;
        }
        this._resolve = resolve;
        if (resolve.resource_kind === 'catalog') {
            this._catalogItems = catalogItems(await this._publicCatalogItems.run({ token }));
            return;
        }
        const openConfig = await this._publicOpen.run({ token });
        if (!isPublicOpenConfig(openConfig)) {
            this._errorKey = 'public_preview.openFailed';
            return;
        }
        this._openConfig = openConfig;
    }

    private async _openFileItem(item: PublicCatalogItem) {
        const token = this.token.trim();
        if (typeof item.file_id !== 'string' || item.file_id.length === 0) return;
        if (token.length === 0) return;
        const openConfig = await this._publicCatalogBindingOpen.run({
            token,
            fileId: item.file_id,
        });
        if (!isPublicOpenConfig(openConfig)) {
            this._errorKey = 'public_preview.openFailed';
            return;
        }
        this._openConfig = openConfig;
    }

    override render(): TemplateResult {
        const title = this._resolve && typeof this._resolve.title === 'string'
            ? this._resolve.title
            : this.t('public_preview.title');
        return html`
            <div class="head">
                <platform-icon name="doc-detail" size="32"></platform-icon>
                <h1 class="title">${title}</h1>
            </div>
            <div class="body">
                ${this._loading ? html`<platform-empty-state loading></platform-empty-state>` : ''}
                ${this._errorKey ? html`<div class="error">${this.t(this._errorKey)}</div>` : ''}
                ${!this._loading && !this._errorKey && this._resolve && this._resolve.resource_kind === 'catalog'
                    ? html`
                        <div class="catalog-grid">
                            ${this._catalogItems.map((item: PublicCatalogItem) => html`
                                <button class="catalog-item" type="button" @click=${() => this._openFileItem(item)}>
                                    <platform-icon name="file" size="24"></platform-icon>
                                    <span>${item.title}</span>
                                </button>
                            `)}
                        </div>
                        ${this._catalogItems.length === 0
                            ? html`<platform-empty-state icon="folder" title=${this.t('public_preview.catalogEmpty')}></platform-empty-state>`
                            : ''}
                    `
                    : ''}
                ${this._openConfig ? html`
                    <div class="viewer-shell">
                        <platform-document-viewer-host
                            .fileId=${this._openConfig.file_id}
                            .openConfig=${this._openConfig}
                        >
                            <platform-spinner slot="loading"></platform-spinner>
                        </platform-document-viewer-host>
                    </div>
                ` : ''}
            </div>
        `;
    }
}

customElements.define('office-public-preview-page', OfficePublicPreviewPage);
