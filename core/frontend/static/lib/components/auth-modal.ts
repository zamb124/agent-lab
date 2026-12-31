/**
 * auth-modal — окно входа в платформу.
 *
 * Открытие: dispatch CoreEvents.UI_MODAL_OPEN { kind: 'auth.login',
 *                                               props: { returnPath?, embedded? } }.
 * Закрытие: this.close() (dispatch CoreEvents.UI_MODAL_CLOSE).
 *
 * Логика входа: модалка только диспатчит auth/oauth/start_requested и
 * auth/demo/login_requested; редирект делает auth.effect. Состояние демо
 * (enabled, email) и список провайдеров — из state.auth (prefetch в PlatformApp).
 */
import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import './fields/platform-field-shell.js';
import { PlatformModal } from './glass-modal.js';
import { loginProviderButtons, loginProviderStyles } from '../utils/login-providers.js';
import { buildFrontendPublicPath, publicSupportPath } from '../utils/build-service-entry-url.js';
import { isStandaloneOrNativeAppShell } from '../utils/native-app-shell.js';
import { registerModalKind } from '../utils/modal-registry.js';
import { CoreAuthEvents } from '../events/effects/auth.effect.js';
import type { AuthProvidersState, AuthState } from '../events/reducers/auth.js';
import type { SelectController } from '../events/select-controller.js';
import { isPlainRecord } from '../events/payload.js';

function payloadMessage(payload: unknown): string | undefined {
    if (!isPlainRecord(payload)) return undefined;
    const message = payload.message;
    return typeof message === 'string' && message.length > 0 ? message : undefined;
}

function inputValue(event: Event): string {
    const target = event.target;
    if (!(target instanceof HTMLInputElement)) {
        throw new Error('auth-modal: input required');
    }
    return target.value;
}
import './platform-icon.js';

/** Скелет кнопок, пока providers.list ещё пуст — держит высоту модалки. */
const PROVIDER_SKELETON_COUNT = 4;

export class AuthModal extends PlatformModal {
    static modalKind = 'auth.login';

    static override properties: PropertyDeclarations = {
        ...PlatformModal.properties,
        embedded: { type: Boolean, attribute: false },
        _browserPending: { state: true },
        returnPath: { type: String, attribute: 'return-path' },
        loading: { state: true },
        error: { state: true },
        _demoPassword: { state: true },
    };
    declare embedded: boolean;
    declare _browserPending: boolean;
    declare returnPath: string;
    declare loading: boolean;
    declare error: string;
    declare _demoPassword: string;

    private _demoSel: SelectController<AuthState['demo']>;
    private _providersSel: SelectController<AuthProvidersState>;

    static override styles: CSSResultGroup = [
        PlatformModal.styles,
        loginProviderStyles,
        css`
            .modal-subtitle { text-align: center; opacity: 0.7; margin-bottom: var(--space-6); }
            .providers { display: flex; flex-direction: column; gap: var(--space-3); }
            .providers + .provider-button { width: 100%; margin-block-start: var(--space-3); }
            .provider-button {
                display: flex; align-items: center; justify-content: center; gap: var(--space-3);
                padding: var(--space-3) var(--space-4);
                min-height: var(--button-height);
                background: var(--glass-bg-subtle);
                border: 1px solid var(--border-subtle);
                border-radius: var(--control-radius);
                font-size: var(--text-base); color: var(--text-primary);
                cursor: pointer; transition: var(--motion-transition-interactive);
            }
            .provider-button:hover {
                background: var(--glass-bg-medium);
                transform: translateY(-1px);
            }
            .provider-button:disabled { opacity: var(--opacity-disabled); cursor: not-allowed; transform: none; }
            .provider-button--skeleton {
                cursor: default;
                pointer-events: none;
                opacity: var(--opacity-disabled);
            }
            .provider-button--skeleton:hover { transform: none; }
            .provider-skeleton-bar {
                display: block;
                width: 9.5rem;
                height: 0.875rem;
                border-radius: var(--radius-sm);
                background: var(--border-subtle);
            }
            .error {
                margin-top: var(--space-4); padding: var(--space-3);
                background: var(--error-bg);
                border: 1px solid var(--error-border);
                border-radius: var(--radius-sm); color: var(--error);
                font-size: var(--text-sm); text-align: center;
            }
            .demo-title { margin: var(--space-6) 0 var(--space-3); text-align: center; opacity: 0.85; font-size: var(--text-sm); }
            .demo-form { display: flex; flex-direction: column; gap: var(--space-2); }
        `,
    ];

    constructor() {
        super();
        this.embedded = false;
        this._browserPending = false;
        this.returnPath = '';
        this.loading = false;
        this.error = '';
        this._demoPassword = '';
        this.size = 'sm';
        this._demoSel = this.select((s) => s.auth.demo);
        this._providersSel = this.select((s) => s.auth.providers);
    }

    override connectedCallback(): void {
        super.connectedCallback();
        const demo = this._demoSel.value;
        const providers = this._providersSel.value;
        if (demo.status === 'idle') {
            this.dispatch(CoreAuthEvents.DEMO_STATUS_REQUESTED, null);
        }
        if (!providers.loading) {
            this.loadAuthProviders();
        }
        this.useEvent(CoreAuthEvents.OAUTH_REDIRECTED, (event) => {
            if (this.embedded && isPlainRecord(event.payload) && event.payload.provider !== 'yandex') {
                this._browserPending = true;
            }
        });
        this.useEvent(CoreAuthEvents.OAUTH_CANCELLED, () => { this.loading = false; });
        this.useEvent(CoreAuthEvents.OAUTH_FAILED, (event) => {
            this.loading = false;
            const message = payloadMessage(event.payload);
            this.error = message === undefined ? this.t('auth.oauth_error') : message;
        });
        this.useEvent(CoreAuthEvents.DEMO_LOGIN_FAILED, (event) => {
            this.loading = false;
            const message = payloadMessage(event.payload);
            this.error = message === undefined ? this.t('auth.demo_error') : message;
        });
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        this.title = this.t('auth.title');
        if (changed.has('open') && this.open) {
            this.loading = false;
            this.error = '';
            this._demoPassword = '';
            this._browserPending = false;
        }
    }

