/**
 * PlatformSidebar — унифицированный desktop-сайдбар сервиса.
 *
 * Поддержка collapsed mode (только иконки). Прозрачный design — использует slots для кастомизации.
 *
 * На телефоне навигацию обеспечивают platform-bottom-nav и platform-bottom-sheet.
 */
import { html, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../../platform-element/index.js';
import { CoreEvents } from '../../events/contract.js';
import { sidebarHostStyles, sidebarStyles } from '../../styles/shared/sidebar.styles.js';
import '../platform-icon.js';
import { surfaceActionStyles } from '../../styles/shared/button.styles.js';

export class PlatformSidebar extends PlatformElement {
    static override properties: PropertyDeclarations = {
        collapsed: { type: Boolean, reflect: true },
        logoSrc: { type: String, attribute: 'logo-src' },
        logoText: { type: String, attribute: 'logo-text' },
        /** Клик по блоку лого (иконка + название) открывает витрину `platform.services`. */
        logoOpensServices: { type: Boolean, attribute: 'logo-opens-services' },
    };
    declare collapsed: boolean;
    declare logoSrc: string;
    declare logoText: string;
    declare logoOpensServices: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        surfaceActionStyles,
        sidebarHostStyles,
        sidebarStyles,
    ];

    constructor() {
        super();
        this.collapsed = false;
        this.logoSrc = '';
        this.logoText = '';
        this.logoOpensServices = false;
    }

    protected override updated(changed: PropertyValues): void {
        super.updated(changed);
        if (changed.has('collapsed')) {
            this.dispatch(CoreEvents.UI_SIDEBAR_COLLAPSE_CHANGED, { collapsed: this.collapsed });
        }
    }

    toggleCollapse() {
        this.collapsed = !this.collapsed;
        this.emit('collapse-change', { collapsed: this.collapsed });
    }

    _renderCollapseControl() {
        const label = this.t(this.collapsed ? 'sidebar.expand' : 'sidebar.collapse', null, 'platform');
        return html`
            <button
                type="button"
                class="collapse-btn surface-action"
                aria-label=${label}
                title=${label}
                aria-expanded=${String(!this.collapsed)}
                @click=${this.toggleCollapse}
            >
                <platform-icon
                    name="chevron-left"
                    size="18"
                ></platform-icon>
            </button>
        `;
    }

    _onLogoServicesClick(e: Event) {
        e.stopPropagation();
        this.openModal('platform.services', {});
    }

    _renderLogo() {
        const hasLogoSlot = this.querySelector('[slot="logo"]');

        if (hasLogoSlot) {
            return html`
                <div class="sidebar-logo sidebar-logo--slot">
                    <slot name="logo"></slot>
                    ${this._renderCollapseControl()}
                </div>
            `;
        }

        const ariaLabel = this.t('services_switch.aria', null, 'platform');
        const logoBody = html`
            ${this.logoSrc
                ? html`
                    <div class="sidebar-logo-icon">
                        <img src="${this.logoSrc}" alt="">
                    </div>
                `
                : ''}
            ${this.logoText
                ? html`<span class="sidebar-logo-text">${this.logoText}</span>`
                : ''}
        `;

        if (this.logoOpensServices && (this.logoSrc || this.logoText)) {
            return html`
                <div class="sidebar-logo">
                    <button
                        type="button"
                        class="sidebar-logo-hit surface-action"
                        aria-label=${ariaLabel}
                        aria-haspopup="dialog"
                        title=${ariaLabel}
                        @click=${this._onLogoServicesClick}
                    >
                        ${logoBody}
                        ${!this.collapsed && this.logoText
                            ? html`<platform-icon name="chevron-down" size="14" aria-hidden="true"></platform-icon>`
                            : nothing}
                    </button>
                    ${this._renderCollapseControl()}
                </div>
            `;
        }

        return html`
            <div class="sidebar-logo">
                ${logoBody}
                ${this._renderCollapseControl()}
            </div>
        `;
    }

    override render(): TemplateResult {
        return html`
            <div class="sidebar-content">
                ${this._renderLogo()}
                <div class="sidebar-header">
                    <slot name="header"></slot>
                </div>
                <nav class="sidebar-nav">
                    <slot></slot>
                </nav>
            </div>
            <div class="sidebar-footer">
                <slot name="footer"></slot>
            </div>
        `;
    }
}

customElements.define('platform-sidebar', PlatformSidebar);
