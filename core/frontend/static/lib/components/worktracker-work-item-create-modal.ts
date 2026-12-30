/**
 * WorkItemCreateModal — создание задачи WorkItem на текущей доске.
 *
 * `useForm('worktracker/work_item_create_form')` → submit диспатчит
 * `workItemsResource.events.CREATE_REQUESTED`. После CREATED — closeAfterSave.
 */

import { html, type PropertyValues } from 'lit';
import { workItemScope } from '../base/work-item-lookup.js';
import { PlatformFormModal } from './glass-form-modal.js';
import { registerModalKind } from '../utils/modal-registry.js';
import './fields/platform-field.js';
import type { ResourceController, FormController } from '../base/use-resource.js';

const FORM_NAME = 'worktracker/work_item_create_form';
const WORK_ITEMS_NAME = 'worktracker/work_items';

export class WorkItemCreateModal extends PlatformFormModal {
    static modalKind = 'worktracker.work_item_create';
    static i18nNamespace = 'worktracker';
    declare boardId: string;
    declare initialTitle?: string;
    declare initialDescription?: string;
    private readonly scope = this.select(workItemScope);
    private openedFor?: string;

    static override properties = {
        ...PlatformFormModal.properties,
        boardId: { type: String },
        initialTitle: { attribute: false },
        initialDescription: { attribute: false },
    };

    private _workItems: ResourceController;
    private _form: FormController;

    constructor() {
        super();
        this.size = 'sm';
        this.boardId = '';
        this._workItems = this.useResource(WORK_ITEMS_NAME);
        this._form = this.useForm(FORM_NAME);
    }

    override connectedCallback() {
        super.connectedCallback();
        this.openedFor = this.scope.value;
        this._form.openForm({
            title: this.initialTitle ?? '', description: this.initialDescription ?? '',
            board_id: this.boardId, priority: 'normal',
        });
        this.useEvent(this._workItems.resource.events.CREATED, () => this.closeAfterSave());
    }

    override disconnectedCallback() {
        this._form.close();
        super.disconnectedCallback();
    }

    override willUpdate(changed: PropertyValues<this>) {
        super.willUpdate(changed);
        const draft = this._form.draft;
        this.isDirty = draft.title !== (this.initialTitle ?? '') || draft.description !== (this.initialDescription ?? '');
        if (this.open && this.openedFor !== this.scope.value) {
            this.isDirty = false;
            void this.close();
        }
    }

    private _onTitleChange(e: CustomEvent<{ value?: unknown }>) {
        const v = e.detail && typeof e.detail.value === 'string' ? e.detail.value : '';
        this._form.setField('title', v);
    }

    private _onDescriptionChange(e: CustomEvent<{ value?: unknown }>) {
        const v = e.detail && typeof e.detail.value === 'string' ? e.detail.value : '';
        this._form.setField('description', v);
    }

    override async handleSubmit(): Promise<void> {
        if (this.openedFor !== this.scope.value || this._form.submitting) return;
        this._form.setField('board_id', this.boardId);
        this._form.submit();
    }

    override renderHeader() { return this.t('work_item_create_modal.header'); }

    protected override footerSubmit() {
        return {
            label: this.t(this._form.submitting ? 'work_item_create_modal.saving' : 'work_item_create_modal.submit'),
            disabled: !this.hasDraftText(this._form.draft.title),
            busy: this._form.submitting,
        };
    }

    override renderBody() {
        const draft = this._form.draft;
        const titleErrorKey = this._form.errors.title;
        return html`
            <form class="form-grid" compact @submit=${this._onSubmit}>
                <platform-field
                    type="string"
                    mode="edit"
                    pill-density="compact"
                    .label=${this.t('work_item_create_modal.label_title')}
                    .placeholder=${this.t('work_item_create_modal.title_placeholder')}
                    .value=${draft.title}
                    .error=${titleErrorKey ? this.t(titleErrorKey) : ''}
                    ?disabled=${this._form.submitting}
                    @change=${(e: CustomEvent<{ value?: unknown }>) => this._onTitleChange(e)}
                ></platform-field>
                <platform-field
                    type="text"
                    mode="edit"
                    pill-density="compact"
                    .label=${this.t('work_item_create_modal.label_description')}
                    .value=${draft.description}
                    ?disabled=${this._form.submitting}
                    @change=${(e: CustomEvent<{ value?: unknown }>) => this._onDescriptionChange(e)}
                ></platform-field>
            </form>
        `;
    }
}

customElements.define('worktracker-work-item-create-modal', WorkItemCreateModal);
registerModalKind(WorkItemCreateModal.modalKind, 'worktracker-work-item-create-modal');
