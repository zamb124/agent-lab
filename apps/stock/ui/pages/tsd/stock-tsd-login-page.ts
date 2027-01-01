/**
 * Вход оператора ТСД: «отсканируйте бейдж» всем экраном.
 *
 * Аппаратный сканер и ручной ввод идут в `stock/operator_login` → общий
 * `POST /auth/login/badge` (платформенный вход по бейджу): ответ ставит
 * session-куки, после чего страница перезагружается — шина поднимается
 * уже с настоящей сессией сотрудника.
 */

import { inlineAlert } from '@platform/lib/styles/shared/records.styles.js';
import { manualScanStyles } from '../../styles/scanner.styles.js';
import { html, css } from 'lit';
import type { TemplateResult } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import { renderManualScan } from './scan/manual-scan.js';
import { TsdScanInput } from './scan/scan-input.js';
import { tsdScanFeedback } from './scan/scan-feedback.js';
import { tsdCameraScanSupported } from './scan/scan-camera.js';
import './scan/scan-camera.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-spinner.js';

export class StockTsdLoginPage extends PlatformPage {
    static i18nNamespace = 'stock_tsd';

    private _login: ControllerFor<'stock/operator_login'>;
    private _scanInput: TsdScanInput | null = null;
    private _cameraOpen = false;
    private readonly _cameraSupported = tsdCameraScanSupported();

    static override styles = [
        PlatformPage.styles,
        manualScanStyles,
        css`
            :host { display: block; height: 100%; overflow-y: auto; }
            .wrap {
                display: flex;
                flex-direction: column;
                align-items: center;
                justify-content: center;
                gap: var(--space-4);
                min-height: 100%;
                padding: var(--space-4);
                box-sizing: border-box;
                text-align: center;
            }
            .badge-hero {
                display: flex;
                align-items: center;
                justify-content: center;
                width: 120px;
                height: 120px;
                border-radius: 50%;
                background: var(--accent-subtle);
                color: var(--accent);
            }
            h1 {
                margin: 0;
                font-size: var(--tsd-text-hero);
                font-weight: var(--font-bold);
                color: var(--text-primary);
            }
            .sub {
                margin: 0;
                font-size: var(--tsd-text-body);
                color: var(--text-secondary);
                max-width: 480px;
            }
            @media (max-height: 480px) {
                .badge-hero { display: none; }
                .wrap { gap: var(--space-2); padding: var(--space-2); }
                h1 { font-size: var(--text-xl); }
            }
            .manual { width: min(100%, 480px); }
            .manual-input { text-align: center; }
            .feedback { display: grid; place-items: center; min-height: var(--tsd-touch-min); }
            .error {
                ${inlineAlert}
                align-items: center;
                padding: var(--space-3) var(--space-5);
                background: var(--tsd-error-subtle);
                color: var(--tsd-error);
                font-size: var(--tsd-text-body);
                font-weight: var(--font-semibold);
            }
        `,
    ];

    constructor() {
        super();
        this._login = this.useOp('stock/operator_login');
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this._scanInput = new TsdScanInput((code) => void this._submit(code));
        this._scanInput.attach();
    }

    override disconnectedCallback(): void {
        this._scanInput?.detach();
        this._scanInput = null;
        super.disconnectedCallback();
    }

    private async _submit(code: string): Promise<void> {
        if (!code || this._login.busy || this._login.lastResult !== null) return;
        const result = await this._login.run({ code });
        if (!this.isConnected) return;
        tsdScanFeedback(result ? 'ok' : 'error');
        if (result) window.location.reload();
    }

    override render(): TemplateResult {
        const checking = this._login.busy || this._login.lastResult !== null;
        return html`
            <div class="wrap">
                <div class="badge-hero"><platform-icon name="user" size="56"></platform-icon></div>
                <h1>${this.t('login.title')}</h1>
                <p class="sub">${this.t('login.hint')}</p>
                ${renderManualScan({
                    label: this.t('login.badge_placeholder'),
                    busy: checking,
                    onSubmit: (code) => void this._submit(code),
                    cameraLabel: this.t('home.camera_open'),
                    onCamera: this._cameraSupported ? () => { this._cameraOpen = true; this.requestUpdate(); } : undefined,
                })}
                <div class="feedback" role="status">
                    ${checking ? html`<platform-spinner></platform-spinner>` : this._login.error ? html`
                        <div class="error" role="alert">
                            <platform-icon name="close" size="20"></platform-icon>${this.t('login.badge_rejected')}
                        </div>
                    ` : ''}
                </div>
            </div>
            <stock-tsd-camera-scanner
                ?active=${this._cameraOpen}
                @tsd-scan=${(e: CustomEvent<{ code: string }>) => { this._cameraOpen = false; this._scanInput?.submit(e.detail.code); }}
                @tsd-scan-close=${() => { this._cameraOpen = false; }}
            ><span slot="error">${this.t('home.camera_error')}</span></stock-tsd-camera-scanner>
        `;
    }
}

customElements.define('stock-tsd-login-page', StockTsdLoginPage);
