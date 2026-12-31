import { css, html, nothing } from 'lit';
import { keyed } from 'lit/directives/keyed.js';
import { privateWsPayload } from '@platform/lib/events/factories/async-op.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';
import type { ProviderBalance } from '@platform/lib/events/wire/frontend.gen.js';
import { balanceAmount } from './provider-balances.js';

export interface CompanyConnection {
    provider: string;
    label: string;
    ref: string;
    version: string;
    key_masked: string;
    base_url: string | null;
}

type KeyDraft = { current?: CompanyConnection | undefined; label: string; secret: string; address: string };

export class CompanyProviderKeys extends PlatformElement {
    static override properties = {
        provider: { attribute: false }, company: { attribute: false }, connections: { attribute: false },
        speechOnly: { attribute: false }, tasks: { attribute: false }, balances: { attribute: false }, _draft: { state: true },
    };
    declare provider: string;
    declare speechOnly: boolean;
    declare company: string;
    declare connections: CompanyConnection[];
    declare tasks: Map<string, string[]>;
    declare balances: ProviderBalance[];
    declare private _draft: KeyDraft | null;
    private readonly _change = this.useOp('frontend/ai_connection_change');

    static override styles = css`
        :host { display: grid; align-content: start; gap: var(--space-3); min-width: 0; container-type: inline-size; }
        .line, .actions, .identity, .links {
            display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2); min-width: 0;
        }
        .line { justify-content: space-between; }
        .identity { overflow-wrap: anywhere; font-size: var(--text-sm); }
        .identity strong { font-weight: var(--font-semibold); }
        .identity code { color: var(--text-secondary); font-size: var(--text-sm); }
        .identity platform-icon { color: var(--success); }
        .account { display: grid; gap: var(--space-1); border-bottom: 1px solid var(--glass-border-subtle); padding-bottom: var(--space-2); }
        .hint, .links { font-size: var(--text-sm); line-height: var(--leading-normal); margin: 0; color: var(--text-secondary); }
        .links { font-size: var(--text-xs); }
        .form { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 3fr); gap: var(--space-3); }
        .form platform-field { min-width: 0; }
        .actions { justify-content: end; }
        .save { margin-inline-start: auto; }
        details { font-size: var(--text-sm); color: var(--text-secondary); }
        details[open] { flex: 1 1 100%; }
        details summary { gap: var(--space-2); }
        details[open] platform-field { margin-block: var(--space-2); }
        .line:has(details) { align-items: start; }
        [role=alert] { color: var(--error); font-size: var(--text-sm); }
        .status { color: var(--text-secondary); font-size: var(--text-xs); }
        @container (max-width: 30rem) {
            .form { grid-template-columns: minmax(0, 1fr); gap: var(--space-2); }
            .actions { justify-content: start; }
        }
    `;

    private _text(key: string) { return this.t('settings_page.ai_providers.' + key); }

    private _start(current?: CompanyConnection) {
        this._draft = { current, label: current?.label ?? '', secret: '', address: '' };
    }

    private async _remove(row: CompanyConnection) {
        if (!await platformConfirm(this.t('settings_page.ai_providers.remove_key_confirm', { label: row.label }), {
            variant: 'danger', confirmVariant: 'danger', title: this._text('remove_key'),
            confirmText: this._text('remove_key'), cancelText: this.t('api_key_modal.cancel'),
        }) || !this.isConnected || this._change.busy) return;
        await this._change.run({
            action: 'remove', company_id: this.company, provider: this.provider, ref: row.ref, expected: row.version,
        });
    }

    private async _save(draft: KeyDraft, label: string) {
        const { current, secret } = draft;
        if (this._change.busy || !secret.trim() || !label) return;
        const result = await this._change.run(privateWsPayload({
            action: 'save', company_id: this.company, provider: this.provider, label,
            ref: current?.ref, expected: current?.version,
            ...(!this.speechOnly && draft.address.trim() ? { base_url: draft.address.trim() } : {}),
        }, { api_key: secret.trim() }));
        if (result?.success && this.isConnected) {
            this._draft = null;
            this.emit('key-saved', { provider: this.provider, label });
        }
    }

