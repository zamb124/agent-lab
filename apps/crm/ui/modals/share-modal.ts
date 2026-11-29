/**
 * CRMShareModal — управление доступом к сущности (entity grants).
 *
 * Свойства:
 *   - entityId: string — обязательный, сущность для шаринга.
 *
 * Поток:
 *   1. На open: `entitiesResource.get(entityId)` подгружает имя/тип/namespace
 *      для шапки; `grantsListOp.run({ resource_type, resource_id })` загружает
 *      гранты. Список читается из `_grantsListOp.lastResult.items`.
 *   2. UI разделён на две части:
 *        - список существующих грантов (public/user/company с ролью + revoke);
 *        - форма создания нового гранта.
 *   3. Форма создания:
 *        - subject (radio): public | user | company.
 *        - role (chip): viewer | editor | admin.
 *        - для subject=user — typeahead через `teamSearchFacets.users` (поиск
 *          по имени/email; выбранный пользователь хранится локально как
 *          { user_id, label }).
 *        - для subject=company — текстовый ввод company_id.
 *        - для subject=public — никаких дополнительных полей.
 *   4. Отправка → `grantCreateOp.run({ resource_type, resource_id, subject, ... })`.
 *      На SUCCEEDED перезагружаем список и сбрасываем форму.
 *   5. Отзыв → `grantRevokeOp.run({ grant_id })`. На SUCCEEDED — refresh.
 */

import { html, css, nothing } from 'lit';
import { isPlainRecord } from '@platform/lib/events/payload.js';

function grantUserId(user: { user_id: string } | null): string {
    if (user === null || user.user_id.length === 0) {
        throw new Error('share-modal: grant user required');
    }
    return user.user_id;
}
import { PlatformModal } from '@platform/lib/components/glass-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/platform-empty-state.js';
import '@platform/lib/components/fields/platform-field.js';
import type {
    CSSResultGroup,
    PropertyDeclarations,
    TemplateResult,
} from 'lit';
import type {
    FacetsController,
    OpController,
    ResourceController,
} from '@platform/lib/base/use-resource.js';

const ENTITIES_NAME = 'crm/entities';
const GRANTS_LIST_OP = 'crm/grants_list';
const GRANT_CREATE_OP = 'crm/grant_create';
const GRANT_REVOKE_OP = 'crm/grant_revoke';
const TEAM_SEARCH_FACETS = 'crm/team_search';

const SUBJECT_PUBLIC = 'public';
const SUBJECT_USER = 'user';
const SUBJECT_COMPANY = 'company';

const ROLE_VIEWER = 'viewer';
const ROLE_EDITOR = 'editor';
const ROLE_ADMIN = 'admin';

const ROLES = [ROLE_VIEWER, ROLE_EDITOR, ROLE_ADMIN];

function anyRecord(value: unknown): Record<string, unknown> | null {
    return isPlainRecord(value) ? value : null;
}

function recordList(value: unknown): Record<string, unknown>[] {
    if (!Array.isArray(value)) {
        return [];
    }
    const rows: Record<string, unknown>[] = [];
    for (const item of value) {
        if (!isPlainRecord(item)) {
            throw new Error('share-modal: list item must be an object');
        }
        rows.push(item);
    }
    return rows;
}


export class CRMShareModal extends PlatformModal {
    static modalKind = 'crm.share';
    static i18nNamespace = 'crm';

    static override properties: PropertyDeclarations = {
        ...PlatformModal.properties,
        entityId: { type: String },
        _subject: { state: true },
        _role: { state: true },
        _userQuery: { state: true },
        _selectedUser: { state: true },
        _companyId: { state: true },
        _submitFailedMessage: { state: true },
    };
    declare entityId: string;
    declare _subject: string;
    declare _role: string;
    declare _userQuery: string;
    declare _selectedUser: { user_id: string; label: string } | null;
    declare _companyId: string;
    declare _submitFailedMessage: string;

