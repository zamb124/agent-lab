/**
 * company-modal — окно создания компании.
 *
 * Открытие: dispatch CoreEvents.UI_MODAL_OPEN { kind: 'platform.company_create' }.
 * Закрытие: this.close() / this.closeAfterSave() (dispatch CoreEvents.UI_MODAL_CLOSE).
 *
 * Логика:
 *   - проверка slug — dispatch COMPANIES_EVENTS.SLUG_CHECK_REQUESTED, ответ берётся
 *     селектором из state.companies.slugChecks[slug];
 *   - создание компании — dispatch COMPANIES_EVENTS.CREATE_REQUESTED, по CREATED
 *     модалка закрывается, затем переход в компанию или обновление сессии на месте.
 */
import './fields/platform-field.js';
import { presentAgreement } from '../events/effects/companies.effect.js';
import type { Party } from '../events/wire/frontend.gen.js';
import type { Agreement } from './agreement.js';
import { agreementStyles } from './agreement.styles.js';
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformFormModal } from './glass-form-modal.js';
import { registerModalKind } from '../utils/modal-registry.js';
import { COMPANIES_EVENTS } from '../events/reducers/companies.js';
import type { CompaniesState } from '../events/reducers/companies.js';
import type { SelectController } from '../events/select-controller.js';
import { companyReturnPath, formatCompanySubdomainLabel } from '../utils/company-url.js';
import { isPlainRecord } from '../events/payload.js';

function payloadString(payload: unknown, field: string): string | undefined {
    if (!isPlainRecord(payload)) return undefined;
    const value = payload[field];
    return typeof value === 'string' && value.length > 0 ? value : undefined;
}

const TRANSLIT: Record<string, string> = {
    'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ё': 'yo', 'ж': 'zh',
    'з': 'z', 'и': 'i', 'й': 'y', 'к': 'k', 'л': 'l', 'м': 'm', 'н': 'n', 'о': 'o',
    'п': 'p', 'р': 'r', 'с': 's', 'т': 't', 'у': 'u', 'ф': 'f', 'х': 'h', 'ц': 'ts',
    'ч': 'ch', 'ш': 'sh', 'щ': 'sch', 'ъ': '', 'ы': 'y', 'ь': '', 'э': 'e', 'ю': 'yu', 'я': 'ya',
};

function _slugify(text: string): string {
    if (!text) return '';
    let slug = text.toLowerCase();
    for (const [cyr, lat] of Object.entries(TRANSLIT)) {
        slug = slug.replace(new RegExp(cyr, 'g'), lat);
    }
    slug = slug.replace(/[^a-z0-9-]/g, '-');
    slug = slug.replace(/-+/g, '-');
    slug = slug.replace(/^-+|-+$/g, '');
    return slug;
}