    private _editor(draft: KeyDraft) {
        const current = draft.current;
        const defaultName = this.connections.length ? '' : this._text('primary');
        const label = draft.label.trim() || defaultName;
        const duplicate = this.connections.some(row => row.ref !== current?.ref && row.label.toLowerCase() === label.toLowerCase());
        const stale = current && !this.connections.some(row => row.ref === current.ref && row.version === current.version);
        const busy = this._change.busy;
        return keyed(current?.ref ?? 'create', html`
            <p class="hint">${current ? this._text('replace_help') : this._text('key_help')}</p>
            <div class="form">
                <platform-field type="string" mode="edit" .label=${this._text('key_name')}
                    .value=${draft.label} .placeholder=${defaultName || this._text('key_example')} ?disabled=${busy}
                    @change=${(event: CustomEvent<{value: string}>) => {
                        this._draft = { ...draft, label: event.detail.value };
                    }}></platform-field>
                <platform-field type="string" input-type="password" mode="edit" ?disabled=${busy}
                    .value=${draft.secret} .label=${this._text(current ? 'new_key' : 'api_key_label')}
                    @change=${(event: CustomEvent<{value: string}>) => {
                        this._draft = { ...draft, secret: event.detail.value };
                    }}></platform-field>
            </div>
            ${duplicate || stale || label.length > 128 ? html`<span role="alert">
                ${this._text(stale ? 'connection_failed' : 'key_name_error')}</span>` : nothing}
            <div class="line">
                ${current || this.speechOnly ? nothing : html`<details @toggle=${(event: Event) => {
                    if (event.currentTarget instanceof HTMLDetailsElement && !event.currentTarget.open && this._draft) {
                        this._draft = { ...this._draft, address: '' };
                    }
                }}>
                    <summary>${this._text('key_address')}</summary>
                    <platform-field type="string" input-type="url" mode="edit" .label=${this._text('endpoint')}
                        .value=${draft.address} ?disabled=${busy}
                        @change=${(event: CustomEvent<{value: string}>) => {
                            this._draft = { ...draft, address: event.detail.value };
                        }}></platform-field>
                    <p class="hint">${this._text('endpoint_help')}</p>
                </details>`}
                <div class="actions save">
                ${this.connections.length ? html`<platform-button variant="ghost" ?disabled=${busy}
                    @click=${() => { this._draft = null; }}>${this.t('api_key_modal.cancel')}</platform-button>` : nothing}
                <platform-button variant="primary" data-save-key .loading=${busy}
                    ?disabled=${busy || !!stale || duplicate || !label || label.length > 128 || !draft.secret.trim()}
                    @click=${() => this._save(draft, label)}>${this._text(current ? 'replace_key' : 'save_key')}</platform-button>
                </div>
            </div>`);
    }

    private _account(row: CompanyConnection) {
        const tasks = this.tasks.get(row.ref) ?? [];
        const balance = this.balances.find(item => item.connection_ref === row.ref);
        return html`<div class="account">
            <div class="line">
                <div class="identity">
                    <platform-icon name="check" size="16"></platform-icon>
                    <strong>${row.label}</strong><code>${row.key_masked}</code>
                    ${balance && balance.status !== 'unsupported' ? html`<span class="status">
                        ${balance.status === 'ok' && balance.balance
                            ? balanceAmount(balance.balance, this.platformLocale, key => this.t('settings_page.balances.' + key))
                            : this.t('settings_page.balances.' + balance.status)}
                    </span>` : nothing}
                </div>
                <div class="actions">
                    <platform-button variant="ghost" ?disabled=${this._change.busy || !!this._draft}
                        @click=${() => this._start(row)}>${this._text('replace_key')}</platform-button>
                    ${tasks.length ? nothing : html`<platform-button variant="ghost" data-remove-key
                        ?disabled=${this._change.busy || !!this._draft} @click=${() => this._remove(row)}>
                        ${this._text('remove_key')}</platform-button>`}
                </div>
            </div>
            ${row.base_url ? html`<span class="hint">${row.base_url}</span>` : nothing}
            <div class="links">
                ${tasks.length ? this._text('used_in') : this._text('not_assigned')}
                ${tasks.map(task => html`<platform-button variant="ghost"
                    @click=${() => this.emit('show-task', { task })}>${this._text('cap_' + task)}</platform-button>`)}
            </div>
        </div>`;
    }

    override render() {
        const payload = this._change.state.lastRequest?.payload;
        const failedHere = this._change.error && payload && typeof payload === 'object'
            && 'company_id' in payload && payload.company_id === this.company
            && 'provider' in payload && payload.provider === this.provider;
        const draft = this._draft ?? (!this.connections.length ? { label: '', secret: '', address: '' } : null);
        return html`
            ${this.connections.map(row => this._account(row))}
            ${failedHere ? html`<div role="alert">${this._text('connection_failed')}</div>` : nothing}
            ${draft ? this._editor(draft) : html`<div class="line">
                <platform-button icon="plus" aria-label=${this._text('add_key')} variant="secondary" @click=${() => this._start()}>
                    ${this._text('add_key')}</platform-button>
            </div>`}
        `;
    }
}

customElements.define('company-provider-keys', CompanyProviderKeys);
