import { cardSurface } from '@platform/lib/styles/shared/glass.styles.js';
import { css, html, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { InstantFields } from '@platform/lib/components/fields/platform-field-date.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-button.js';
import type { FreeProviderDiagnostics, FreeProviderQuota, FreeSpendDecision } from '@platform/lib/events/wire/frontend.gen.js';
import { browserTimeZone, formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import { instantMilliseconds } from '@platform/lib/utils/instant.js';

const limits = ['requests_per_minute', 'requests_per_day', 'project_requests_per_minute'] as const;

export class LlmFreeAccess extends PlatformElement {
    static i18nNamespace = 'frontend';
    static override properties: PropertyDeclarations = {
        provider: { attribute: false }, policy: { attribute: false },
        expiry: { state: true }, checked: { state: true }, quota: { state: true }, revoking: { state: true },
    };
    declare provider: string;
    declare policy: FreeProviderDiagnostics;
    private declare expiry: string | null;
    private declare checked: boolean;
    private declare quota: Partial<FreeProviderQuota>;
    private declare revoking: boolean;
    private readonly times = new InstantFields(this);
    private readonly decision = this.useOp('frontend/llm_model_spend');
    private readonly zone = browserTimeZone();

    constructor() {
        super();
        this.expiry = null;
        this.checked = false;
        this.revoking = false;
        this.quota = {};
    }

    static override styles: CSSResultGroup = [PlatformElement.styles, css`
        :host { display: block; min-width: 0; container-type: inline-size; }
        section {
            ${cardSurface}
            display: grid; gap: var(--space-3); padding: var(--space-4);
            color: var(--text-primary); font-size: var(--text-sm);
        }
        h3, p { margin: 0; }
        p { line-height: 1.5; color: var(--text-secondary); max-width: 78ch; }
        h3 { font-size: var(--text-base); overflow-wrap: anywhere; }
        header, footer, .badges { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
        header, footer { justify-content: space-between; }
        .badges { font-size: var(--text-xs); }
        .quota-badge {
            padding: var(--space-1) var(--space-2);
            background: var(--tint);
            border-radius: var(--radius-full);
            max-width: 100%;
            overflow-wrap: anywhere;
        }
        .form { display: grid; gap: var(--space-3); grid-template-columns: minmax(0, 1fr); }
        platform-field { display: block; min-width: 0; }
        platform-field[type=boolean] { max-width: min(100%, 30rem); }
        .warning { color: var(--warning); }
        @container (min-width: 720px) {
            .form { grid-template-columns: minmax(16rem, 1.4fr) repeat(3, minmax(0, 1fr)); align-items: end; }
        }
        @container (max-width: 460px) {
            section { padding: var(--space-3); }
            footer platform-button { width: 100%; }
        }
    `];

    private label(key: string) { return this.t('settings_page.model_scoring.' + key); }

    override willUpdate(changed: PropertyValues<this>) {
        super.willUpdate(changed);
        if (changed.has('policy') && !changed.get('policy') && this.policy.quota) {
            this.quota = { ...this.policy.quota };
        }
    }

    private get needsQuota() { return this.policy.quota_required && !this.policy.quota_managed; }

    private get enteredLimits(): FreeProviderQuota | null {
        const { requests_per_minute: rpm, requests_per_day: day, project_requests_per_minute: project } = this.quota;
        if (!rpm || !day || !project || ![rpm, day, project].every(Number.isSafeInteger)
            || project < 1 || rpm < project || rpm > day) return null;
        return { requests_per_minute: rpm, requests_per_day: day, project_requests_per_minute: project };
    }

    private get validExpiry() {
        return !this.times.invalid && this.expiry !== null && instantMilliseconds(this.expiry) > Date.now();
    }

    private async submit() {
        const d = this.policy;
        if (d.managed || this.decision.busy) return;
        const payload: FreeSpendDecision = { provider: this.provider, version: d.version, confirmation: null };
        if (this.revoking) {
            if (!d.valid_until) return;
        } else {
            if (!this.checked || !this.validExpiry || !this.expiry || !d.key_count || (this.needsQuota && !this.enteredLimits)) return;
            payload.confirmation = {
                hard_limit_verified: true, valid_until: this.expiry, quota: this.needsQuota ? this.enteredLimits : null,
            };
        }
        const result = await this.decision.run(payload);
        if (!result || this.decision.error) return;
        this.checked = false;
        this.revoking = false;
        this.expiry = null;
        this.quota = {};
        this.times.reset();
    }

    override render() {
        const d = this.policy;
        const busy = this.decision.busy;
        const automatic = d.spend === 'automatic';
        const invalidLimit = this.needsQuota && !this.enteredLimits;
        const fields = this.needsQuota ? limits.map(key => html`
            <platform-field type="number" mode="edit" .label=${this.label(key)} data-limit=${key}
                ?disabled=${busy} .value=${this.quota[key] ?? null}
                @change=${(e: CustomEvent<{value: number | null}>) => {
                    this.quota = { ...this.quota, [key]: e.detail.value ?? undefined };
                }}></platform-field>`) : nothing;
        return html`<section aria-label=${this.provider} aria-busy=${String(busy)}>
            <header><h3>${this.provider} · ${this.label('spend_' + d.spend)}</h3>
                <span>${this.label('connections_checked')} · ${d.key_count}</span>
            </header>
            ${d.daily_remaining == null ? nothing : html`<p role="status">${this.label('daily_remaining')} · <strong>${d.daily_remaining}</strong></p>`}
            ${d.valid_until ? html`<p>${this.label(automatic ? 'observation_valid_to' : 'valid_to')} · ${formatPlatformDateTime(d.valid_until, this.platformLocale)}</p>` : nothing}
            ${d.quota ? html`<div class="badges">${limits.map(k => html`<span class="quota-badge">${this.label(k)} · ${d.quota?.[k]}</span>`)}</div>` : nothing}
            ${d.managed ? html`<p>${this.label('managed_approval')}</p>`
                : this.revoking ? html`<p>${this.label('revoke_hint')}</p>
                    <footer>
                        <platform-button variant="secondary" ?disabled=${busy} @click=${() => { this.revoking = false; }}>${this.label('decision_cancel')}</platform-button>
                        <platform-button data-action="confirm-revoke" .loading=${busy} @click=${() => this.submit()}>${this.label('revoke_confirm')}</platform-button>
                    </footer>`
                : html`
                    ${automatic ? html`<p>${this.label('automatic_hint')}</p>` : d.key_count ? html`
                        <p>${this.label('verification_hint')}</p>
                        ${this.needsQuota ? html`<p>${this.label('quota_hint')}</p>` : nothing}
                        <div class="form">
                            <platform-field type="datetime" mode="edit" .config=${{ timezone: this.zone }} ?disabled=${busy}
                                @instant-validity=${this.times.onValidity} .label=${this.label('valid_to') + ' · ' + this.zone} .value=${this.expiry}
                                @change=${(e: CustomEvent<{value: string | null}>) => { this.expiry = e.detail.value; }}></platform-field>
                            ${fields}
                        </div>
                        ${this.expiry && !this.validExpiry ? html`<p class="warning" role="alert">${this.label('future_required')}</p>` : nothing}
                        ${invalidLimit && limits.every(k => this.quota[k] != null) ? html`<p class="warning" role="alert">${this.label('invalid_limits')}</p>` : nothing}
                        <platform-field type="boolean" mode="edit" .label=${this.label('verified_at_provider')}
                            .value=${this.checked} ?disabled=${busy}
                            @change=${(e: CustomEvent<{value: boolean}>) => { this.checked = e.detail.value === true; }}></platform-field>
                    ` : html`<p>${this.label('meta_no_key')}</p>`}
                    <footer>
                        ${d.key_count && !automatic ? html`<platform-button data-action="confirm-spend" .loading=${busy}
                            ?disabled=${!this.checked || !this.validExpiry || invalidLimit}
                            @click=${() => this.submit()}>${this.label('confirm_spend')}</platform-button>` : nothing}
                        ${d.valid_until ? html`<platform-button variant="secondary" data-action="revoke" ?disabled=${busy}
                            @click=${() => { this.revoking = true; }}>${this.label('revoke')}</platform-button>` : nothing}
                    </footer>
                `}
        </section>`;
    }
}

customElements.define('llm-free-access', LlmFreeAccess);