    static override styles: CSSResultGroup = [
        ...(PlatformModal.styles ? [PlatformModal.styles] : []),
        css`
            .body {
                display: grid;
                gap: var(--space-5);
                padding: var(--space-2) 0;
            }
            .entity-head {
                display: flex;
                align-items: center;
                gap: var(--space-3);
                padding: var(--space-3);
                background: var(--crm-surface-muted);
                border: 1px solid var(--crm-stroke);
                border-radius: var(--radius-md);
            }
            .entity-head .icon {
                width: 36px;
                height: 36px;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                background: var(--crm-selected-bg);
                color: var(--accent);
                border-radius: var(--radius-md);
            }
            .entity-head .meta { display: grid; gap: 2px; min-width: 0; }
            .entity-head .name {
                font-weight: 600;
                color: var(--text-primary);
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }
            .entity-head .sub {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
            }

            .section-title {
                font-size: var(--text-sm);
                font-weight: 600;
                color: var(--text-primary);
                padding-top: var(--space-2);
                border-top: 1px solid var(--crm-stroke);
            }

            .grants-list {
                display: grid;
                gap: var(--space-2);
            }
            .grant-item {
                display: flex;
                align-items: center;
                gap: var(--space-3);
                padding: var(--space-3);
                background: var(--crm-surface-muted);
                border: 1px solid var(--crm-stroke);
                border-radius: var(--radius-md);
            }
            .grant-icon {
                width: 32px;
                height: 32px;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                border-radius: var(--radius-md);
                background: var(--crm-surface);
                color: var(--accent);
            }
            .grant-content { flex: 1; min-width: 0; display: grid; gap: 2px; }
            .grant-target {
                font-size: var(--text-sm);
                font-weight: 500;
                color: var(--text-primary);
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }
            .grant-meta {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
            }
            .grant-role {
                padding: 2px var(--space-2);
                background: var(--crm-selected-bg);
                color: var(--accent);
                border-radius: var(--radius-full);
                font-size: var(--text-xs);
                font-weight: 600;
                text-transform: uppercase;
                letter-spacing: 0.04em;
            }
            .revoke-btn {
                background: transparent;
                border: 1px solid transparent;
                border-radius: var(--radius-md);
                color: var(--text-tertiary);
                padding: var(--space-1) var(--space-2);
                font-size: var(--text-xs);
                cursor: pointer;
            }
            .revoke-btn:hover {
                background: color-mix(in srgb, var(--error) 10%, transparent);
                border-color: var(--error);
                color: var(--error);
            }
            .revoke-btn:disabled { opacity: var(--opacity-disabled); cursor: not-allowed; }

            .empty-block {
                padding: var(--space-3);
                text-align: center;
                color: var(--text-tertiary);
                font-size: var(--text-xs);
                border: 1px dashed var(--crm-stroke);
                border-radius: var(--radius-md);
            }

            .form-grid {
                display: grid;
                gap: var(--space-3);
            }
            .field-label {
                font-size: var(--text-xs);
                font-weight: 600;
                color: var(--text-secondary);
                text-transform: uppercase;
                letter-spacing: 0.04em;
            }

            .subject-chips {
                display: flex;
                gap: var(--space-2);
                flex-wrap: wrap;
            }
            .subject-chip {
                flex: 1 1 140px;
                display: grid;
                gap: 2px;
                padding: var(--space-3);
                border-radius: var(--radius-md);
                border: 1px solid var(--crm-stroke);
                background: var(--crm-surface);
                cursor: pointer;
                color: var(--text-primary);
            }
            .subject-chip.picked {
                border-color: var(--accent);
                background: var(--crm-selected-bg);
                box-shadow: 0 0 0 1px var(--accent) inset;
            }
            .subject-chip:disabled {
                opacity: var(--opacity-disabled);
                cursor: not-allowed;
            }
            .subject-chip .chip-title {
                font-size: var(--text-sm);
                font-weight: 600;
                display: inline-flex;
                align-items: center;
                gap: var(--space-1);
            }
            .subject-chip .chip-desc {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
            }

            .role-chips {
                display: flex;
                gap: var(--space-2);
            }
            .role-chip {
                flex: 1;
                padding: var(--space-2) var(--space-3);
                border-radius: var(--radius-md);
                border: 1px solid var(--crm-stroke);
                background: var(--crm-surface);
                color: var(--text-primary);
                cursor: pointer;
                font-size: var(--text-sm);
                text-align: center;
            }
            .role-chip.picked {
                border-color: var(--accent);
                background: var(--crm-selected-bg);
                color: var(--accent);
                font-weight: 600;
            }

            .text-input,
            .date-input {
                width: 100%;
                padding: var(--space-2) var(--space-3);
                border-radius: var(--radius-md);
                border: 1px solid var(--crm-stroke);
                background: var(--crm-surface);
                color: var(--text-primary);
                font-size: var(--text-sm);
                box-sizing: border-box;
            }

            .typeahead {
                position: relative;
                display: grid;
                gap: var(--space-1);
            }
            .typeahead .selected {
                display: inline-flex;
                align-items: center;
                gap: var(--space-2);
                padding: 4px var(--space-2);
                background: var(--crm-selected-bg);
                border: 1px solid var(--accent);
                border-radius: var(--radius-full);
                color: var(--text-primary);
                font-size: var(--text-sm);
                width: fit-content;
            }
            .typeahead .selected .clear-btn {
                background: transparent;
                border: none;
                color: var(--text-tertiary);
                cursor: pointer;
                padding: 0;
                display: inline-flex;
                align-items: center;
            }
            .typeahead .results {
                display: grid;
                gap: 2px;
                max-height: 220px;
                overflow-y: auto;
                border: 1px solid var(--crm-stroke);
                border-radius: var(--radius-md);
                background: var(--crm-surface);
            }
            .typeahead .results .result-row {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                padding: var(--space-2) var(--space-3);
                cursor: pointer;
                border: none;
                background: transparent;
                color: var(--text-primary);
                text-align: left;
                width: 100%;
                font-size: var(--text-sm);
            }
            .typeahead .results .result-row:hover {
                background: var(--crm-selected-bg);
            }
            .typeahead .results .result-row .email {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                margin-left: auto;
            }
            .typeahead .hint {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
            }

            .footer-actions {
                display: flex;
                gap: var(--space-3);
                justify-content: flex-end;
                width: 100%;
            }
            .footer-actions .submit-error {
                margin-right: auto;
                color: var(--error);
                font-size: var(--text-sm);
                align-self: center;
            }
            .btn {
                padding: var(--space-2) var(--space-4);
                border-radius: var(--radius-md);
                font-size: var(--text-sm);
                font-weight: 500;
                cursor: pointer;
                border: 1px solid transparent;
            }
            .btn-secondary {
                background: var(--crm-surface);
                border-color: var(--crm-stroke);
                color: var(--text-secondary);
            }
            .btn-secondary:hover {
                background: var(--crm-surface-muted);
                color: var(--text-primary);
            }
            .btn-primary {
                background: var(--accent);
                border-color: var(--accent);
                color: var(--platform-btn-primary-text);
            }
            .btn-primary:hover:not(:disabled) {
                filter: brightness(1.05);
            }
            .btn-primary:disabled {
                opacity: var(--opacity-disabled);
                cursor: not-allowed;
            }
        `,
    ];

