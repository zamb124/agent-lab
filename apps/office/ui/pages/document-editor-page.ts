/**
 * OfficeDocumentEditorPage — immersive Paper Stage вокруг document viewer.
 *
 * Маршрут `/documents/edit/:fileId` (parameter → `.fileId` из OfficeApp).
 * Фабрика `office/document_editor_config` → JWT/DocsAPI →
 * `<platform-document-viewer-host>`. Sidebar shell скрыт на этом маршруте.
 */

import { html, css, nothing } from 'lit';
import { DocumentViewMode } from '@platform/lib/components/document-view-mode.js';
import { platformNamespaceHeader } from '@platform/lib/utils/platform-namespace-header.js';
import { documentLoading, documentLoadingStyles } from '@platform/lib/components/document-loading.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { OpController } from '@platform/lib/base/use-resource.js';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import '@platform/lib/components/platform-document-viewer-host.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-button.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';

const BAD_FILE_ID_PATTERNS = [/\//, /\.\./, /\.html?$/i, /^\s*$/];

function _isPlausibleFileId(id: unknown): id is string {
    if (typeof id !== 'string' || id.length === 0) return false;
    if (id.length > 256) return false;
    for (const pat of BAD_FILE_ID_PATTERNS) {
        if (pat.test(id)) return false;
    }
    return true;
}

export class OfficeDocumentEditorPage extends PlatformPage {
    static i18nNamespace = 'documents';

    static override properties: PropertyDeclarations = {
        fileId: { type: String },
        embedded: { type: Boolean },
        _editorError: { state: true },
        _dirty: { state: true },
    }
    declare fileId: string;
    declare embedded: boolean;
    declare _editorError: string;
    declare _dirty: boolean;
    private readonly mode = new DocumentViewMode(this);
    private readonly documents = this.useOp('office/documents');
    private readonly companyId = this.select(state => state.auth.activeCompanyId);

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        documentLoadingStyles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                width: 100%;
                height: 100%;
                min-width: 0;
                min-height: 0;
                background: var(--documents-stage-ambient);
            }
            @media (prefers-reduced-motion: no-preference) {
                :host { animation: platformMotionEnterUp var(--motion-duration-enter) var(--motion-ease-decelerate); }
            }
            .stage-bar {
                display: flex;
                flex-wrap: wrap;
                align-items: center;
                gap: var(--space-3);
                padding: var(--space-2) var(--space-3);
                background: var(--documents-stage-bar-bg);
                border-bottom: 1px solid var(--documents-stage-bar-border);
                flex-shrink: 0;
                min-width: 0;
                z-index: 2;
            }
            .stage-back { flex: none; }
            .stage-title {
                flex: 1;
                min-width: 0;
                font-size: var(--text-base);
                font-weight: var(--font-medium);
                color: var(--text-primary);
                letter-spacing: var(--tracking-tight);
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
            }
            .stage-chip {
                flex-shrink: 0;
                padding: var(--space-1) var(--space-3);
                border-radius: var(--radius-full);
                font-size: var(--text-xs);
                font-weight: var(--font-medium);
                background: var(--documents-stage-chip-dirty);
                color: var(--documents-stage-chip-dirty-text);
            }
            .stage-bar platform-segmented-control { flex: 0 1 13rem; min-width: 0; max-width: 100%; }
            @media (max-width: 767px), (max-height: 480px) {
                .stage-bar { gap: var(--space-2); padding: var(--space-1) var(--space-2); }
                :host .editor-area { padding: 0; }
                :host .editor-area platform-document-viewer-host { border-radius: 0; box-shadow: none; }
            }
            @media (max-width: 34rem) {
                .stage-bar platform-segmented-control { flex-basis: 100%; }
            }
            .editor-area {
                flex: 1;
                display: flex;
                min-height: 0;
                padding: var(--space-2) var(--space-3) var(--space-3);
                box-sizing: border-box;
            }
            :host([embedded]) .editor-area,
            :host-context([embedded]) .editor-area {
                height: 100%;
                padding: 0;
            }
            .editor-area platform-document-viewer-host {
                flex: 1;
                min-width: 0;
                min-height: 0;
                border-radius: var(--documents-stage-host-radius);
                overflow: hidden;
                box-shadow: var(--documents-stage-host-shadow);
                background: var(--documents-stage-host-bg);
            }
            .error {
                display: flex;
                flex-wrap: wrap;
                align-items: center;
                gap: var(--space-3);
                color: var(--text-secondary);
                padding: var(--space-3);
                font-size: var(--text-sm);
            }
        `,
    ];

    constructor() {
        super();
        this.fileId = '';
        this.embedded = false;
        this._editorError = '';
        this._dirty = false;
        this.protectPendingChanges(() => this._dirty);
        this._editor = this.useOp('office/document_editor_config');
        this._routerSearchSel = this.select((s) => s.router.search);
        this._accessModalOpened = false;
    }
    private _editor: OpController;
    private _routerSearchSel: SelectController<unknown>;
    private _accessModalOpened: boolean;

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (changed.has('fileId')) {
            this._accessModalOpened = false;
            this._dirty = false;
            this._load();
        }
        this.mode.sync(this.fileId, this._config);
        if (this._config) this._maybeOpenAccessModal();
    }

    private _maybeOpenAccessModal() {
        if (this._accessModalOpened || this.embedded) {
            return;
        }
        const fileId = this.fileId.trim();
        if (!_isPlausibleFileId(fileId)) {
            return;
        }
        const search = this._routerSearchSel.value;
        const raw = typeof search === 'string' ? search : '';
        const query = raw.startsWith('?') ? raw.slice(1) : raw;
        if (new URLSearchParams(query).get('access') !== '1') {
            return;
        }
        this._accessModalOpened = true;
        this.openModal('office.access', {
            resourceKind: 'binding',
            resourceId: fileId,
            resourceTitle: this._docTitle(),
        });
    }

    private get _config(): Record<string, unknown> | null {
        const config = this._editor.lastResult;
        if (this._editor.busy || !isPlainRecord(config) || config.file_id !== this.fileId.trim()) return null;
        return typeof config.handler === 'string' ? config : null;
    }

    private get openError(): string {
        if (this._editorError) return this._editorError;
        if (this._editor.busy) return '';
        if (this._editor.error) return this.t('editor.loadFailed');
        return this._config ? '' : this.t('editor.errBadConfig');
    }

    private _load() {
        const fileId = this.fileId.trim();
        if (!_isPlausibleFileId(fileId)) {
            this._editorError = this.t('editor.errInvalidFileId');
            return;
        }
        this._editorError = '';
        void this._editor.run({ fileId, namespace: this._namespaceFromLocation() });
    }

    private _retry() {
        if (!this.openError || this._dirty) return;
        this._load();
    }

    private _back() {
        const origin = this.documents.state.editorOrigin;
        if (!origin || origin.fileId !== this.fileId || origin.companyId !== this.companyId.value
            || origin.namespace !== platformNamespaceHeader(this.bus)['X-Platform-Namespace']) {
            this.navigate('documents_list', {}, { replace: true });
            return;
        }
        const query = new URLSearchParams({ namespace: origin.namespace });
        if (origin.catalogId) query.set('catalog_id', origin.catalogId);
        this.navigate(origin.routeKey, {}, { search: '?' + query, replace: true });
    }

    private _namespaceFromLocation() {
        if (typeof window === 'undefined') return '';
        const raw = new URLSearchParams(window.location.search).get('namespace');
        return typeof raw === 'string' ? raw.trim() : '';
    }

    private _onEditorError(e: CustomEvent<{ code?: unknown }>) {
        const detail = e.detail === undefined || e.detail === null ? {} : e.detail;
        const code = typeof detail.code === 'string' ? detail.code : '';
        const messageMap = {
            bad_config:    this.t('editor.errBadConfig'),
            docs_api:      this.t('editor.errDocsApi'),
            ds_error:      this.t('editor.eventError'),
            open_timeout:  this.t('editor.errOpenTimeout'),
        };
        this._editorError = (code in messageMap ? messageMap[code as keyof typeof messageMap] : this.t('editor.eventError'));
    }

    private _onDocumentState(e: CustomEvent<{ fileId?: unknown; dirty?: unknown }>) {
        if (e.detail?.fileId !== undefined && e.detail.fileId !== this.fileId) return;
        if (typeof e.detail?.dirty === 'boolean') this._dirty = e.detail.dirty;
    }

    private _docTitle() {
        const openConfig = this._config;
        if (!openConfig || typeof openConfig.title !== 'string' || openConfig.title.length === 0) {
            return this.t('editor.stage.untitled');
        }
        return openConfig.title;
    }

    private _renderStageBar() {
        const title = this._config || this.openError ? this._docTitle() : this.t('editor.loading');
        return html`
            <div class="stage-bar">
                <platform-button class="stage-back" icon-only variant="secondary"
                    aria-label=${this.t('editor.stage.backAria')} title=${this.t('editor.back')} @click=${this._back}>
                    <platform-icon name="chevron-left" size="18"></platform-icon>
                </platform-button>
                <div class="stage-title" title=${title}>${title}</div>
                ${this._dirty ? html`<span class="stage-chip" role="status">${this.t('editor.stage.changed')}</span>` : nothing}
                ${this.openError ? nothing : this.mode.render({ fullWidth: true })}
            </div>
        `;
    }

    override render(): TemplateResult {
        const error = this.openError;
        return html`
            ${this.embedded ? nothing : this._renderStageBar()}
            ${error ? html`
                <div class="error">
                    <span role="alert">${error}</span>
                    ${!this._dirty && _isPlausibleFileId(this.fileId.trim()) ? html`
                        <platform-button variant="secondary" @click=${this._retry}>
                            ${this.t('editor.retry')}
                        </platform-button>
                    ` : nothing}
                </div>
            ` : nothing}
            <div class="editor-area" aria-busy=${!this._config && !error ? 'true' : 'false'}>
                ${this._config ? html`
                    <platform-document-viewer-host
                        .fileId=${this.fileId}
                        .openConfig=${this._config}
                        .viewMode=${this.mode.value}
                        @editor-error=${this._onEditorError}
                        @document-state=${this._onDocumentState}
                    ></platform-document-viewer-host>
                ` : error ? nothing : documentLoading}
            </div>
        `;
    }
}

customElements.define('office-document-editor-page', OfficeDocumentEditorPage);
