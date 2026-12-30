import { loginReturnPath, mobileSessionRedirect } from '@platform/lib/utils/auth-redirect.js';
import { mobileShell } from '@platform/lib/utils/mobile-shell.js';
/**
 * Страница login — public-маршрут /login.
 *
 * Открывает auth-modal через openModal helper; модалка отрисовывается
 * глобальным platform-modal-stack. Отмена входа возвращает на главную.
 */
import { html, css } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import '@platform/lib/components/auth-modal.js';
import { CoreEvents } from '@platform/lib/events/contract.js';
import type {CSSResultGroup, TemplateResult} from 'lit';

export class LoginPage extends PlatformPage {
    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        css`
            :host {
                display: block;
                min-height: 100vh;
                width: 100%;
                background: var(--bg-gradient);
            }
        `,
    ];

    private readonly session = this.select(state => state.auth);
    private leaving = false;

    override updated(): void {
        // A restored session may already be loaded when the login page mounts.
        const auth = this.session.value;
        if (auth.status !== 'authenticated' || this.leaving) return;
        const page = new URL(location.href);
        const next = mobileShell
            ? mobileSessionRedirect(page, auth.user?.user_id, auth.activeCompanyId)
            : loginReturnPath(page);
        if (!next) return;
        this.leaving = true;
        location.replace(next);
    }

    constructor() {
        super();
        const loginClosed = this.select((state) => state.router.routeKey === 'login' && state.modals.stack.length === 0);
        this.useEvent(CoreEvents.UI_MODAL_CLOSED, () => {
            if (loginClosed.value) {
                this.navigate('landing', {}, { replace: true, search: '' });
            }
        });
    }

    override connectedCallback(): void {
        super.connectedCallback();
        const returnPath = loginReturnPath(new URL(location.href));
        if ((mobileShell || returnPath) && this.session.value.status === 'authenticated') return;
        if (returnPath !== null) {
            this.openModal('auth.login', { returnPath });
            return;
        }
        this.openModal('auth.login');
    }

    override render(): TemplateResult {
        return html``;
    }
}

customElements.define('login-page', LoginPage);