    private _entities: ResourceController;
    private _grantsListOp: OpController;
    private _grantCreateOp: OpController;
    private _grantRevokeOp: OpController;
    private _teamSearch: FacetsController;

    constructor() {
        super();
        this.size = 'md';
        this.headerSavePrimary = false;
        this.entityId = '';

        this._subject = SUBJECT_USER;
        this._role = ROLE_VIEWER;
        this._userQuery = '';
        this._selectedUser = null;
        this._companyId = '';
        this._submitFailedMessage = '';

        this._entities = this.useResource(ENTITIES_NAME);
        this._grantsListOp = this.useOp(GRANTS_LIST_OP);
        this._grantCreateOp = this.useOp(GRANT_CREATE_OP);
        this._grantRevokeOp = this.useOp(GRANT_REVOKE_OP);
        this._teamSearch = this.useFacets(TEAM_SEARCH_FACETS);
    }

    override connectedCallback(): void {
        super.connectedCallback();
        if (typeof this.entityId !== 'string' || this.entityId.length === 0) {
            throw new Error('CRMShareModal: prop "entityId" required');
        }

        this.useEvent(this._grantCreateOp.op.events.SUCCEEDED, () => this._resetForm());
        this.useEvent(this._grantCreateOp.op.events.FAILED, (event) => {
            const payload = isPlainRecord(event.payload) ? event.payload : null;
            const messageField = payload === null ? undefined : payload.message;
            const message = typeof messageField === 'string'
                ? messageField
                : this.t('share_modal.submit_failed');
            this._submitFailedMessage = message;
        });

        this._entities.get(this.entityId);
        this._reloadGrants();
    }

