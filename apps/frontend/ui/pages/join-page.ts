/**
 * Страница join — приём инвайта по ссылке.
 *
 * Без сессии показывает выбор провайдера OAuth с return_path на текущий URL
 * (включая ?c=). После входа пользователь снова на этой странице и может
 * принять приглашение через `frontend/invite_accept`.
 */
import { html, css } from 'lit';
import { agreementStyles } from '@platform/lib/components/agreement.styles.js';
import { Agreement, isOffer } from '@platform/lib/components/agreement.js';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { pageTitleStyles } from '@platform/lib/styles/shared/page-title.styles.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/platform-empty-state.js';
import '@platform/lib/components/platform-user-chip.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';
import type { OpController } from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import { loginProviderButtons, loginProviderStyles } from '@platform/lib/utils/login-providers.js';
import type { AuthState } from '@platform/lib/events/reducers/auth.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

export class JoinPage extends PlatformPage {
    static override properties: PropertyDeclarations = {
        _oauthLoading: { state: true },
        _oauthError: { state: true },
    };
    declare _oauthLoading: boolean;
    declare _oauthError: string;

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        agreementStyles,
        loginProviderStyles,
        pageTitleStyles,
        css`
            .btn {
                margin-top: var(--space-4); min-height: 44px; height: auto; max-width: 100%;
                white-space: normal; text-wrap: balance;
            }
            :host {
                display: flex; align-items: center; justify-content: center;
                box-sizing: border-box; min-height: 100dvh; padding: var(--space-6); overflow-wrap: anywhere;
            }
            .card {
                width: min(460px, 100%); min-width: 0; box-sizing: border-box; padding: var(--space-8);
                background: var(--glass-solid-medium);
                border: 1px solid var(--glass-border-medium);
                border-radius: var(--radius-2xl);
                text-align: center;
            }
            .card h1 { margin: 0 0 var(--space-6); text-wrap: balance; }
            @media (max-width: 480px) {
                :host { padding: var(--space-2); }
                .card { padding: var(--space-4); }
                .card h1 { font-size: var(--text-xl); margin-bottom: var(--space-3); }
                .card .invite-preview, .card .logged-in { margin-block: var(--space-3); }
                .card .btn { width: 100%; }
            }
            .card p { color: var(--text-secondary); }
            .err { color: var(--error); margin-top: var(--space-2); }
            .providers { display: flex; flex-direction: column; gap: var(--space-3); margin-top: var(--space-6); }
            .provider-button {
                display: flex; align-items: center; justify-content: center; gap: var(--space-3);
                padding: var(--space-3) var(--space-4);
                background: var(--glass-bg-subtle);
                border: 1px solid var(--border-subtle);
                border-radius: var(--control-radius);
                font-size: var(--text-base); color: var(--text-primary);
                cursor: pointer; transition: var(--motion-transition-interactive);
            }
            .provider-button:hover { background: var(--glass-bg-medium); transform: translateY(-1px); }
            .provider-button:disabled { opacity: 0.5; cursor: not-allowed; transform: none; }
            .checking { display: flex; flex-direction: column; align-items: center; gap: var(--space-4); }
            .invite-preview {
                text-align: left;
                margin-bottom: var(--space-6);
                padding: var(--space-4);
                border-radius: var(--radius-lg);
                background: var(--glass-tint-subtle);
                border: 1px solid var(--glass-border-subtle);
            }
            .invite-preview p { margin: 0 0 var(--space-2); color: var(--text-primary); }
            .invite-preview p:last-child { margin-bottom: 0; }
            .preview-label { color: var(--text-secondary); font-size: var(--text-sm); display: block; margin-bottom: var(--space-1); }
            .logged-in {
                text-align: left;
                margin: var(--space-6) 0;
                display: flex; flex-direction: column; align-items: flex-start; gap: var(--space-2);
            }
        `,
    ];

    constructor() {
        super();
        this._offer = this.useOp('frontend/invite_offer');
        this._invite = this.useOp('frontend/invite_accept');
        this._preview = this.useOp('frontend/invite_preview');
        this._providers = this.select((s) => s.auth.providers);
        this._authStatus = this.select((s) => s.auth.status);
        this._authUser = this.select((s) => s.auth.user);
        this._oauthLoading = false;
        this._oauthError = '';
        this._previewRanFor = null;
        this.useEvent('auth/oauth/cancelled', () => { this._oauthLoading = false; });
        this.useEvent('auth/oauth/failed', (event) => {
            this._oauthLoading = false;
            const payload = isPlainRecord(event.payload) ? event.payload : null;
            const message = payload === null ? undefined : payload.message;
            const msg = typeof message === 'string' ? message : '';
            this._oauthError = msg.length > 0 ? msg : this.t('join_page.oauth_failed');
        });
    }
    private _invite: OpController;
    private _preview: OpController;
    private _offer: OpController;
    private agreement: Agreement | null = null;
    private expiryTimer?: ReturnType<typeof setTimeout>;

    override disconnectedCallback(): void {
        clearTimeout(this.expiryTimer);
        this.agreement = null;
        super.disconnectedCallback();
    }
    private _providers: SelectController<AuthState['providers']>;
    private _authStatus: SelectController<AuthState['status']>;
    private _authUser: SelectController<AuthState['user']>;
    private _previewRanFor: string | null;


    override connectedCallback(): void {
        super.connectedCallback();
        this._maybeLoadPreview();
        const providers = this._providers.value;
        if (!providers.loading) this.loadAuthProviders();
    }

    _shortCode() {
        const u = new URL(window.location.href);
        return u.searchParams.get('c');
    }

    _maybeLoadPreview() {
        const code = this._shortCode();
        if (!code) return;
        if (this._previewRanFor === code) return;
        this._previewRanFor = code;
        this._preview.run({ short_code: code });
    }

    _inviteReturnPath() {
        if (typeof window === 'undefined') return '';
        return `${window.location.pathname}${window.location.search}`;
    }

    async _accept() {
        const code = this._shortCode();
        if (!code) return;
        if (!this.agreement || this.agreement.expired) {
            const result = await this._offer.run({ short_code: code });
            if (!isOffer(result) || !this.isConnected || code !== this._shortCode()) return;
            this.agreement = new Agreement(result);
            clearTimeout(this.expiryTimer);
            this.expiryTimer = this.agreement.watchExpiry(() => this.requestUpdate());
            this.requestUpdate();
            return;
        }
        if (this.agreement.ready) await this._invite.run({ short_code: code, confirmation: this.agreement.confirmation() });
    }

    _startProvider(provider: string) {
        if (this._oauthLoading) return;
        this._oauthLoading = true;
        this._oauthError = '';
        this.startOAuth(provider, { returnPath: this._inviteReturnPath() });
    }

    _renderInvitePreview() {
        const code = this._shortCode();
        if (!code) return html``;

        const busy = this._preview.busy;
        const err = this._preview.error;
        const res = this._preview.lastResult;

        if (busy && !res) {
            return html`
                <platform-empty-state class="checking" loading></platform-empty-state>
            `;
        }
        if (err) {
            return html`<p class="err">${err}</p>`;
        }
        if (!res) {
            return html``;
        }
        const preview = isPlainRecord(res) ? res : null;
        if (preview === null) {
            throw new Error('join_page: preview response shape');
        }
        const companyName = preview.company_name;
        const role = preview.role;
        const invitedByName = preview.invited_by_name;
        const invitedByUserId = preview.invited_by_user_id;
        if (
            typeof companyName !== 'string'
            || typeof role !== 'string'
            || typeof invitedByName !== 'string'
            || typeof invitedByUserId !== 'string'
        ) {
            throw new Error('join_page: preview response shape');
        }
        return html`
            <div class="invite-preview">
                <p>
                    <span class="preview-label">${this.t('join_page.preview_company')}</span>
                    ${companyName}
                </p>
                <p>
                    <span class="preview-label">${this.t('join_page.preview_role')}</span>
                    ${this.t(`team_roles.${role}`)}
                </p>
                <p>
                    <span class="preview-label">${this.t('join_page.preview_inviter')}</span>
                    ${invitedByName}
                </p>
            </div>
        `;
    }

    _renderLoggedInUser() {
        const authStatus = this._authStatus.value;
        if (authStatus !== 'authenticated') return html``;
        const user = this._authUser.value;
        if (!user || typeof user.user_id !== 'string' || user.user_id.length === 0) {
            return html``;
        }
        return html`
            <div class="logged-in">
                <span class="preview-label">${this.t('join_page.logged_in_as')}</span>
                <platform-user-chip .userId=${user.user_id}></platform-user-chip>
            </div>
        `;
    }

    override render(): TemplateResult {
        const authStatus = this._authStatus.value;
        const codeMissing = !this._shortCode();
        const busy = this._invite.busy || this._offer.busy;
        const error = this._invite.error || this._offer.error;
        const t = (key: string) => this.t(key, null, 'platform');
        const agreement = this.agreement;
        const done = !!this._invite.lastResult;

        if (authStatus === 'unknown' || authStatus === 'validating') {
            return html`
                <div class="card">
                    ${this._renderInvitePreview()}
                    <platform-empty-state class="checking" loading title=${this.t('join_page.session_checking')}></platform-empty-state>
                </div>
            `;
        }

        if (authStatus === 'unauthenticated' || authStatus === 'error') {
            const providers = this._providers.value;
            return html`
                <div class="card">
                    ${this._renderInvitePreview()}
                    <h1 class="title">${this.t('join_page.needs_auth_title')}</h1>
                    <p>${this.t('join_page.needs_auth_subtitle')}</p>
                    ${this._oauthError ? html`<p class="err">${this._oauthError}</p>` : ''}
                    <div class="providers">
                        ${providers.error
                            ? html`<button type="button" class="provider-button" @click=${this.loadAuthProviders}>
                                ${this.t('auth.providers_retry')}
                            </button>`
                            : providers.list.length === 0
                                ? html`<platform-spinner></platform-spinner>`
                                : loginProviderButtons(this, providers, this._oauthLoading, (name) => this._startProvider(name))}
                    </div>
                </div>
            `;
        }

        if (done) {
            return html`
                <div class="card">
                    <h1 class="title">${this.t('join_page.title')}</h1>
                    <p>${this.t('join_page.done')}</p>
                </div>
            `;
        }

        const errorMessage = codeMissing
            ? this.t('join_page.no_token_text')
            : error;

        return html`
            <div class="card">
                <h1 class="title">${this.t('join_page.title')}</h1>
                ${this._renderInvitePreview()}
                ${this._renderLoggedInUser()}
                ${agreement ? '' : html`<p>${this.t('join_page.text')}</p>`}
                ${agreement?.render(t, () => this.requestUpdate(), busy, this.platformLocale)}
                ${errorMessage ? html`<p class="err">${errorMessage}</p>` : ''}
                <button class="btn btn-primary" ?disabled=${busy || codeMissing || (agreement && !agreement.expired && !agreement.ready)} @click=${() => this._accept()}>
                    ${busy
                        ? this.t('join_page.processing')
                        : !agreement ? this.t('agreement.show', null, 'platform') : agreement.expired ? this.t('agreement.retry', null, 'platform') : agreement.offer.action}
                </button>
            </div>
        `;
    }
}

customElements.define('join-page', JoinPage);
