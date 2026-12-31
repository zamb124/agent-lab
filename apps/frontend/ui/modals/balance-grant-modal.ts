/**
 * Модалка начисления гранта на баланс выбранной компании (только из админки при компании system).
 */
import { randomUuid } from '@platform/lib/utils/uuid.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';
import { formatPlatformCurrencyRub } from '@platform/lib/utils/format-platform-number.js';
import { html } from 'lit';
import { PlatformFormModal } from '@platform/lib/components/glass-form-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import '@platform/lib/components/fields/platform-field.js';
import type {PropertyDeclarations, PropertyValues} from 'lit';
import type { OpController } from '@platform/lib/base/use-resource.js';

export class FrontendBalanceGrantModal extends PlatformFormModal {
    static modalKind = 'frontend.balance_grant';
    static i18nNamespace = 'frontend';
    static override properties: PropertyDeclarations = {
        ...PlatformFormModal.properties,
        company_id: { type: String },
        company_name: { type: String },
        _amount: { state: true },
        _note: { state: true },
    }
    declare company_id: string;
    declare company_name: string;
    declare _amount: string;
    declare _note: string;

    constructor() {
        super();
        this.company_id = '';
        this.company_name = '';
        this._amount = '';
        this._note = '';
        this.size = 'sm';
        this._grant = this.useOp('frontend/admin_billing_balance_grant');
    }
    private _grant: OpController;
    private readonly _operationId = randomUuid();


    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        this.title = this.t('platform_billing_page.balance_grant_modal_title');
    }

    override validateForm() {
        const errors: Record<string, string> = {};
        if (!this.company_id) {
            errors.company_id = this.t('platform_billing_page.system_access_company_required');
        }
        const raw = typeof this._amount === 'string' ? this._amount.trim().replace(',', '.') : '';
        const n = Number(raw);
        if (!/^\d+(?:\.\d{1,2})?$/.test(raw) || n < 0.01 || n > 10_000_000) {
            errors.amount = this.t('platform_billing_page.balance_grant_amount_invalid');
        }
        return errors;
    }

    override async handleSubmit() {
        const raw = typeof this._amount === 'string' ? this._amount.trim().replace(',', '.') : '';
        const amount = Number(raw);
        const note = typeof this._note === 'string' ? this._note.trim() : '';
        const message = this.t('platform_billing_page.confirm_grant', {
            company: this.company_name, id: this.company_id, amount: formatPlatformCurrencyRub(amount, this.platformLocale,
                { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
        });
        const confirmed = await platformConfirm(message, {
            confirmText: this.t('platform_billing_page.balance_grant_submit'),
            cancelText: this.t('platform_billing_page.review_grant'),
        });
        if (!confirmed || !this.isConnected) return;
        const result = await this._grant.run({
            operation_id: this._operationId,
            company_id: this.company_id,
            amount,
            note,
        });
        if (result && !this._grant.error) this.closeAfterSave();
    }

    override renderBody() {
        return html`
            <p>${this.t('platform_billing_page.balance_grant_modal_subtitle', { company: this.company_name, id: this.company_id })}</p>
            <platform-field
                type="string"
                mode="edit"
                .label=${this.t('platform_billing_page.balance_grant_label_amount')}
                .value=${this._amount}
                .error=${this.formErrors.amount}
                ?disabled=${this.loading}
                @change=${(e: CustomEvent) => {
                    const v = e.detail && typeof e.detail.value === 'string' ? e.detail.value : '';
                    this._amount = v;
                    this.formErrors = {};
                    this.isDirty = true;
                }}
            ></platform-field>
            <platform-field
                type="text" maxlength="2000" ?disabled=${this.loading}
                mode="edit"
                .label=${this.t('platform_billing_page.balance_grant_label_note')}
                .value=${this._note}
                @change=${(e: CustomEvent) => {
                    const v = e.detail && typeof e.detail.value === 'string' ? e.detail.value : '';
                    this._note = v;
                    this.isDirty = true;
                }}
            ></platform-field>
        `;
    }

    protected override footerSubmit() {
        return {
            label: this.t('platform_billing_page.balance_grant_submit'),
        };
    }
}

customElements.define('frontend-balance-grant-modal', FrontendBalanceGrantModal);
registerModalKind(FrontendBalanceGrantModal.modalKind, 'frontend-balance-grant-modal');