    _reloadGrants() {
        this._grantsListOp.run({ resource_type: 'entity', resource_id: this.entityId });
    }

    _resetForm() {
        this._subject = SUBJECT_USER;
        this._role = ROLE_VIEWER;
        this._userQuery = '';
        this._selectedUser = null;
        this._companyId = '';
        this._submitFailedMessage = '';
    }

    _entity(): Record<string, unknown> | null {
        return anyRecord(this._entities.byId[this.entityId]);
    }

    _grants(): Record<string, unknown>[] {
        const result = this._grantsListOp.lastResult;
        if (!isPlainRecord(result)) {
            return [];
        }
        return recordList(result.items);
    }

    _hasPublicGrant() {
        return this._grants().some((g) => g.grant_type === SUBJECT_PUBLIC);
    }

    _onPickSubject(subject: string) {
        this._subject = subject;
        this._submitFailedMessage = '';
    }

    _onPickRole(role: string) {
        this._role = role;
    }

    _onUserQueryInput(e: Event) {
        const target = e.target;
        if (!(target instanceof HTMLInputElement)) {
            throw new Error('share-modal: user query input required');
        }
        this._userQuery = target.value;
        this._teamSearch.search('users', target.value);
    }

    _onUserPick(user: Record<string, unknown>) {
        const userId = user.user_id;
        if (typeof userId !== 'string' || userId.length === 0) {
            throw new Error('share-modal: user_id required');
        }
        const name = typeof user.name === 'string' ? user.name : '';
        const email = typeof user.email === 'string' ? user.email : '';
        if (name.length === 0 && email.length === 0) {
            throw new Error('share-modal: user name required');
        }
        this._selectedUser = {
            user_id: userId,
            label: email.length > 0 ? `${name} <${email}>` : name,
        };
        this._userQuery = '';
    }

    _onUserClear() {
        this._selectedUser = null;
    }

    _onCompanyIdInput(e: CustomEvent) {
        if (!e.detail || typeof e.detail.value !== 'string') {
            throw new Error('share-modal: company id field expects change detail.value string');
        }
        this._companyId = e.detail.value;
    }

    _validateBeforeSubmit() {
        if (this._subject === SUBJECT_USER) {
            if (!this._selectedUser || typeof this._selectedUser.user_id !== 'string' || this._selectedUser.user_id.length === 0) {
                return this.t('share_modal.err_pick_user');
            }
        }
        if (this._subject === SUBJECT_COMPANY) {
            if (typeof this._companyId !== 'string' || this._companyId.trim().length === 0) {
                return this.t('share_modal.err_company_id_required');
            }
        }
        if (this._subject === SUBJECT_PUBLIC && this._hasPublicGrant()) {
            return this.t('share_modal.err_public_exists');
        }
        return null;
    }

    _onSubmit() {
        const error = this._validateBeforeSubmit();
        if (typeof error === 'string') {
            this._submitFailedMessage = error;
            return;
        }
        this._submitFailedMessage = '';

        if (this._subject === SUBJECT_PUBLIC) {
            this._grantCreateOp.run({
                resource_type: 'entity',
                resource_id: this.entityId,
                subject: SUBJECT_PUBLIC,
            });
            return;
        }
        if (this._subject === SUBJECT_USER) {
            this._grantCreateOp.run({
                resource_type: 'entity',
                resource_id: this.entityId,
                subject: SUBJECT_USER,
                user_id: grantUserId(this._selectedUser),
                role: this._role,
            });
            return;
        }
        this._grantCreateOp.run({
            resource_type: 'entity',
            resource_id: this.entityId,
            subject: SUBJECT_COMPANY,
            company_id: this._companyId.trim(),
            role: this._role,
        });
    }

    _onRevoke(grantId: string) {
        this._grantRevokeOp.run({ grant_id: grantId });
    }

    override renderHeader() {
        return this.t('share_modal.header');
    }

    override renderBody() {
        const entity = this._entity();
        const grants = this._grants();
        const grantsLoading = this._grantsListOp.busy && grants.length === 0;

        return html`
            <div class="body">
                ${this._renderEntityHead(entity)}
                ${this._renderGrantsSection(grants, grantsLoading)}
                ${this._renderForm()}
            </div>
        `;
    }

