import { css, html } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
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
    static override styles: CSSResultGroup = [PlatformElement.styles, css`
        :host { display: block; color: var(--text-primary); }
        summary { cursor: pointer; padding-block: var(--space-3); font-weight: var(--font-semibold); }
        form { display: grid; gap: var(--space-3); padding-block: var(--space-2); }
        p { margin: 0; font-size: var(--text-sm); color: var(--text-secondary); }
        a { color: var(--accent); }
        [role="alert"] { color: var(--error); }
    `];
    declare email: string;
    declare _confirmed: boolean;
    declare _status: 'idle' | 'invalid' | 'failed' | 'accepted';
    private readonly _submit: ControllerFor<'frontend/account_deletion_submit'>;

    constructor() {
        super();
        this.email = '';
        this._confirmed = false;
        this._status = 'idle';
        this._submit = this.useOp('frontend/account_deletion_submit');
    }

    private async _send(event: Event): Promise<void> {
        event.preventDefault();
        if (this._submit.busy || !this._confirmed || this._status === 'accepted') return;
        const email = this.email.trim();
        if (!isValidEmail(email)) {
            this._status = 'invalid';
            return;
        }
        this._status = 'idle';
        const accepted = await this._submit.run({ email, confirm: true });
        this._status = accepted === true ? 'accepted' : 'failed';
    }

    override render(): TemplateResult {
        return html`
            <details>
                <summary>${this.t('account_deletion.title')}</summary>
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
                                .disabled=${this._submit.busy}
                                @change=${(event: CustomEvent<{value: string}>) => {
                                    this.email = event.detail.value;
                                    this._confirmed = false;
                                    this._status = 'idle';
                                }}></platform-field>
                            <platform-field type="boolean" mode="edit" .label=${this.t('account_deletion.confirm')}
                                .value=${this._confirmed} .disabled=${this._submit.busy}
                                @change=${(event: CustomEvent<{value: boolean}>) => {
                                    this._confirmed = event.detail.value === true;
                                }}></platform-field>
                            ${this._status === 'idle' ? null : html`<p role="alert">${this.t('account_deletion.' + this._status)}</p>`}
                            <platform-button type="button" variant="secondary" .loading=${this._submit.busy}
                                .disabled=${!this._confirmed || this._submit.busy}
                                @click=${this._send}>${this.t('account_deletion.submit')}</platform-button>
                        </form>
                    `}
            </details>
        `;
    }
}
customElements.define('platform-account-deletion', PlatformAccountDeletion);
