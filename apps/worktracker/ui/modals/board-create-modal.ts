/**
 * BoardCreateModal — создание канбан-доски.
 */

import { html } from 'lit';
import { PlatformFormModal } from '@platform/lib/components/glass-form-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import '@platform/lib/components/fields/platform-field.js';
import type { PropertyValues } from 'lit';
import type { ResourceController, FormController } from '@platform/lib/base/use-resource.js';

const FORM_NAME = 'worktracker/board_create_form';
const BOARDS_NAME = 'worktracker/boards';

export class WorktrackerBoardCreateModal extends PlatformFormModal {
    static modalKind = 'worktracker.board_create';
    static i18nNamespace = 'worktracker';

    private _boards: ResourceController;
    private _form: FormController;

    constructor() {
        super();
        this.size = 'sm';
        this._boards = this.useResource(BOARDS_NAME);
        this._form = this.useForm(FORM_NAME);
    }

    override connectedCallback() {
        super.connectedCallback();
        this._form.openForm({ name: '' });
        this.useEvent(this._boards.resource.events.CREATED, () => {
            this.closeAfterSave();
        });
    }

    override disconnectedCallback() {
        this._form.close();
        super.disconnectedCallback();
    }

    override willUpdate(changed: PropertyValues<this>) {
        super.willUpdate(changed);
        const draft = this._form.draft;
        this.isDirty = typeof draft.name === 'string' && draft.name.trim().length > 0;
    }

    override async handleSubmit(): Promise<void> {
        this._form.submit();
    }

    override renderHeader() {
        return this.t('board_create_modal.header');
    }

    protected override footerSubmit() {
        return {
            label: this.t(this._form.submitting ? 'board_create_modal.saving' : 'board_create_modal.submit'),
            disabled: !this.hasDraftText(this._form.draft.name),
            busy: this._form.submitting,
        };
    }

    override renderBody() {
        const draft = this._form.draft;
        const nameErrorKey = this._form.errors.name;
        return html`
            <form class="form-grid" @submit=${this._onSubmit}>
                <platform-field
                    type="string"
                    mode="edit"
                    .label=${this.t('board_create_modal.label_name')}
                    .placeholder=${this.t('board_create_modal.name_placeholder')}
                    .value=${draft.name}
                    .error=${nameErrorKey ? this.t(nameErrorKey) : ''}
                    ?disabled=${this._form.submitting}
                    @change=${(e: CustomEvent<{ value?: unknown }>) => {
                        const value = e.detail && typeof e.detail.value === 'string' ? e.detail.value : '';
                        this._form.setField('name', value);
                    }}
                ></platform-field>
            </form>
        `;
    }
}

customElements.define('worktracker-board-create-modal', WorktrackerBoardCreateModal);
registerModalKind(WorktrackerBoardCreateModal.modalKind, 'worktracker-board-create-modal');