    _renderEntityHead(entity: Record<string, unknown> | null): TemplateResult {
        if (entity === null) {
            return html`
                <div class="entity-head">
                    <div class="icon">
                        <platform-icon name="link" size="18"></platform-icon>
                    </div>
                    <div class="meta">
                        <div class="name">${this.entityId}</div>
                        <div class="sub"><platform-spinner></platform-spinner></div>
                    </div>
                </div>
            `;
        }
        return html`
            <div class="entity-head">
                <div class="icon">
                    <platform-icon name="link" size="18"></platform-icon>
                </div>
                <div class="meta">
                    <div class="name">${entity.name}</div>
                    <div class="sub">
                        ${entity.namespace} · ${entity.entity_type}
                    </div>
                </div>
            </div>
        `;
    }

    _renderGrantsSection(grants: Record<string, unknown>[], loading: boolean): TemplateResult {
        return html`
            <div class="section-title">${this.t('share_modal.current_grants')}</div>
            ${loading
                ? html`<platform-empty-state loading></platform-empty-state>`
                : grants.length === 0
                    ? html`<platform-empty-state icon="user-shield" title=${this.t('share_modal.empty_grants')}></platform-empty-state>`
                    : html`
                        <div class="grants-list">
                            ${grants.map((g) => this._renderGrantItem(g))}
                        </div>
                    `}
        `;
    }

    _renderGrantItem(grant: Record<string, unknown>): TemplateResult {
        const target = this._formatGrantTarget(grant);
        const grantType = typeof grant.grant_type === 'string' ? grant.grant_type : '';
        const role = typeof grant.role === 'string' ? grant.role : '';
        const grantId = typeof grant.grant_id === 'string' ? grant.grant_id : '';
        if (role.length === 0 || grantId.length === 0) {
            throw new Error('share-modal: grant role and grant_id required');
        }
        return html`
            <div class="grant-item">
                <div class="grant-icon">
                    <platform-icon name=${this._iconForSubject(grantType)} size="16"></platform-icon>
                </div>
                <div class="grant-content">
                    <div class="grant-target">${target}</div>
                </div>
                <span class="grant-role">${this.t(`share_modal.role_${role}`)}</span>
                <button
                    type="button"
                    class="revoke-btn"
                    ?disabled=${this._grantRevokeOp.busy}
                    @click=${() => this._onRevoke(grantId)}
                >
                    ${this.t('share_modal.revoke')}
                </button>
            </div>
        `;
    }

    _formatGrantTarget(grant: Record<string, unknown>): string {
        if (grant.grant_type === SUBJECT_PUBLIC) return this.t('share_modal.target_public');
        if (grant.grant_type === SUBJECT_USER) {
            const userId = typeof grant.target_user_id === 'string' ? grant.target_user_id : '';
            return userId.length > 0 ? userId : this.t('share_modal.target_user_unknown');
        }
        if (grant.grant_type === SUBJECT_COMPANY) {
            const companyId = typeof grant.target_company_id === 'string' ? grant.target_company_id : '';
            return companyId.length > 0 ? companyId : this.t('share_modal.target_company_unknown');
        }
        if (typeof grant.grant_type !== 'string' || grant.grant_type.length === 0) {
            throw new Error('share-modal: grant_type required');
        }
        return grant.grant_type;
    }

    _iconForSubject(subject: string): string {
        if (subject === SUBJECT_PUBLIC) return 'globe';
        if (subject === SUBJECT_USER) return 'user';
        if (subject === SUBJECT_COMPANY) return 'building';
        return 'lock';
    }

    _renderForm() {
        return html`
            <div class="section-title">${this.t('share_modal.add_grant')}</div>
            <div class="form-grid">
                <div>
                    <div class="field-label">${this.t('share_modal.subject_label')}</div>
                    <div class="subject-chips">
                        ${this._renderSubjectChip(SUBJECT_PUBLIC, 'globe', this._hasPublicGrant())}
                        ${this._renderSubjectChip(SUBJECT_USER, 'user', false)}
                        ${this._renderSubjectChip(SUBJECT_COMPANY, 'building', false)}
                    </div>
                </div>
                ${this._subject === SUBJECT_USER ? this._renderUserPicker() : nothing}
                ${this._subject === SUBJECT_COMPANY ? this._renderCompanyInput() : nothing}
                ${this._subject === SUBJECT_PUBLIC ? nothing : this._renderRolePicker()}
            </div>
        `;
    }

