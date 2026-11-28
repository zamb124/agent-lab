/**
 * Страница /desktop-auth — подтверждение 1-click входа Linnex Desktop.
 *
 * Пользователь уже залогинен в браузере (иначе — auth modal): один клик
 * создаёт одноразовый PKCE-handoff и редиректит в linnex://auth/callback.
 * Fallback — ручное копирование кода, если deep-link не сработал.
 */
import { css, html, type CSSResultGroup, type TemplateResult } from 'lit';
import type { PropertyDeclarations } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';

export class DesktopAuthPage extends PlatformPage {
    static override properties: PropertyDeclarations = {
        _status: { state: true },
        _code: { state: true },
        _error: { state: true },
    };

    declare private _status: 'idle' | 'busy' | 'redirecting' | 'done' | 'error';
    declare private _code: string;
    declare private _error: string;

    constructor() {
        super();
        this._status = 'idle';
        this._code = '';
        this._error = '';
    }

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        css`
            :host {
                display: block;
                min-height: 100vh;
                background: radial-gradient(1200px 600px at 70% -10%, rgba(129, 140, 248, 0.16), transparent),
                    radial-gradient(900px 500px at 10% 110%, rgba(56, 189, 248, 0.12), transparent),
                    #0a0e1a;
                color: #e8ecf4;
                font-family: 'Inter', system-ui, sans-serif;
            }
            .wrap {
                min-height: 100vh;
                display: flex;
                align-items: center;
                justify-content: center;
                padding: 24px;
            }
            .card {
                width: 100%;
                max-width: 420px;
                background: rgba(17, 21, 42, 0.72);
                border: 1px solid rgba(120, 150, 255, 0.22);
                border-radius: 24px;
                padding: 36px 32px;
                text-align: center;
                backdrop-filter: blur(18px);
                box-shadow: 0 24px 64px rgba(0, 0, 0, 0.45);
            }
            .logo {
                width: 64px; height: 64px; margin: 0 auto 18px;
                border-radius: 18px;
                background: conic-gradient(from 210deg, #38bdf8, #818cf8, #c084fc, #38bdf8);
                display: flex; align-items: center; justify-content: center;
                font-size: 30px;
                box-shadow: 0 0 36px rgba(129, 140, 248, 0.4);
            }
            h1 { font-size: 20px; margin: 0 0 10px; font-weight: 600; }
            p { color: rgba(232, 236, 244, 0.65); font-size: 13px; line-height: 1.55; margin: 0 0 22px; }
            .cta {
                width: 100%;
                background: linear-gradient(120deg, #38bdf8, #818cf8);
                color: #0b0f1c; border: none; padding: 13px; border-radius: 12px;
                font-size: 15px; font-weight: 600; cursor: pointer;
                box-shadow: 0 6px 24px rgba(56, 189, 248, 0.3);
            }
            .cta:disabled { opacity: var(--opacity-disabled); cursor: default; }
            .code {
                margin-top: 16px;
                font-family: ui-monospace, monospace;
                background: rgba(0, 0, 0, 0.45);
                border-radius: 10px;
                padding: 12px;
                font-size: 13px;
                word-break: break-all;
                color: #a5f3fc;
                user-select: all;
            }
            .hint { font-size: 12px; color: rgba(232, 236, 244, 0.5); margin-top: 12px; }
            .error { color: #fca5a5; font-size: 13px; margin-top: 12px; }
        `,
    ];

    private async _approve(): Promise<void> {
        this._status = 'busy';
        this._error = '';
        const params = new URLSearchParams(window.location.search);
        const challenge = params.get('challenge') ?? '';
        const stateParam = params.get('state') ?? '';
        const callbackPort = params.get('callback_port');
        try {
            const response = await fetch('/api/desktop-auth/approve', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    code_challenge: challenge,
                    handoff_state: stateParam,
                    ...(callbackPort ? { callback_port: Number(callbackPort) } : {}),
                }),
                credentials: 'include',
            });
            if (response.status === 401 || response.status === 403) {
                this._status = 'error';
                this._error = 'Сначала войдите в аккаунт — после входа вернитесь на эту страницу.';
                this.openModal('auth.login', { returnPath: window.location.pathname + window.location.search });
                return;
            }
            if (!response.ok) {
                throw new Error(`HTTP ${response.status}`);
            }
            const data = await response.json();
            const code = String(data.handoff_code ?? '');
            if (code === '') {
                throw new Error('empty handoff code');
            }
            this._code = code;
            this._status = 'redirecting';
            // redirect_url формирует сервер: deep-link linnex:// для компаньона,
            // loopback http://127.0.0.1:{port} для terminal login headless CLI.
            const redirectUrl = String(data.redirect_url ?? '')
                || `linnex://auth/callback?code=${encodeURIComponent(code)}`;
            window.location.href = redirectUrl;
            window.setTimeout(() => {
                if (this._status === 'redirecting') this._status = 'done';
            }, 1500);
        } catch (error) {
            this._status = 'error';
            this._error = String(error);
        }
    }

    override render(): TemplateResult {
        return html`
            <div class="wrap">
                <div class="card">
                    <div class="logo">✦</div>
                    <h1>Вход в Linnex Desktop</h1>
                    ${this._status === 'done' || this._status === 'redirecting' ? html`
                        <p>Приложение открывается… Если ничего не произошло — скопируйте код и вставьте его в окно Linnex Desktop:</p>
                        <div class="code">${this._code}</div>
                        <div class="hint">Код одноразовый и живёт 60 секунд.</div>
                    ` : html`
                        <p>Один клик — и desktop-приложение получит доступ к вашему пространству. Никаких паролей в приложении.</p>
                        <button class="cta" ?disabled=${this._status === 'busy'} @click=${() => void this._approve()}>
                            ${this._status === 'busy' ? 'Создаём ключ…' : 'Разрешить вход'}
                        </button>
                    `}
                    ${this._error ? html`<div class="error">${this._error}</div>` : ''}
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