    _handleProvider(provider: string): void {
        if (this.loading) return;
        this.loading = true;
        this.error = '';
        const returnPath = (typeof this.returnPath === 'string' && this.returnPath !== '') ? this.returnPath : undefined;
        this.startOAuth(provider, { returnPath });
    }

    private readonly supportLocale = this.select(state => state.i18n.locale);

    override renderHeaderActions(): TemplateResult {
        if (this.embedded) return html``;
        const label = this.t('auth.support_link_aria');
        return html`
            <a class="header-btn" title=${label} aria-label=${label}
                href=${buildFrontendPublicPath(publicSupportPath(this.supportLocale.value))}
                target=${isStandaloneOrNativeAppShell() ? '_self' : '_blank'} rel="noopener noreferrer">
                <platform-icon name="help" size="16"></platform-icon>
            </a>
        `;
    }

    _handleDemoSubmit(e: Event): void {
        e.preventDefault();
        if (this.loading) return;
        const demo = this._demoSel.value;
        const email = typeof demo.email === 'string' ? demo.email.trim() : '';
        if (!email || !this._demoPassword) {
            this.error = this.t('auth.demo_error');
            return;
        }
        this.loading = true;
        this.error = '';
        this.dispatch(CoreAuthEvents.DEMO_LOGIN_REQUESTED, {
            email,
            password: this._demoPassword,
        });
    }

    _renderProviders(): TemplateResult[] {
        const providers = this._providersSel.value;
        if (providers.list.length > 0) {
            return loginProviderButtons(this, providers, this.loading, (name) => this._handleProvider(name), this.embedded);
        }
        if (providers.error) {
            return [this._retry(this.t('auth.providers_retry'), CoreAuthEvents.PROVIDERS_LOAD_REQUESTED)];
        }
        return Array.from({ length: PROVIDER_SKELETON_COUNT }, () => html`
            <div class="provider-button provider-button--skeleton" aria-hidden="true">
                <span class="provider-skeleton-bar"></span>
            </div>
        `);
    }

    private _retry(label: string, request: typeof CoreAuthEvents.PROVIDERS_LOAD_REQUESTED | typeof CoreAuthEvents.DEMO_STATUS_REQUESTED): TemplateResult {
        return html`<button type="button" class="provider-button" @click=${() => this.dispatch(request, null)}>${label}</button>`;
    }

    _renderDemoSlot(): TemplateResult {
        const demo = this._demoSel.value;
        if (demo.status === 'failed') {
            return this._retry(this.t('auth.demo_retry'), CoreAuthEvents.DEMO_STATUS_REQUESTED);
        }
        if (demo.status === 'ready' && !demo.enabled) return html``;
        const pending = demo.status !== 'ready';
        const email = this.t('auth.demo_email_label');
        const password = this.t('auth.demo_password_label');
        // Keep both controls in the same native form so browser autofill and Enter work.
        return html`
            <div class="demo-slot" aria-hidden=${pending ? 'true' : nothing}>
                <p class="demo-title">${this.t('auth.demo_title')}</p>
                <form class="demo-form" @submit=${(e: Event) => this._handleDemoSubmit(e)}>
                    <platform-field-shell editable disabled .label=${email}>
                        <input id="demo-email" class="field-pill-input" type="email" name="username" autocomplete="username"
                            aria-label=${email} .value=${demo.email ?? ''} disabled />
                    </platform-field-shell>
                    <platform-field-shell editable ?disabled=${pending} .label=${password}>
                        <input id="demo-password" class="field-pill-input" type="password" name="password" autocomplete="current-password"
                            aria-label=${password} .value=${this._demoPassword} ?disabled=${pending}
                            @input=${(ev: InputEvent) => { this._demoPassword = inputValue(ev); }} />
                    </platform-field-shell>
                    ${pending ? html`
                        <div class="provider-button provider-button--skeleton">
                            <span class="provider-skeleton-bar"></span>
                        </div>
                    ` : html`
                        <button type="submit" class="provider-button" ?disabled=${this.loading}>
                            ${this.t('auth.demo_submit')}
                        </button>
                    `}
                </form>
            </div>
        `;
    }

    override renderBody(): TemplateResult {
        if (this._browserPending) {
            return html`<p class="modal-subtitle" role="status">${this.t('auth.browser_pending')}</p>`;
        }
        return html`
            <p class="modal-subtitle">${this.t('auth.subtitle')}</p>
            <p class="modal-subtitle">
                <a href="/terms" target="_blank" rel="noopener noreferrer">${this.t('agreement.show', null, 'platform')}</a>
                · <a href="/policy" target="_blank" rel="noopener noreferrer">${this.t('agreement.privacy', null, 'platform')}</a>
            </p>
            <div class="providers">
                ${this._renderProviders()}
            </div>
            ${this._renderDemoSlot()}
            ${this.error ? html`<div class="error" role="alert">${this.error}</div>` : nothing}
        `;
    }

    override renderFooter(): TemplateResult {
        return html``;
    }
}

customElements.define('auth-modal', AuthModal);
registerModalKind(AuthModal.modalKind, 'auth-modal');
