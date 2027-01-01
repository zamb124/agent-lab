/**
 * OfficeDocumentCreateEmptyModal — создание пустого документа
 * (word/cell/slide; csv через cell + spreadsheet_format='csv').
 *
 * props: { catalogId, openAfterCreate: true }.
 * useOp('office/document_create_empty').run({ title, document_type, catalog_id,
 * openAfterCreate, spreadsheetFormat? }) → бэкенд создаёт пустой OOXML по
 * шаблону. На SUCCEEDED фабрика навигирует в editor (если openAfterCreate)
 * и перезагружает documentsOp.
 */

import { responsiveColumns } from '@platform/lib/styles/shared/grid.styles.js';
import { cardFrame } from '@platform/lib/styles/shared/glass.styles.js';
import { html, css } from 'lit';
import { PlatformFormModal } from '@platform/lib/components/glass-form-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/fields/platform-field.js';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import type { OpController } from '@platform/lib/base/use-resource.js';

const CREATE_OP_NAME = 'office/document_create_empty';

const TYPE_OPTIONS = [
    { id: 'word',  documentType: 'word',  iconKey: 'word',  labelKey: 'document_create_empty_modal.type_word' },
    { id: 'cell',  documentType: 'cell',  iconKey: 'cell',  labelKey: 'document_create_empty_modal.type_cell' },
    { id: 'csv',   documentType: 'cell',  iconKey: 'csv',   labelKey: 'document_create_empty_modal.type_csv',   spreadsheetFormat: 'csv' },
    { id: 'slide', documentType: 'slide', iconKey: 'slide', labelKey: 'document_create_empty_modal.type_slide' },
];

export class OfficeDocumentCreateEmptyModal extends PlatformFormModal {
    static modalKind = 'office.document_create_empty';
    static i18nNamespace = 'documents';

    static override properties: PropertyDeclarations = {
        ...PlatformFormModal.properties,
        catalogId: { type: String },
        openAfterCreate: { type: Boolean },
        _title: { state: true },
        _typeId: { state: true },
    }
    declare catalogId: string;
    declare openAfterCreate: boolean;
    declare _title: string;
    declare _typeId: string;

    private _create: OpController;

    static override styles: CSSResultGroup = [
        PlatformFormModal.styles,
        css`
            .type-grid {
                display: grid;
                ${responsiveColumns('auto-fit', 120)}
                gap: var(--space-2);
            }
            .type-card {
                display: flex; flex-direction: column; align-items: center; justify-content: center;
                gap: var(--space-2);
                padding: var(--space-3);
                background: var(--glass-solid-medium);
                border: 1px solid var(--glass-border-medium);
                ${cardFrame}
                cursor: pointer;
                transition: var(--motion-transition-interactive);
            }
            .type-card:hover { border-color: var(--accent); transform: translateY(-1px); }
            .type-card.active { border-color: var(--accent); background: var(--accent-subtle); color: var(--accent); }
            .type-card .label {
                font-size: var(--text-xs);
                font-weight: 500;
                color: var(--text-secondary);
            }
            .type-card.active .label { color: var(--accent); }
        `,
    ];

    constructor() {
        super();
        this.size = 'sm';
        this.catalogId = '';
        this.openAfterCreate = true;
        this._title = '';
        this._typeId = 'word';
        this._create = this.useOp(CREATE_OP_NAME);
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.useEvent(this._create.op.events.SUCCEEDED, () => this.closeAfterSave());
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        this.isDirty = this._title.length > 0;
    }

    private _onTitleChange(e: CustomEvent<{ value?: unknown }>) {
        const v = e.detail && typeof e.detail.value === 'string' ? e.detail.value : '';
        this._title = v;
    }
    private _onTypeSelect(id: string) { this._typeId = id; }

    override async handleSubmit(): Promise<void> {
        const opt = TYPE_OPTIONS.find((t) => t.id === this._typeId);
        if (!opt) {
            throw new Error(`OfficeDocumentCreateEmptyModal: unknown type "${this._typeId}"`);
        }
        const title = this._title.trim();
        if (title.length === 0) return;
        if (typeof this.catalogId !== 'string' || this.catalogId.length === 0) {
            throw new Error('OfficeDocumentCreateEmptyModal: catalogId prop required');
        }
        const payload: Record<string, unknown> = {
            title,
            document_type: opt.documentType,
            catalog_id: this.catalogId,
        };
        if (opt.spreadsheetFormat) payload.spreadsheet_format = opt.spreadsheetFormat;
        const created = await this._create.run(payload);
        const fileId = isPlainRecord(created) ? created.file_id : undefined;
        if (this.openAfterCreate === true && typeof fileId === 'string') {
            this.navigate('document_editor', { fileId });
        }
    }

    override renderHeader(): TemplateResult | string { return this.t('document_create_empty_modal.header'); }

    protected override footerSubmit() {
        return {
            label: this.t(this._create.busy ? 'document_create_empty_modal.saving' : 'document_create_empty_modal.submit'),
            disabled: !this._title.trim(),
            busy: this._create.busy,
        };
    }

    override renderBody(): TemplateResult {
        return html`
            <form class="form-grid" @submit=${this._onSubmit}>
                <platform-field
                    type="string"
                    mode="edit"
                    .label=${this.t('document_create_empty_modal.label_title')}
                    .placeholder=${this.t('document_create_empty_modal.title_placeholder')}
                    .value=${this._title}
                    ?disabled=${this._create.busy}
                    @change=${this._onTitleChange}
                ></platform-field>
                <div class="form-group">
                    <label class="form-label">${this.t('document_create_empty_modal.section_type')}</label>
                    <div class="type-grid">
                        ${TYPE_OPTIONS.map((opt) => html`
                            <button type="button"
                                    class="type-card ${this._typeId === opt.id ? 'active' : ''}"
                                    @click=${() => this._onTypeSelect(opt.id)}>
                                <platform-icon file-icon name=${opt.iconKey} size="32"></platform-icon>
                                <span class="label">${this.t(opt.labelKey)}</span>
                            </button>
                        `)}
                    </div>
                </div>
            </form>
        `;
    }
}

customElements.define('office-document-create-empty-modal', OfficeDocumentCreateEmptyModal);
registerModalKind(OfficeDocumentCreateEmptyModal.modalKind, 'office-document-create-empty-modal');
