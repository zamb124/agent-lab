/**
 * Страница /desktop-auth — подтверждение входа в окне Desktop или через браузер для CLI.
 *
 * Клиент устройства открывает страницу со своим PKCE challenge, state,
 * loopback-портом и именем устройства. Сотрудник с сессией подтверждает вход
 * командой `frontend/desktop_auth_approve`; адрес возврата в клиент берётся
 * только из ответа сервера.
 */
import { css, html, type CSSResultGroup, type TemplateResult } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import type { AuthState } from '@platform/lib/events/reducers/auth.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import './select-company-page.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-spinner.js';
import { desktopAuthApproveRequest, type DesktopAuthApproveRequest } from '../_helpers/desktop-auth-request.js';

export class DesktopAuthPage extends PlatformPage {
    private readonly _approve: ControllerFor<'frontend/desktop_auth_approve'>;
    private readonly _auth: SelectController<AuthState>;
    private readonly _modalOpen = this.select(state => state.modals.stack.some(
        modal => modal.kind === 'auth.login' || modal.kind === 'platform.company_create',
    ));
    private _loginOpened = false;
    private readonly _search: SelectController<string>;

    constructor() {
        super();
        this._approve = this.useOp('frontend/desktop_auth_approve');
        this._auth = this.select((s) => s.auth);
        this._search = this.select((s) => s.router.search);
    }

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        css`
            :host {
                display: block;
                min-height: 100vh;
                background:
                    radial-gradient(1200px 600px at 70% -10%, var(--marketing-cosmic-nebula-b), transparent),
                    radial-gradient(900px 500px at 10% 110%, var(--marketing-cosmic-nebula-a), transparent),
                    var(--marketing-cosmic-bg);
                color: var(--marketing-cosmic-text);
                font-family: var(--font-sans);
            }
            .wrap {
                min-height: 100vh;
                box-sizing: border-box;
                display: flex;
                align-items: center;
                justify-content: center;
                padding: var(--space-6);
            }
            .card {
                width: 100%;
                max-width: 420px;
                box-sizing: border-box;
                padding: var(--space-8);
                text-align: center;
                background: var(--marketing-cosmic-panel-bg);
                border: 1px solid var(--marketing-cosmic-panel-border);
                border-radius: var(--radius-2xl);
                box-shadow: var(--marketing-cosmic-panel-shadow);
            }
            .logo {
                width: 64px;
                height: 64px;
                margin: 0 auto var(--space-5);
                display: flex;
                align-items: center;
                justify-content: center;
                border-radius: var(--radius-lg);
                background: var(--marketing-cosmic-grad);
                color: var(--marketing-cosmic-ink);
            }
            h1 {
                margin: 0 0 var(--space-3);
                font-size: var(--text-xl);
                font-weight: 600;
            }
            p {
                margin: 0 0 var(--space-6);
                color: var(--marketing-cosmic-muted);
                font-size: var(--text-sm);
                line-height: var(--leading-normal);
            }
            p.error {
                margin: var(--space-4) 0 0;
                color: var(--error);
            }
        `,
    ];

    private get _inApp(): boolean {
        return new URLSearchParams(this._search.value).get('client') === 'desktop';
    }

    override updated(): void {
        if (!this._loginOpened && this._inApp && this._auth.value.status === 'unauthenticated'
            && desktopAuthApproveRequest(this._search.value) !== null) {
            queueMicrotask(() => {
                if (this.isConnected && !this._loginOpened && this._auth.value.status === 'unauthenticated') {
                    this._openLogin();
                }
            });
        }
    }

    private _openLogin(): void {
        this._loginOpened = true;
        this.openModal('auth.login', {
            returnPath: window.location.pathname + window.location.search,
            ...(this._inApp ? { embedded: true } : {}),
        });
    }

    private _renderApprove(request: DesktopAuthApproveRequest): TemplateResult {
        const busy = this._approve.busy;
        const error = this._approve.error;
        return html`
            <p>${this.t('desktop_auth.description')}</p>
            <platform-button variant="primary" ?loading=${busy}
                .ariaLabel=${busy ? this.t('desktop_auth.busy') : ''}
                @click=${() => void this._approve.run(request)}>
                ${this.t('desktop_auth.approve')}
            </platform-button>
            ${error === null
                ? ''
                : html`<p class="error" role="alert">${this.t('desktop_auth.approval_failed', { detail: error })}</p>`}
        `;
    }

    private _renderBody(request: DesktopAuthApproveRequest | null): TemplateResult {
        if (request === null) {
            return html`<p class="error" role="alert">${this.t('desktop_auth.link_invalid')}</p>`;
        }
        const status = this._auth.value.status;
        if (status === 'unknown' || status === 'validating') {
            return html`<platform-spinner size="md" .text=${this.t('desktop_auth.session_checking')}></platform-spinner>`;
        }
        if (status !== 'authenticated') {
            return html`
                <p>${this.t('desktop_auth.login_required')}</p>
                <platform-button variant="primary" @click=${() => this._openLogin()}>
                    ${this.t('desktop_auth.login_cta')}
                </platform-button>
            `;
        }
        if (this._approve.lastResult !== null) {
            return html`<p>${this.t('desktop_auth.opening')}</p>`;
        }
        return this._renderApprove(request);
    }

    override render(): TemplateResult {
        const request = desktopAuthApproveRequest(this._search.value);
        const auth = this._auth.value;
        if (request && auth.status === 'authenticated' && !auth.activeCompanyId) {
            return html`<div ?hidden=${this._modalOpen.value}><select-company-page></select-company-page></div>`;
        }
        return html`
            <div class="wrap">
                <div class="card" ?hidden=${this._modalOpen.value}>
                    <div class="logo"><platform-icon name="sparkle" size="28"></platform-icon></div>
                    <h1>${this.t('desktop_auth.title')}</h1>
                    ${this._renderBody(request)}
                </div>
            </div>
        `;
    }
}

customElements.define('desktop-auth-page', DesktopAuthPage);

declare global {
    interface HTMLElementTagNameMap {
        'desktop-auth-page': DesktopAuthPage;
    }
}
