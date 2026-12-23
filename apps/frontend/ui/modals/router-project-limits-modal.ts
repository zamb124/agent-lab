import { html, nothing, type PropertyValues } from 'lit';
import { PlatformFormModal } from '@platform/lib/components/glass-form-modal.js';
import '@platform/lib/components/fields/platform-field.js';
import type { RouterProjectBudget, RouterProjectLimits } from '@platform/lib/events/wire/frontend.gen.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import { routerLimitWindow, validDailyAmount } from '../_helpers/router-key.js';

function limitInput(amount: RouterProjectBudget['managed_daily_limit_rub']) {
    const value = String(amount ?? '');
    return /e-/i.test(value) ? Number(value).toFixed(8) : value;
}

export class RouterProjectLimitsModal extends PlatformFormModal {
    static modalKind = 'frontend.router_project_limits';
    static override properties = {
        ...PlatformFormModal.properties,
        item: { attribute: false },
        _cap: { state: true },
        _quota: { state: true },
        _conflict: { state: true },
    };
    declare item: RouterProjectBudget;
    declare _cap: string;
    declare _quota: string;
    declare _conflict: boolean;
    private _revision = 0;
    private readonly _updateLimits = this.useOp('frontend/router_project_limits_update');
    private readonly _projects = this.useResource('frontend/router_project_limits');

    constructor() {
        super();
        this.size = 'sm';
        this._cap = '';
        this._quota = '';
        this._conflict = false;
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        this.title = this.t('router_limits.edit');
        if (changed.has('item') && this.item) {
            this._revision = this.item.revision;
            this._cap = limitInput(this.item.managed_daily_limit_rub);
            this._quota = String(this.item.byok_daily_requests ?? '');
        }
        if (Object.keys(this.formErrors).length) this.formErrors = this.validateForm();
    }

    override validateForm() {
        const errors: Record<string, string> = {};
        if (this._cap && !validDailyAmount(this._cap)) errors.cap = this.t('api_key_modal.err_limit');
        if (this._quota && (!/^[1-9]\d{0,9}$/.test(this._quota) || Number(this._quota) > 2147483647)) {
            errors.quota = this.t('router_limits.invalid');
        }
        return errors;
    }

    override async handleSubmit() {
        if (!this.item || this._conflict) return;
        const result = await this._updateLimits.run({
            project_id: this.item.project_id,
            revision: this._revision,
            managed_daily_limit_rub: this._cap ? this._cap.replace(',', '.') : null,
            byok_daily_requests: this._quota ? Number(this._quota) : null,
        } satisfies RouterProjectLimits);
        if (result !== null) this.closeAfterSave();
        else if (this._updateLimits.failureStatus === 409 || this._updateLimits.failureCode === 'router_limits_changed') {
            this._conflict = true;
            this._projects.load();
        }
    }

    private _field(name: 'quota' | 'cap', value: string) {
        return html`<div class="form-group">
            <platform-field type="string" mode="edit" data-field=${name}
                .label=${this.t('router_limits.' + name)} .placeholder=${this.t('router_limits.unlimited')}
                .error=${this.fieldError(name)} .value=${value}
                @change=${(event: CustomEvent<{value: string}>) => {
                    if (name === 'cap') this._cap = event.detail.value.trim();
                    else this._quota = event.detail.value.trim();
                    this.isDirty = true;
                }}></platform-field>
        </div>`;
    }

    private _compareLimits() {
        const current = this._projects.items.find(row => row.project_id === this.item.project_id);
        if (this._projects.loading || this._projects.refreshing) return html`<platform-spinner></platform-spinner>`;
        if (!current || current.revision <= this._revision || this._projects.error) {
            return html`<div role="alert">${this.t('router_limits.load_failed')}
                <platform-button variant="ghost" @click=${() => this._projects.load()}>
                    ${this.t('router_limits.refresh')}
                </platform-button>
            </div>`;
        }
        const quota = String(current.byok_daily_requests ?? '');
        const cap = limitInput(current.managed_daily_limit_rub);
        return html`<div role="alert">
            <strong>${this.t('router_limits.conflict')}</strong>
            <p>${this.t('router_limits.quota')} · ${quota || this.t('router_limits.unlimited')}<br>
                ${this.t('router_limits.cap')} · ${cap || this.t('router_limits.unlimited')}</p>
            <platform-button block variant="secondary" data-action="accept-current" @click=${() => {
                this.item = current;
                this.isDirty = false;
                this._conflict = false;
            }}>${this.t('router_limits.accept_current')}</platform-button>
            <platform-button block variant="ghost" data-action="keep-draft" @click=${() => {
                this._revision = current.revision;
                this._conflict = false;
            }}>${this.t('router_limits.keep_draft')}</platform-button>
        </div>`;
    }

    override renderBody() {
        if (!this.item) return nothing;
        return html`
            <form @submit=${this._onSubmit}>
                <bdi>${this.item.project_id}</bdi>
                <p class="form-hint">${routerLimitWindow(this, this.platformLocale, this.item)}</p>
                ${this._field('quota', this._quota)}
                ${this._field('cap', this._cap)}
                <p class="form-hint">${this.t('router_limits.help')}</p>
                ${this._conflict ? this._compareLimits() : nothing}
            </form>
        `;
    }

    protected override footerSubmit() {
        return { label: this.t('router_limits.save'), disabled: !this.isDirty || this._conflict || this._updateLimits.busy };
    }
}

customElements.define('frontend-router-project-limits-modal', RouterProjectLimitsModal);
registerModalKind(RouterProjectLimitsModal.modalKind, 'frontend-router-project-limits-modal');
