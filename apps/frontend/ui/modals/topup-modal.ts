/** Review one immutable order before redirecting to the bank. */
import { isValidEmail } from '@platform/lib/utils/validators.js';
import { renderSupportLink } from '@platform/lib/components/support-link.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { instantMilliseconds, readInstantMilliseconds } from '@platform/lib/utils/instant.js';
import type { PaymentQuote } from '@platform/lib/events/wire/frontend.gen.js';
import { html, css, nothing } from 'lit';
import { billingReadOnly, invoiceDownloadUrl } from '../app/billing-access.js';
import { PlatformFormModal } from '@platform/lib/components/glass-form-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import { formatPlatformCurrencyRub } from '@platform/lib/utils/format-platform-number.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-button.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues} from 'lit';
import type { OpController } from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';

function isQuote(value: unknown): value is PaymentQuote {
    return isPlainRecord(value) && typeof value.quote_id === 'string' && typeof value.digest === 'string'
        && typeof value.text === 'string' && typeof value.action === 'string'
        && typeof value.expires_at === 'string' && readInstantMilliseconds(value.expires_at) !== null;
}

type IssuedInvoice = {number: string; purpose: string | null};

function confirmedInvoice(result: unknown, quoteId: string, amount: number): IssuedInvoice | null {
    const number = 'LX-' + quoteId.toUpperCase();
    if (!isPlainRecord(result) || result.provider !== 'invoice' || result.amount !== amount
        || result.transaction_id !== number || result.payment_url !== invoiceDownloadUrl(number)) return null;
    if (result.status === 'success') return {number, purpose: null};
    const purpose = result.payment_purpose;
    return result.status === 'pending' && typeof purpose === 'string' && purpose.includes(number)
        ? {number, purpose} : null;
}

const AMOUNT_MIN = 100;
const AMOUNT_PRESETS = Object.freeze([100, 500, 1000, 5000]);

export class FrontendTopupModal extends PlatformFormModal {
    static modalKind = 'frontend.billing_topup';
    static i18nNamespace = 'frontend';

    static override styles: CSSResultGroup = [
        PlatformFormModal.styles,
        css`
            :host {
                --modal-body-min-block-size: 0px;
            }

            :host .fullscreen-btn {
                display: none !important;
            }

            .issued {display:grid; grid-template-columns:minmax(0, 1fr); gap:var(--space-3); min-width:0}
            .issued strong {font-variant-numeric:tabular-nums; font-size:var(--text-2xl)}
            .issued code {font-size:var(--text-xs); user-select:all; color:var(--text-secondary)}
            .issued .btn {
                min-width:0;
                min-height:44px;
                height:auto;
                white-space:normal;
                text-align:center;
                line-height:1.35;
            }
            .issued p {margin:0}
            .review {
                background: var(--glass-solid-medium);
                border-radius: var(--radius-md);
                padding: var(--space-4);
                line-height: 1.55;
                overflow-wrap: anywhere;
            }
            .hint {
                color: var(--text-secondary);
                font-size: var(--text-sm);
            }
            form {
                display: flex;
                flex-direction: column;
                gap: var(--space-4);
            }

            .methods, .presets {
                display: grid;
                grid-template-columns: repeat(2, minmax(0, 1fr));
                gap: var(--space-2);
            }
            .methods button { min-width: 0; min-height: 44px; white-space: normal; }

            @media (min-width: 481px) {
                .presets { grid-template-columns: repeat(4, minmax(0, 1fr)); }
            }
        `,
    ];

    static override properties: PropertyDeclarations = {
        ...PlatformFormModal.properties,
        _amount: { state: true },
        needsReceiptEmail: { type: Boolean },
        _email: { state: true },
        invoice: { type: Boolean }, card: { type: Boolean },
    }
    declare _amount: number | null;
    private quote: PaymentQuote | null = null;
    private deadline?: ReturnType<typeof setTimeout>;
    private message = '';

    declare needsReceiptEmail: boolean;
    declare _email: string;
    declare invoice: boolean;
    declare card: boolean;
    private channel: 'card' | 'invoice' | null = null;
    private issued: IssuedInvoice | null = null;

    private get askEmail() { return this.method === 'card' && this.needsReceiptEmail; }
    private get method() { return this.channel ?? (this.invoice ? 'invoice' : 'card'); }