export class CompanyModal extends PlatformFormModal {
    static modalKind = 'platform.company_create';

    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        ...PlatformFormModal.properties,
        resumeOnCreate: { type: Boolean, attribute: false },
        companyName: { state: true },
        companySlug: { state: true },
        slugTouched: { state: true },
        slugChecking: { state: true },
        error: { state: true },
    };
    declare resumeOnCreate: boolean;
    declare companyName: string;
    declare companySlug: string;
    declare slugTouched: boolean;
    declare slugChecking: boolean;
    declare error: string;

    private kind = '';
    private authority = '';
    private inn = '';
    private registeredName = '';
    private agreement: Agreement | null = null;
    private expiryTimer?: ReturnType<typeof setTimeout>;
    private _finishCreate: (() => void) | null = null;
    private _debounceTimer: ReturnType<typeof setTimeout> | null = null;
    private _slugChecksSel: SelectController<CompaniesState['slugChecks']>;

    static override styles: CSSResultGroup = [
        PlatformFormModal.styles,
        agreementStyles,
        css`
            .modal-subtitle {
                margin: 0 0 var(--space-3); font-size: var(--text-sm); color: var(--text-secondary);
            }
            .form-group { margin: 0 0 var(--space-3); }
            .form-group:last-child { margin-bottom: 0; }
            .choices { display: grid; gap: var(--space-2); grid-template-columns: repeat(2, minmax(0, 1fr)); }
            .choices .btn {
                white-space: normal; height: auto; min-height: 44px; padding: var(--space-2);
                font-size: var(--text-sm); line-height: 1.35; text-wrap: balance; overflow-wrap: anywhere;
            }
            @media (max-width: 480px) {
                .modal-subtitle, .form-group { margin-bottom: var(--space-2); }
                .agreement-header { margin-bottom: var(--space-2); }
                .agreement-header button { font-size: var(--text-sm); }
            }
            .choices .btn[aria-pressed=true] { font-weight: 600; }
            .choices .btn:focus-visible { outline: var(--focus-outline); outline-offset: 2px; }
            .form-group > p { margin: 0 0 var(--space-2); font-weight: 600; font-size: var(--text-sm); }
            .agreement-header > div { flex: 1 1 11rem; min-width: 0; display: grid; gap: var(--space-1); }
            .agreement-header span, .customer-hint, .slug-preview {
                font-size: var(--text-sm); color: var(--text-secondary); line-height: 1.45; overflow-wrap: anywhere;
            }
            .customer-hint { margin: var(--space-2) 0; }
            .agreement-header > button { padding: var(--space-2) var(--space-3); }
            .form-footer > platform-button { min-width: 0; max-width: 100%; }
            .agreement-header { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2);
                justify-content: space-between; margin-bottom: var(--space-4); overflow-wrap: anywhere; }
            .slug-status.checking { color: var(--text-secondary); }
            .slug-status.available { color: var(--success); }
            .slug-status.unavailable { color: var(--error); }
            .slug-hint { font-size: var(--text-xs); color: var(--text-secondary); margin-top: var(--space-1); }
            .slug-preview { color: var(--accent); margin-top: var(--space-1); }

            .error {
                margin-top: var(--space-3); padding: var(--space-3);
                background: rgba(255, 59, 48, 0.1);
                border: 1px solid rgba(255, 59, 48, 0.3);
                border-radius: var(--radius-sm);
                color: var(--error); font-size: var(--text-sm); text-align: center;
            }
        `,
    ];

    constructor() {
        super();
        this.resumeOnCreate = false;
        this.companyName = '';
        this.companySlug = '';
        this.slugTouched = false;
        this.slugChecking = false;
        this.error = '';
        this._slugChecksSel = this.select((s) => s.companies.slugChecks);
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.useEvent(COMPANIES_EVENTS.SLUG_CHECKED, (e) => {
            const slug = payloadString(e.payload, 'slug');
            if (slug === this.companySlug) {
                this.slugChecking = false;
            }
        });
        this.useEvent(COMPANIES_EVENTS.SLUG_CHECK_FAILED, (e) => {
            const slug = payloadString(e.payload, 'slug');
            if (slug === this.companySlug) {
                this.slugChecking = false;
                this.error = payloadString(e.payload, 'message')
                    || (this.t('company.slug_check_error') || 'company.slug_check_error');
            }
        });
        this.useEvent(COMPANIES_EVENTS.CREATED, (e) => {
            if (!this._finishCreate) return;
            this._finishCreate();
            this._finishCreate = null;
            this.closeAfterSave();
            if (this.resumeOnCreate) return;
            const url = payloadString(e.payload, 'redirect_url');
            if (url) {
                const path = companyReturnPath(new URL(window.location.href));
                if (path) window.location.replace(new URL(path, url).href);
                else window.location.href = url;
            } else {
                window.location.reload();
            }
        });
        this.useEvent(COMPANIES_EVENTS.CREATE_FAILED, (e) => {
            if (!this._finishCreate) return;
            this._finishCreate();
            this._finishCreate = null;
            this.error = payloadString(e.payload, 'message')
                || (this.t('company.error_create') || 'company.error_create');
        });
    }

    override disconnectedCallback(): void {
        super.disconnectedCallback();
        clearTimeout(this.expiryTimer);
        this._finishCreate?.();
        this._finishCreate = null;
        if (this._debounceTimer) {
            clearTimeout(this._debounceTimer);
            this._debounceTimer = null;
        }
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        this.title = this.t(this.agreement ? 'agreement.step' : 'company.create_title');
    }

    _slugCheck(): { available: boolean } | null {
        const slug = this.companySlug;
        if (!slug || slug.length < 3) return null;
        const checks = this._slugChecksSel.value;
        const found = checks[slug];
        return found === undefined ? null : found;
    }

    _slugError(): string {
        if (!this.companySlug) return '';
        if (this.companySlug.length < 3) return this.t('company.slug_min') || 'company.slug_min';
        const r = this._slugCheck();
        if (r && r.available === false) return this.t('company.slug_taken') || 'company.slug_taken';
        return '';
    }

    _isAvailable(): boolean | null {
        const r = this._slugCheck();
        return r && r.available === true;
    }

    _onName(e: CustomEvent<{ value: string }>) {
        this.companyName = e.detail.value;
        this.isDirty = true;
        if (!this.slugTouched) {
            this.companySlug = _slugify(this.companyName).slice(0, 63).replace(/-+$/, '');
            this._scheduleSlugCheck();
        }
    }

    _onSlug(e: CustomEvent<{ value: string }>) {
        this.companySlug = e.detail.value.toLowerCase().replace(/[^a-z0-9-]/g, '').slice(0, 63);
        this.slugTouched = true;
        this.isDirty = true;
        this._scheduleSlugCheck();
    }

    _scheduleSlugCheck(): void {
        this.slugChecking = false;
        if (this._debounceTimer) clearTimeout(this._debounceTimer);
        this._debounceTimer = setTimeout(() => {
            if (!this.companySlug || this.companySlug.length < 3) return;
            const checks = this._slugChecksSel.value;
            if (checks[this.companySlug] !== undefined) return;
            this.slugChecking = true;
            this.dispatch(COMPANIES_EVENTS.SLUG_CHECK_REQUESTED, { slug: this.companySlug });
        }, 400);
    }

    override validateForm(): Record<string, string> {
        const errs: Record<string, string> = {};
        if (!this.companyName.trim()) {
            errs.name = this.t('company.error_name_required') || 'company.error_name_required';
        }
        if (!this.companySlug || this.companySlug.length < 3) {
            errs.slug = this.t('company.error_slug_invalid') || 'company.error_slug_invalid';
        }
        if (!this._isAvailable()) {
            errs.slug = this.t('company.error_slug_taken') || 'company.error_slug_taken';
        }
        return errs;
    }

    override async handleSubmit(): Promise<void> {
        this.error = '';
        const draft = { name: this.companyName.trim(), slug: this.companySlug };
        const proposal = this.agreement;
        if (!proposal || proposal.expired) {
            const party = this.customer;
            if (!party) return;
            const { Agreement, isOffer } = await import('./agreement.js');
            if (!this.isConnected) return;
            const offer = await presentAgreement({
                draft, party,
            }).catch((failure: unknown) => {
                if (this.isConnected) this.error = failure instanceof Error ? failure.message : this.t('company.error_create');
                return null;
            });
            if (!this.isConnected) return;
            if (this.error) return;
            if (isOffer(offer)) {
                this.agreement = new Agreement(offer);
                clearTimeout(this.expiryTimer);
                this.expiryTimer = this.agreement.watchExpiry(() => this.requestUpdate());
            } else {
                this.error = this.t('company.error_create');
            }
            return;
        }
        if (!proposal.ready) return;
        await new Promise<void>(resolve => {
            this._finishCreate = resolve;
            this.dispatch(COMPANIES_EVENTS.CREATE_REQUESTED, { draft, confirmation: proposal.confirmation() });
        });
    }

    private get customer(): Party | null {
        const { kind, authority, inn } = this;
        if (kind !== 'personal' && kind !== 'self_employed' && kind !== 'company' && kind !== 'entrepreneur') return null;
        if (authority !== 'director' && authority !== 'proxy' && authority !== 'self') return null;
        if (kind === 'company' ? authority === 'self' : authority !== 'self') return null;
        if (!/^[0-9]*$/.test(inn) || inn.length !== (kind === 'company' ? 10 : kind === 'entrepreneur' ? 12 : 0)) return null;
        const registered_name = this.registeredName.trim();
        if (inn && (registered_name.length < 2 || registered_name.length > 180)) return null;
        return { kind, authority, inn, registered_name };
    }

    private choices(field: 'kind' | 'authority', options: string[], label: string) {
        return html`<div class="form-group">
            <p>${this.t(label)}</p>
            <div class="choices" role="group" aria-label=${this.t(label)}>
                ${options.map(option => html`
                    <button data-option=${option} class="btn ${this[field] === option ? 'btn-primary' : 'btn-secondary'}"
                        type="button" aria-pressed=${this[field] === option ? 'true' : 'false'}
                        ?disabled=${this.loading} @click=${() => {
                            if (this[field] === option) return;
                            if (field === 'kind') {
                                this.authority = option === 'company' ? '' : 'self';
                                this.inn = '';
                                this.registeredName = '';
                            }
                            this[field] = option;
                            this.isDirty = true;
                            this.requestUpdate();
                        }}>${this.t('agreement.' + option)}</button>
                `)}
            </div>
        </div>`;
    }

    override renderBody(): TemplateResult {
        const t = (key: string) => this.t(key) || key;
        if (this.agreement) return html`
            <div class="agreement-header">
                <div>
                    <strong>${this.companyName}</strong>
                    <span>${t('agreement.' + this.kind)}${this.kind === 'company' ? ' · ' + t('agreement.' + this.authority) : ''}</span>
                    ${this.registeredName.trim() ? html`<strong>${this.registeredName.trim()}</strong>` : ''}
                    ${this.inn ? html`<span>${t('agreement.inn')} ${this.inn}</span>` : ''}
                </div>
                <button class="btn btn-secondary" type="button" ?disabled=${this.loading}
                    @click=${() => {
                        this.agreement = null;
                        this.error = '';
                        clearTimeout(this.expiryTimer);
                        this.requestUpdate();
                    }}>${t('agreement.back')}</button>
            </div>
            <p class="customer-hint">${t('agreement.free')}</p>
            ${this.agreement.render(t, () => this.requestUpdate(), this.loading, this.platformLocale)}
            ${this.error ? html`<div role="alert" class="error">${this.error}</div>` : ''}
        `;
        const slugErr = this._slugError();
        const isAvail = this._isAvailable();
        return html`
            <p class="modal-subtitle">${t('company.create_subtitle')}</p>
            <form @submit=${this._onSubmit}>
                <div class="form-group">
                    <platform-field type="string" mode="edit" required
                        .label=${t('company.name_label')}
                        .value=${this.companyName}
                        .placeholder=${t('company.name_placeholder')}
                        .error=${this.formErrors.name}
                        ?disabled=${this.loading}
                        @change=${this._onName}
                    ></platform-field>
                </div>
                <div class="form-group">
                    <platform-field type="string" mode="edit" required pattern="[-a-z0-9]+" minlength="3" maxlength="63"
                        .label=${t('company.slug_label')}
                        .value=${this.companySlug}
                        .error=${slugErr}
                        placeholder="moya-kompaniya"
                        ?disabled=${this.loading}
                        @change=${this._onSlug}
                    >
                        ${this.slugChecking
                            ? html`<span slot="suffix" class="slug-status checking">…</span>`
                            : isAvail ? html`<span slot="suffix" class="slug-status available">✓</span>` : ''}
                    </platform-field>
                    ${slugErr ? '' : this.companySlug
                        ? html`<div class="slug-preview">${formatCompanySubdomainLabel(this.companySlug)}</div>`
                        : html`<div class="slug-hint">${t('company.slug_hint')}</div>`}
                </div>
                ${this.choices('kind', ['personal', 'company', 'self_employed', 'entrepreneur'], 'agreement.title')}
                ${this.kind === 'company' ? this.choices('authority', ['director', 'proxy'], 'agreement.role') : ''}
                ${this.kind === 'company' || this.kind === 'entrepreneur' ? html`
                    <platform-field type="string" mode="edit" required inputmode="numeric"
                        .label=${t(this.kind === 'company' ? 'agreement.inn_company' : 'agreement.inn_ip')}
                        .error=${this.inn && !/^[0-9]+$/.test(this.inn) ? t('agreement.digits') : ''}
                        .value=${this.inn} ?disabled=${this.loading} maxlength=${this.kind === 'company' ? 10 : 12}
                        @change=${(e: CustomEvent<{ value: string }>) => {
                            this.inn = e.detail.value.trim();
                            this.requestUpdate();
                        }}></platform-field>
                    <platform-field type="string" mode="edit" required maxlength="180"
                        .label=${t(this.kind === 'company' ? 'agreement.legal_name' : 'agreement.ip_name')}
                        .value=${this.registeredName} ?disabled=${this.loading}
                        @change=${(e: CustomEvent<{ value: string }>) => {
                            this.registeredName = e.detail.value;
                            this.requestUpdate();
                        }}></platform-field>
                    <p class="customer-hint">${t('agreement.customer_hint')}</p>` : ''}
                ${this.error ? html`<div class="error">${this.error}</div>` : ''}
            </form>
        `;
    }

    protected override footerSubmit() {
        const proposal = this.agreement;
        if (!proposal) return {
            label: this.t('agreement.start'),
            disabled: this.slugChecking || !this._isAvailable() || !this.companyName.trim() || !this.customer,
        };
        if (proposal.expired) return { label: this.t('agreement.retry'), disabled: false };
        return { label: proposal.offer.action, disabled: !proposal.ready };
    }
}

customElements.define('company-modal', CompanyModal);
registerModalKind(CompanyModal.modalKind, 'company-modal');
