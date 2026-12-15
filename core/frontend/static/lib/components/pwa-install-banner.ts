/** Один вариант установки на документ. Системным баннером Safari управляет iOS. */
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import { isI18nBundleReady } from '../events/effects/i18n.effect.js';
import { PWA_EVENTS } from '../events/effects/pwa.effect.js';
import { buttonStyles } from '../styles/shared/button.styles.js';
import { mobileBrowser, mobilePage, storeLink } from '../utils/mobile-product.js';
import { isStandaloneOrNativeAppShell } from '../utils/native-app-shell.js';
import { platformStorageKey } from '../utils/storage-keys.js';
import { storageGet, storageSet } from '../utils/platform-storage.js';
import './platform-icon.js';

declare global {
    interface Navigator {
        getInstalledRelatedApps?: () => Promise<Array<{ platform: string; id?: string }>>;
    }
}

const DISMISS_KEY = platformStorageKey('core', 'pwa_banner_dismissed');
const MONTH = 30 * 24 * 60 * 60 * 1000;

export class PWAInstallBanner extends PlatformElement {
    static override properties: PropertyDeclarations = {
        _dismissed: { state: true },
        _installed: { state: true },
    };

    declare _dismissed: string;
    declare _installed: string;
    private readonly browser = mobileBrowser(navigator.userAgent, navigator.maxTouchPoints);
    private readonly route = this.select(s => s.router.pathname);
    private readonly localeReady = this.select(s => isI18nBundleReady(s.i18n));
    private readonly pwa = this.select(s => s.pwa);
    private readonly meta = document.querySelector<HTMLMetaElement>('meta[name="linnex-stores"]');
    private readonly hints = this.meta?.content.split(' ');
    private readonly channels = this.hints?.[1]?.split(',') ?? [];

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        buttonStyles,
        css`
            :host { display: none; position: fixed; inset-inline: 0; bottom: 0; z-index: var(--z-fixed); }
            :host([visible]) { display: block; }
            :host([mobile]) { position: static; flex: none; }
            :host([mobile]) .banner { padding-bottom: var(--space-2); border-bottom: 1px solid var(--border-default); }
            .banner {
                background: var(--bg-secondary);
                color: var(--text-primary);
                border-top: 1px solid var(--border-default);
                padding: var(--space-2) var(--space-3) calc(var(--space-2) + env(safe-area-inset-bottom));
            }
            .content {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                max-width: 38rem;
                margin: auto;
            }
            .text { flex: 1; min-width: 0; font-size: var(--text-sm); font-weight: 600; }
            .description { margin-top: var(--space-1); font-weight: 400; color: var(--text-secondary); }
            img { border-radius: var(--radius-md); }
            .btn { min-height: 44px; padding-inline: var(--space-3); text-decoration: none; white-space: nowrap; }
            .close { min-width: 44px; padding: 0; }
            @media (max-width: 360px) {
                .content { gap: var(--space-1); }
                .btn { padding-inline: var(--space-2); }
                .banner { padding-inline: var(--space-1); }
            }
        `,
    ];

    override connectedCallback(): void {
        super.connectedCallback();
        const product = mobilePage(new URL(location.href));
        if (this.browser !== 'android' || !product || product.android !== this.hints?.[0]
            || isStandaloneOrNativeAppShell() || window.top !== window.self
            || !navigator.getInstalledRelatedApps || !this.channels.some(store => store !== 'apple')) return;
        void navigator.getInstalledRelatedApps().then(apps => {
            if (this.isConnected && mobilePage(new URL(location.href)) === product
                && apps.some(app => app.platform === 'play' && app.id === product.android)) {
                this._installed = product.android;
            }
        }).catch(() => {
            // Chrome может запретить проверку. Оставляем обычную ссылку в магазин.
            this._installed = '';
        });
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        this.toggleAttribute('mobile', this.browser !== 'desktop');
        this.toggleAttribute('visible', !!this.shadowRoot?.querySelector('.banner'));
    }

    private dismissed(key: string): boolean {
        if (this._dismissed === key) return true;
        const value = storageGet(key);
        return key === DISMISS_KEY ? !!value : Number(value) > Date.now();
    }

    private dismiss(key: string): void {
        this._dismissed = key;
        storageSet(key, key === DISMISS_KEY ? 'true' : String(Date.now() + MONTH));
    }

    override render(): TemplateResult {
        if (!this.localeReady.value || window.self !== window.top || isStandaloneOrNativeAppShell() || this.browser === 'shell') return html``;
        const product = mobilePage(new URL(location.href));
        if (this.browser !== 'desktop' && (!this.route.value || !product)) return html``;
        if (product && product.android === this.hints?.[0]) {
            if (this.browser === 'safari' && this.channels.includes('apple')) return html``;
            const installed = this._installed === product.android;
            const href = storeLink(product, this.browser, this.channels, installed);
            if (href) {
                const key = platformStorageKey('core', 'install.' + this.browser + '.app' + product.appStoreId);
                if (this.dismissed(key)) return html``;
                const label = installed ? this.t('pwa.open') : this.browser === 'ios' ? 'App Store'
                    : this.channels.includes('play') ? 'Google Play' : 'RuStore';
                return html`<div class="banner"><div class="content">
                    <img src=${'/static/core/assets/service_logos/' + product.icon + '.svg'} width="40" height="40" alt="">
                    <span class="text">${this.meta?.dataset.name}</span>
                    <a class="btn btn-primary" href=${href} referrerpolicy="no-referrer">${label}</a>
                    <button class="btn btn-secondary close" aria-label=${this.t('common.close')} @click=${() => this.dismiss(key)}>
                        <platform-icon name="close" size="18"></platform-icon>
                    </button>
                </div></div>`;
            }
        }
        const safari = this.browser === 'safari';
        if (this.pwa.value?.installed || (!safari && !this.pwa.value?.installAvailable) || this.dismissed(DISMISS_KEY)) return html``;
        return html`<div class="banner"><div class="content">
            <platform-icon name=${safari ? 'share' : 'cloud'} size="24"></platform-icon>
            <div class="text">
                ${this.t('pwa.install_title')}
                <div class="description">${safari ? this.t('pwa.ios_description') : this.t('pwa.install_description')}</div>
            </div>
            <button class="btn btn-secondary" @click=${() => this.dismiss(DISMISS_KEY)}>${this.t('pwa.later')}</button>
            ${safari ? '' : html`<button class="btn btn-primary"
                @click=${() => this.dispatch(PWA_EVENTS.INSTALL_PROMPT_REQUESTED, null)}>${this.t('pwa.install')}</button>`}
        </div></div>`;
    }
}

customElements.define('pwa-install-banner', PWAInstallBanner);
