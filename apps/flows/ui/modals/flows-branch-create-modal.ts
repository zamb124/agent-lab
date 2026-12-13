import { html, type PropertyDeclarations } from 'lit';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import { PlatformFormModal } from '@platform/lib/components/glass-form-modal.js';
import { renderIdentityFields, type IdentityFields } from '@platform/lib/components/form-identity-fields.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import { FLOW_ID_PATTERN } from '../_helpers/flow-identity.js';

export class FlowsBranchCreateModal extends PlatformFormModal {
    static modalKind = 'flows.branch_create';
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        ...PlatformFormModal.properties,
        flowId: { type: String },
        _identity: { state: true },
        _advanced: { state: true },
        _failed: { state: true },
    };

    declare flowId: string;
    declare _identity: IdentityFields;
    declare _advanced: boolean;
    declare _failed: boolean;
    private readonly _createBranch: ControllerFor<'flows/branch_create'>;

    constructor() {
        super();
        this.flowId = '';
        this._identity = { id: `branch_${Date.now().toString(36)}`, name: '', description: '' };
        this._advanced = false;
        this._failed = false;
        this._createBranch = this.useOp('flows/branch_create');
    }

    override renderHeader() {
        return this.t('branch_create_modal.title');
    }

    override renderBody() {
        return renderIdentityFields({
            value: this._identity,
            labels: {
                name: this.t('branch_create_modal.field_name'),
                description: this.t('branch_create_modal.field_description'),
                id: this.t('branch_create_modal.field_branch_id'),
            },
            toggleLabel: this.t('flow_create_modal.advanced'),
            idHint: this.t('branch_create_modal.id_hint'),
            nameError: this.isDirty && !this._identity.name.trim() ? this.t('branch_create_modal.name_required') : '',
            idError: FLOW_ID_PATTERN.test(this._identity.id) ? '' : this.t('flow_create_modal.err_flow_id_pattern'),
            submitError: this._failed ? this.t('branch_create_modal.submit_failed') : '',
            disabled: this._createBranch.busy,
            expanded: this._advanced,
            onToggle: () => { this._advanced = !this._advanced; },
            onField: (key, value) => {
                this._identity = { ...this._identity, [key]: value };
                this._failed = false;
                this.isDirty = true;
            },
        });
    }

    private get _canCreate() {
        return Boolean(this.flowId && this._identity.name.trim())
            && FLOW_ID_PATTERN.test(this._identity.id) && !this._createBranch.busy;
    }

    override renderFooter() {
        return this.renderSubmitFooter({
            label: this.t('common.action_create'),
            cancelLabel: this.t('common.action_cancel'),
            disabled: !this._canCreate,
            busy: this._createBranch.busy,
            submit: this._onSubmit,
        });
    }

    override async _onSubmit() {
        if (!this._canCreate) return;
        this._failed = false;
        const result = await this._createBranch.run({
            flow_id: this.flowId,
            branch_id: this._identity.id,
            name: this._identity.name.trim(),
            description: this._identity.description,
        });
        if (result === null) {
            this._failed = true;
            return;
        }
        // The catalog refreshes through flows/branch/created.
        if (this.isConnected && this.open) this.closeAfterSave();
    }
}

customElements.define('flows-branch-create-modal', FlowsBranchCreateModal);
registerModalKind(FlowsBranchCreateModal.modalKind, 'flows-branch-create-modal');
