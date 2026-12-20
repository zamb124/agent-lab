import { css, html } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import { surfaceActionStyles } from '../styles/shared/button.styles.js';
import { isValidEmail } from '../utils/validators.js';
import type { ControllerFor } from '../base/use-resource.js';
import './fields/platform-field.js';
import './platform-button.js';

/** Общая форма профиля и сайта. Адрес всегда проверяет команда поддержки. */
export class PlatformAccountDeletion extends PlatformElement {
    static i18nNamespace = 'platform';
    static override properties: PropertyDeclarations = {
        email: { type: String, attribute: false },
        _confirmed: { state: true },
        _status: { state: true },
    };
    static override styles: CSSResultGroup = [PlatformElement.styles, surfaceActionStyles, css`
        :host { display: block; color: var(--text-primary); }
        summary {
            background: var(--glass-tint-subtle);
            border: 1px solid var(--glass-border-subtle);
            box-shadow: var(--platform-btn-edge);
        }
        details[open] summary { color: var(--text-primary); }
        summary::marker { color: var(--text-secondary); }
        [role="status"] { padding-block: var(--space-3); }
        form { display: grid; gap: var(--space-3); padding-block: var(--space-2); }
        p { margin: 0; font-size: var(--text-sm); color: var(--text-secondary); }
        a { color: var(--accent); }
        [role="alert"] { color: var(--error); }
    `];
    declare email: string;
    declare _confirmed: boolean;
    declare _status: 'idle' | 'invalid' | 'failed' | 'rate_limited' | 'accepted';
    private _pending: Promise<boolean | null> | null = null;
    private readonly _submit: ControllerFor<'frontend/account_deletion_submit'>;

    constructor() {
        super();
        this.email = '';
        this._confirmed = false;
        this._status = 'idle';
        this._submit = this.useOp('frontend/account_deletion_submit');
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (changed.has('email')) {
            this._confirmed = false;
            this._status = 'idle';
            this._pending = null;
        }
    }

    private async _send(event: Event): Promise<void> {
        event.preventDefault();
        if (this._pending || !this._confirmed || this._status === 'accepted') return;
        const email = this.email.trim();
        if (!isValidEmail(email)) {
            this._status = 'invalid';
            return;
        }
        this._status = 'idle';
        const request = this._submit.run({ email, confirm: true });
        this._pending = request;
        const accepted = await request;
        if (this._pending !== request || email !== this.email.trim()) return;
        this._pending = null;
        this._status = accepted === true ? 'accepted'
            : this._submit.failureStatus === 429 ? 'rate_limited' : 'failed';
    }

    override render(): TemplateResult {
        const pending = this._pending !== null;
        return html`
            <details>
                <summary class="surface-action">${this.t('account_deletion.title')}</summary>
                ${this._status === 'accepted'
                    ? html`<p role="status">${this.t('account_deletion.accepted')}</p>`
                    : html`
                        <form @submit=${this._send}>
                            <p>${this.t('account_deletion.scope')}</p>
                            <p>${this.t('account_deletion.review')}</p>
                            <p>${this.t('account_deletion.retention')}
                                <a href="/policy" target="_blank" rel="noopener">${this.t('account_deletion.policy')}</a>
                            </p>
                            <platform-field type="string" input-type="email" mode="edit"
                                .label=${this.t('account_deletion.email')} .value=${this.email}
                                .disabled=${pending}
                                .error=${this._status === 'invalid' ? this.t('account_deletion.invalid') : ''}
                                @change=${(event: CustomEvent<{value: string}>) => {
                                    this.email = event.detail.value;
                                }}></platform-field>
                            <platform-field type="boolean" mode="edit" .label=${this.t('account_deletion.confirm')}
                                .value=${this._confirmed} .disabled=${pending}
                                @change=${(event: CustomEvent<{value: boolean}>) => {
                                    this._confirmed = event.detail.value === true;
                                }}></platform-field>
                            ${this._status === 'failed' || this._status === 'rate_limited'
                                ? html`<p role="alert">${this.t(this._status === 'rate_limited'
                                    ? 'account_deletion.rate_limited' : 'account_deletion.failed')}</p>` : null}
                            <platform-button type="button" variant="secondary" .loading=${pending}
                                .disabled=${!this._confirmed}
                                @click=${this._send}>${this.t('account_deletion.submit')}</platform-button>
                        </form>
                    `}
            </details>
        `;
    }
}
customElements.define('platform-account-deletion', PlatformAccountDeletion);
