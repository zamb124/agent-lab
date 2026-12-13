/**
 * flows-flow-edit-modal — редактирование метаданных flow (name, description, обложка).
 *
 * Обновление — `PUT /flows/api/v1/flows/{flow_id}`. Загрузка файла — `platform/file_create`.
 * Настройки ленты и композера живут в блоке conversation интерфейса и правятся в редакторе интерфейса.
 */

import { renderFileInput } from '@platform/lib/components/file-input.js';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import type { FlowResponse } from '@platform/lib/events/wire/flows.gen.js';
import { html, css, nothing } from 'lit';
import { PlatformFormModal } from '@platform/lib/components/glass-form-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import { buildFlowAssetFileCreateSpecJson } from '@platform/lib/utils/file-create-spec.js';
import { platformFileImageVariantUrl } from '@platform/lib/utils/platform-files-url.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-empty-state.js';
import { renderNameFields, type IdentityFields } from '@platform/lib/components/form-identity-fields.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues} from 'lit';

export class FlowsFlowEditModal extends PlatformFormModal {
    static modalKind = 'flows.flow_edit';
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        ...PlatformFormModal.properties,
        flowId: { type: String },
        _identity: { state: true },
        _cardImageUrl: { state: true },
        _source: { state: true },
        _failed: { state: true },
    };
    declare flowId: string;
    declare _identity: IdentityFields;
    declare _cardImageUrl: string;
    declare _source: FlowResponse | null;
    declare _failed: boolean;

    static override styles: CSSResultGroup = [
        PlatformFormModal.styles,
        css`
            .flow-id { font-family: var(--font-mono); color: var(--text-tertiary); }
            .card-preview {
                max-width: 100%;
                max-height: 160px;
                border-radius: var(--radius-md);
                object-fit: contain;
                margin-top: var(--space-2);
            }
            .card-actions { display: flex; flex-wrap: wrap; gap: var(--space-2); margin-top: var(--space-2); align-items: center; }
            .field-card-label {
                font-size: var(--text-sm);
                color: var(--text-secondary);
            }
        `,
    ];
    private readonly _flows: ControllerFor<'flows/flows'>;
    private readonly _update: ControllerFor<'flows/flow_update'>;
    private readonly _fileUpload: ControllerFor<'platform/file_create'>;

    constructor() {
        super();
        this.flowId = '';
        this._identity = { id: '', name: '', description: '' };
        this._cardImageUrl = '';
        this._source = null;
        this._failed = false;
        this._flows = this.useResource('flows/flows');
        this._update = this.useOp('flows/flow_update');
        this._fileUpload = this.useOp('platform/file_create');
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (changed.has('flowId') && this.flowId) void this._load();
    }

    private async _load() {
        const id = this.flowId;
        this._failed = false;
        this._source = null;
        let item = this._flows.byId[id];
        if (!item) {
            try {
                item = await this._flows.fetchItem(id);
            } catch (error) {
                if (!(error instanceof Error)) throw error;
                if (this.flowId === id) this._failed = true;
                return;
            }
        }
        if (this.flowId !== id) return;
        if (!item || item.flow_id !== id || !item.version) throw new Error('flows: versioned agent required');
        this._source = item;
        this._identity = { id, name: item.name, description: item.description === null ? '' : item.description };
        this._cardImageUrl = item.store_card_image_url ? item.store_card_image_url : '';
    }

    private get _busy() {
        return this._fileUpload.busy || this._update.busy;
    }

    override renderHeader() {
        return html`<h3>${this.t('flow_edit_modal.title')} <span class="flow-id">${this.flowId}</span></h3>`;
    }

    override renderBody() {
        if (this._source === null) {
            if (!this._failed) return html`<platform-empty-state loading title=${this.t('flow_edit_modal.loading')}></platform-empty-state>`;
            return html`<platform-empty-state icon="alert-triangle" title=${this.t('flow_edit_modal.load_failed')}>
                <platform-button @click=${this._load}>${this.t('flows_sidebar.retry')}</platform-button>
            </platform-empty-state>`;
        }
        const cardUrl = this._cardImageUrl.trim();
        return html`
            <div class="form-identity">
                ${renderNameFields({
                    value: this._identity,
                    labels: {
                        name: this.t('flow_edit_modal.field_name'),
                        description: this.t('flow_edit_modal.field_description'),
                        id: this.t('flow_create_modal.field_flow_id'),
                    },
                    disabled: this._busy,
                    nameError: this._identity.name.trim() ? '' : this.t('flow_create_modal.name_required'),
                    onField: (key, value) => {
                        this._identity = { ...this._identity, [key]: value };
                        this.isDirty = true;
                    },
                })}
                <span class="field-card-label">${this.t('flow_edit_modal.field_card_image')}</span>
                ${cardUrl ? html`<img class="card-preview" src=${platformFileImageVariantUrl(cardUrl, 'md!sq')} alt="" />` : nothing}
                <div class="card-actions">
                    ${renderFileInput({
                        accept: 'image/*',
                        disabled: this._busy,
                        onChange: this._onCardFile,
                    })}
                    <platform-button variant="secondary" ?disabled=${this._busy} ?loading=${this._fileUpload.busy}
                        @click=${this._chooseImage}>${this.t('flow_edit_modal.action_upload_image')}</platform-button>
                    ${cardUrl ? html`
                        <platform-button variant="ghost" ?disabled=${this._busy}
                            @click=${() => { this._cardImageUrl = ''; this.isDirty = true; }}>
                            ${this.t('flow_edit_modal.action_clear_image')}
                        </platform-button>` : nothing}
                </div>
                ${this._failed ? html`<div class="form-identity-note" role="alert">${this.t('flow_edit_modal.save_failed')}</div>` : nothing}
            </div>
        `;
    }

    private _chooseImage() {
        const input = this.renderRoot.querySelector('input[type="file"]');
        if (!(input instanceof HTMLInputElement)) throw new Error('flows: cover input required');
        input.click();
    }

    override renderFooter() {
        return this.renderSubmitFooter({
            label: this.t('flow_edit_modal.action_save'),
            cancelLabel: this.t('common.action_cancel'),
            busy: this._busy,
            disabled: !this._source || !this._identity.name.trim(),
            extra: html`
                <platform-button variant="secondary" ?disabled=${!this.flowId || this._busy} @click=${this._openEvaluationLab}>
                    ${this.t('flow_edit_modal.action_open_evaluation')}
                </platform-button>`,
            submit: this._onSubmit,
        });
    }

    async _onCardFile(e: Event) {
        const input = e.target;
        if (!(input instanceof HTMLInputElement)) {
            throw new Error('flows-flow-edit-modal: card file input required');
        }
        const files = input.files;
        const file = files === null ? null : files.item(0);
        if (file === null) {
            return;
        }
        if (typeof file.type !== 'string' || !file.type.startsWith('image/')) {
            this.toast('flow_edit_modal.toast_image_type', { type: 'error' });
            input.value = '';
            return;
        }
        if (typeof this.flowId !== 'string' || this.flowId.length === 0) {
            throw new Error('flows-flow-edit-modal: flowId required for file upload');
        }
        const spec = buildFlowAssetFileCreateSpecJson({ flowId: this.flowId });
        input.value = '';
        const result = await this._fileUpload.run({ file, spec });
        if (result === null) {
            this.toast('flow_edit_modal.upload_failed', { type: 'error' });
            return;
        }
        if (!isPlainRecord(result)) {
            throw new Error('flows-flow-edit-modal: file upload missing result.url');
        }
        const url = result.url;
        if (typeof url !== 'string' || url.length === 0) {
            throw new Error('flows-flow-edit-modal: file upload missing result.url');
        }
        this._cardImageUrl = url;
        this.isDirty = true;
    }

    override async _onSubmit(): Promise<void> {
        const source = this._source;
        const name = this._identity.name.trim();
        if (!source || !name || this._busy) return;
        this._failed = false;
        const card = this._cardImageUrl.trim();
        const result = await this._update.run({
            ...source,
            base_version: source.version,
            name,
            description: this._identity.description,
            store_card_image_url: card ? card : null,
        });
        if (this._source !== source || !this.isConnected || !this.open) return;
        if (result === null) {
            this._failed = true;
            return;
        }
        if (result.flow_id !== source.flow_id || !result.version) throw new Error('flows: updated agent required');
        this.closeAfterSave();
    }

    async _openEvaluationLab() {
        if (typeof this.flowId !== 'string' || this.flowId.length === 0) {
            return;
        }
        if (!await this.closeWithConfirmation()) return;
        this.navigate('flow_evaluation_branch', { flowId: this.flowId, branchId: 'default' });
    }
}

customElements.define('flows-flow-edit-modal', FlowsFlowEditModal);
registerModalKind(FlowsFlowEditModal.modalKind, 'flows-flow-edit-modal');