    constructor() {
        super();
        this._amount = AMOUNT_MIN;
        this._email = '';
        this.size = 'sm';
        this._topup = this.useOp('frontend/billing_topup');
        this.preview = this.useOp('frontend/billing_topup_quote');
        this._locale = this.select((s) => {
            const locale = s.i18n.locale;
            if (typeof locale !== 'string' || locale.length === 0) {
                throw new Error('FrontendTopupModal: i18n.locale is required');
            }
            return locale;
        });
    }
    private _topup: OpController;
    private preview: OpController;
    private _locale: SelectController<string>;

    override disconnectedCallback() {
        clearTimeout(this.deadline);
        super.disconnectedCallback();
    }

    private get expired() {
        return this.quote !== null && instantMilliseconds(this.quote.expires_at) <= Date.now();
    }


    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (this.issued) this.title = this.t(this.issued.purpose ? 'topup_modal.issued' : 'topup_modal.paid');
        else if (this.quote) this.title = this.t(this.method === 'invoice' ? 'topup_modal.check_invoice' : 'topup_modal.review');
        else this.title = this.t(this.invoice && !this.card ? 'topup_modal.invoice_header' : 'topup_modal.header');
    }

    override validateForm() {
        const errors: Record<string, string> = {};
        if (this.askEmail && (!isValidEmail(this._email) || this._email.trim().length > 254)) {
            errors.email = this.t('topup_modal.err_email');
        }
        const amount =
            typeof this._amount === 'number' && Number.isFinite(this._amount) ? this._amount : null;
        if (amount === null) {
            errors.amount = this.t('topup_modal.err_amount_required');
            return errors;
        }
        if (amount <= 0 || amount > 1_000_000 || Number(amount.toFixed(2)) !== amount) {
            errors.amount = this.t('topup_modal.err_amount_invalid');
        } else if (amount < AMOUNT_MIN) {
            errors.amount = this.t('topup_modal.err_amount_min');
        }
        return errors;
    }

    override async handleSubmit() {
        if (this.issued) return;
        const amount = this._amount;
        if (amount === null || this.preview.busy || this._topup.busy) return;
        this.message = '';
        const order = { amount, method: this.method, ...(this.askEmail ? { receipt_email: this._email.trim() } : {}) };
        if (!this.quote || this.expired) {
            const result = await this.preview.run(order);
            if (!this.isConnected || amount !== this._amount || order.method !== this.method
                || order.receipt_email !== (this.askEmail ? this._email.trim() : undefined)) return;
            if (isQuote(result)) {
                this.quote = result;
                clearTimeout(this.deadline);
                this.deadline = setTimeout(() => this.requestUpdate(),
                    Math.max(0, instantMilliseconds(result.expires_at) - Date.now() + 100));
            } else {
                this.message = this.t(this.method === 'invoice' ? 'topup_modal.invoice_unavailable' : 'topup_modal.unavailable');
            }
        } else {
            const { quote_id, digest } = this.quote;
            const result = await this._topup.run({ ...order, quote_id, digest, confirmed: true });
            if (this.method === 'invoice') this.issued = confirmedInvoice(result, quote_id, amount);
            if (this.method === 'card' && result) {
                this.closeAfterSave();
            } else if (this.issued) {
                this.isDirty = false;
                clearTimeout(this.deadline);
            } else this.message = this.t(this.method === 'invoice' ? 'topup_modal.invoice_pending' : 'topup_modal.pending');
        }
        this.requestUpdate();
    }

    _setAmount(amount: number | null) {
        this.quote = null;
        this.message = '';
        clearTimeout(this.deadline);
        this._amount = amount;
        this.isDirty = true;
    }

    private renderFailure() {
        return this.message ? html`<p role="alert">${this.message}</p>
            ${renderSupportLink(this.t('menu.support', null, 'platform'), {
                className: 'btn btn-secondary', icon: 'help', topic: 'topup', personal: true,
            })}` : nothing;
    }

    override renderBody() {
        const amountNum = typeof this._amount === 'number' && Number.isFinite(this._amount) ? this._amount : null;
        const locale = this._locale.value;
        const issued = this.issued;
        const purpose = issued?.purpose;
        if (issued) return html`<section class="review issued">
            <strong>${formatPlatformCurrencyRub(amountNum ?? 0, locale, {minimumFractionDigits:2})}</strong>
            <code style="overflow-wrap:anywhere">${issued.number}</code>
            <a class="btn btn-primary" download href=${invoiceDownloadUrl(issued.number)}>${this.t('topup_modal.pdf')}</a>
            ${purpose ? html`<button type="button" class="btn btn-secondary"
                @click=${() => this.copyToClipboard(purpose, {
                    success_i18n_key: 'topup_modal.copied', error_i18n_key: 'topup_modal.clipboard_error',
                })}>${this.t('topup_modal.copy_purpose')}</button>` : nothing}
            <p class="hint">${this.t(purpose ? 'topup_modal.later' : 'topup_modal.paid_hint')}</p>
        </section>`;
        if (this.quote) return html`<section class="review">
            <div>${this.quote.text}</div>
            ${this.askEmail ? html`<p>${this.t('topup_modal.receipt_email')} · ${this._email.trim()}</p>` : nothing}
            <p class="hint">${this.t(this.expired ? 'topup_modal.expired' : this.method === 'invoice' ? 'topup_modal.before_invoice' : 'topup_modal.before_bank')}</p>
            <button type="button" class="btn btn-ghost" ?disabled=${this._topup.busy || this.preview.busy}
                @click=${() => { this._setAmount(amountNum); this.requestUpdate(); }}>
                ${this.t('topup_modal.edit')}
            </button>
            ${this.renderFailure()}
        </section>`;
        return html`
            <form @submit=${this._onSubmit} @input=${() => { this.isDirty = true; }}>
                ${this.invoice && this.card ? html`<div class="methods" role="group" aria-label=${this.t('topup_modal.choose')}>
                    ${(['invoice', 'card'] as const).map(method => html`<button type="button" class=${'btn ' + (this.method === method ? 'btn-primary' : 'btn-secondary')}
                        ?disabled=${this.preview.busy} aria-pressed=${this.method === method}
                        @click=${() => { this.channel = method; this.message = ''; this.requestUpdate(); }}>${this.t('topup_modal.by_' + method)}</button>`)}
                </div>` : ''}
                <platform-field
                    type="number" ?disabled=${this.preview.busy}
                    mode="edit"
                    .label=${this.t('topup_modal.label_amount')}
                    .hint=${this.t('topup_modal.amount_hint')}
                    .value=${amountNum}
                    @change=${(e: CustomEvent) => {
                        if (!e.detail) {
                            throw new Error('topup modal: amount change expects detail');
                        }
                        const v = e.detail.value;
                        if (v !== null && typeof v !== 'number') {
                            throw new Error('topup modal: amount expects numeric detail.value or null');
                        }
                        this._setAmount(v);
                    }}
                ></platform-field>
                <div class="presets" role="group" aria-label=${this.t('topup_modal.presets_label')}>
                    ${AMOUNT_PRESETS.map((preset) => html`
                        <platform-button
                            block ?disabled=${this.preview.busy}
                            density="compact"
                            variant=${amountNum === preset ? 'primary' : 'ghost'}
                            type="button"
                            @click=${() => this._setAmount(preset)}
                        >
                            ${formatPlatformCurrencyRub(preset, locale, {
                                minimumFractionDigits: 0,
                                maximumFractionDigits: 0,
                            })}
                        </platform-button>
                    `)}
                </div>
                ${this.renderFieldError('amount')}
                ${this.askEmail ? html`<platform-field
                    type="string" mode="edit" input-type="email" ?disabled=${this.preview.busy}
                    .label=${this.t('topup_modal.receipt_email')}
                    .hint=${this.t('topup_modal.email_hint')}
                    .value=${this._email}
                    .error=${this._email ? this.validateForm().email ?? '' : ''}
                    @change=${(event: CustomEvent) => {
                        this._email = typeof event.detail?.value === 'string' ? event.detail.value : '';
                    }}
                ></platform-field>` : nothing}
                ${this.renderFailure()}
            </form>
        `;
    }

    override renderFooter() {
        if (!this.issued) return super.renderFooter();
        return html`<div class="form-footer"><platform-button variant="primary"
            @click=${() => this.closeAfterSave()}>${this.t('topup_modal.close')}</platform-button></div>`;
    }

    protected override footerSubmit() {
        return {
            label: this.quote && !this.expired ? this.quote.action : this.t('topup_modal.submit'),
            disabled: Object.keys(this.validateForm()).length > 0,
            busy: this._topup.busy || this.preview.busy,
        };
    }
}

if (!billingReadOnly) {
    customElements.define('frontend-topup-modal', FrontendTopupModal);
    registerModalKind(FrontendTopupModal.modalKind, 'frontend-topup-modal');
}
