/**
 * Модалка system access — выбор роли для входа админа в чужую компанию.
 *
 * Открывается с props { company_id }. После выбора роли вызывает
 * `systemAccessEnterOp` через useOp; обновление списка компаний делает
 * onSuccess в фабрике.
 */
import { html } from 'lit';
import '@platform/lib/components/fields/platform-field.js';
import { PlatformFormModal } from '@platform/lib/components/glass-form-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import type {PropertyDeclarations, PropertyValues} from 'lit';
import type { OpController } from '@platform/lib/base/use-resource.js';

const ROLES = ['admin', 'developer', 'viewer'];

export class FrontendSystemAccessModal extends PlatformFormModal {
    static modalKind = 'frontend.system_access';
    static i18nNamespace = 'frontend';

    static override properties: PropertyDeclarations = {
        ...PlatformFormModal.properties,
        company_id: { type: String },
        company_name: { type: String },
        _role: { state: true },
    }
    declare company_id: string;
    declare company_name: string;
    declare _role: string;

    constructor() {
        super();
        this.company_id = '';
        this.company_name = '';
        this._role = 'viewer';
        this.size = 'sm';
        this._enter = this.useOp('frontend/admin_system_access_enter');
    }
    private _enter: OpController;


    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        this.title = this.t('platform_billing_page.system_access_modal_title');
    }

    override validateForm() {
        const errors: Record<string, string> = {};
        if (!this.company_id) {
            errors.company_id = this.t('platform_billing_page.system_access_company_required');
        }
        if (!ROLES.includes(this._role)) {
            errors.role = this.t('platform_billing_page.system_access_company_required');
        }
        return errors;
    }

    override async handleSubmit() {
        await this._enter.run({ company_id: this.company_id, role: this._role });
        if (!this._enter.error) this.closeAfterSave();
    }

    override renderBody() {
        return html`
            <p>${this.t('platform_billing_page.system_access_modal_subtitle', { company: this.company_name, id: this.company_id })}</p>
            <platform-field type="enum" mode="edit" .value=${this._role}
                .label=${this.t('platform_billing_page.access_role')}
                .config=${{allowBlank: false, values: ROLES.map(value => ({
                    value, label: this.t(`platform_billing_page.system_access_role_${value}`),
                }))}}
                ?disabled=${this.loading}
                @change=${(e: CustomEvent<{value: string}>) => { this._role = e.detail.value; this.isDirty = true; }}
            ></platform-field>
        `;
    }

    protected override footerSubmit() {
        return {
            label: this.t('platform_billing_page.system_access_enter'),
        };
    }
}

customElements.define('frontend-system-access-modal', FrontendSystemAccessModal);
registerModalKind(FrontendSystemAccessModal.modalKind, 'frontend-system-access-modal');
