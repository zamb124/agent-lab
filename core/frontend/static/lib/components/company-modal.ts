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
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformFormModal } from './glass-form-modal.js';
import { registerModalKind } from '../utils/modal-registry.js';
import { COMPANIES_EVENTS } from '../events/reducers/companies.js';
import type { CompaniesState } from '../events/reducers/companies.js';
import type { SelectController } from '../events/select-controller.js';
import { formatCompanySubdomainLabel } from '../utils/company-url.js';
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

    private _finishCreate: (() => void) | null = null;
    private _debounceTimer: ReturnType<typeof setTimeout> | null = null;
    private _slugChecksSel: SelectController<CompaniesState['slugChecks']>;

    static override styles: CSSResultGroup = [
        PlatformFormModal.styles,
        css`
            .slug-status.checking { color: var(--text-secondary); }
            .slug-status.available { color: var(--success); }
            .slug-status.unavailable { color: var(--error); }
            .slug-hint { font-size: var(--text-xs); color: var(--text-secondary); margin-top: var(--space-1); }
            .slug-preview { font-size: var(--text-xs); color: var(--accent); margin-top: var(--space-1); }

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
                window.location.href = url;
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
        this._finishCreate?.();
        this._finishCreate = null;
        if (this._debounceTimer) {
            clearTimeout(this._debounceTimer);
            this._debounceTimer = null;
        }
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        this.title = this.t('company.create_title') || 'company.create_title';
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
        // PlatformFormModal keeps the controls busy until the effect finishes.
        await new Promise<void>(resolve => {
            this._finishCreate = resolve;
            this.dispatch(COMPANIES_EVENTS.CREATE_REQUESTED, {
                name: this.companyName,
                slug: this.companySlug,
            });
        });
    }

    override renderBody(): TemplateResult {
        const t = (key: string) => this.t(key) || key;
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
                ${this.error ? html`<div class="error">${this.error}</div>` : ''}
            </form>
        `;
    }

    protected override get saveInFooter(): boolean { return true; }

    override renderFooter(): TemplateResult {
        const t = (key: string) => this.t(key) || key;
        return html`
            <div class="form-actions">
                <button type="button" class="btn btn-secondary" @click=${this.close}>
                    ${t('form_modal.cancel')}
                </button>
                <button
                    type="button"
                    class="btn btn-primary"
                    @click=${() => this._performSave()}
                    ?disabled=${this.loading || this.slugChecking || !this._isAvailable()}
                >
                    ${this.loading ? t('company.creating') : t('company.submit')}
                </button>
            </div>
        `;
    }
}

customElements.define('company-modal', CompanyModal);
registerModalKind(CompanyModal.modalKind, 'company-modal');