    _renderSubjectChip(subject: string, icon: string, disabled: boolean): TemplateResult {
        const picked = this._subject === subject;
        return html`
            <button
                type="button"
                class="subject-chip ${picked ? 'picked' : ''}"
                ?disabled=${disabled && !picked}
                @click=${() => this._onPickSubject(subject)}
            >
                <span class="chip-title">
                    <platform-icon name=${icon} size="14"></platform-icon>
                    ${this.t(`share_modal.subject_${subject}`)}
                </span>
                <span class="chip-desc">${this.t(`share_modal.subject_${subject}_desc`)}</span>
            </button>
        `;
    }

    _renderRolePicker() {
        return html`
            <div>
                <div class="field-label">${this.t('share_modal.role_label')}</div>
                <div class="role-chips">
                    ${ROLES.map((role) => html`
                        <button
                            type="button"
                            class="role-chip ${this._role === role ? 'picked' : ''}"
                            @click=${() => this._onPickRole(role)}
                        >${this.t(`share_modal.role_${role}`)}</button>
                    `)}
                </div>
            </div>
        `;
    }

    _renderUserPicker() {
        const items = recordList(this._teamSearch.items('users'));
        const loading = this._teamSearch.loading('users');
        return html`
            <div>
                <div class="field-label">${this.t('share_modal.user_label')}</div>
                <div class="typeahead">
                    ${this._selectedUser !== null
                        ? html`
                            <span class="selected">
                                <platform-icon name="user" size="12"></platform-icon>
                                ${this._selectedUser.label}
                                <button
                                    type="button"
                                    class="clear-btn"
                                    title=${this.t('share_modal.user_clear')}
                                    @click=${() => this._onUserClear()}
                                >
                                    <platform-icon name="close" size="12"></platform-icon>
                                </button>
                            </span>
                        `
                        : html`
                            <input
                                type="text"
                                class="text-input"
                                data-canon="search-as-you-type"
                                placeholder=${this.t('share_modal.user_placeholder')}
                                .value=${this._userQuery}
                                @input=${this._onUserQueryInput}
                            />
                            ${this._userQuery.length >= 2
                                ? html`
                                    <div class="results">
                                        ${loading
                                            ? html`<div class="hint" style="padding: var(--space-2);">${this.t('share_modal.user_searching')}</div>`
                                            : items.length === 0
                                                ? html`<div class="hint" style="padding: var(--space-2);">${this.t('share_modal.user_no_results')}</div>`
                                                : items.map((user) => {
                                                    const name = typeof user.name === 'string' ? user.name : '';
                                                    const email = typeof user.email === 'string' ? user.email : '';
                                                    return html`
                                                    <button type="button" class="result-row" @click=${() => this._onUserPick(user)}>
                                                        <platform-icon name="user" size="14"></platform-icon>
                                                        <span>${name}</span>
                                                        ${email.length > 0 ? html`<span class="email">${email}</span>` : nothing}
                                                    </button>
                                                `;
                                                })}
                                    </div>
                                `
                                : html`<div class="hint">${this.t('share_modal.user_min_query')}</div>`}
                        `}
                </div>
            </div>
        `;
    }

    _renderCompanyInput() {
        return html`
            <platform-field
                type="string"
                mode="edit"
                label=${this.t('share_modal.company_id_label')}
                placeholder=${this.t('share_modal.company_id_placeholder')}
                .value=${this._companyId}
                @change=${this._onCompanyIdInput}
            ></platform-field>
        `;
    }

    override renderFooter() {
        const busy = this._grantCreateOp.busy;
        return html`
            <div class="footer-actions">
                ${this._submitFailedMessage.length > 0
                    ? html`<span class="submit-error">${this._submitFailedMessage}</span>`
                    : nothing}
                <button type="button" class="btn btn-secondary" @click=${() => this.close()}>
                    ${this.t('share_modal.cancel')}
                </button>
                <button
                    type="button"
                    class="btn btn-primary"
                    ?disabled=${busy}
                    @click=${() => this._onSubmit()}
                >
                    ${busy ? this.t('share_modal.submitting') : this.t('share_modal.submit')}
                </button>
            </div>
        `;
    }
}

customElements.define('crm-share-modal', CRMShareModal);
registerModalKind(CRMShareModal.modalKind, 'crm-share-modal');
