/**
 * PlatformServiceSidebar — единая оболочка shell-сайдбара сервисов.
 * Передаёт слоты в platform-sidebar и сохраняет состояние сворачивания для текущей ширины.
 */
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '../../platform-element/index.js';
import {
    COMPACT_SIDEBAR_QUERY,
    readShellSidebarCollapsed,
    writeShellSidebarCollapsed,
} from '../../utils/shell-sidebar-preference.js';
import './platform-sidebar.js';

export class PlatformServiceSidebar extends PlatformElement {
    static override properties: PropertyDeclarations = {
        collapsed: { type: Boolean, reflect: true },
        logoSrc: { type: String, attribute: 'logo-src' },
        logoText: { type: String, attribute: 'logo-text' },
        logoOpensServices: { type: Boolean, attribute: 'logo-opens-services' },
    };

    declare collapsed: boolean;
    declare logoSrc: string;
    declare logoText: string;
    declare logoOpensServices: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                height: 100%;
            }
            platform-sidebar {
                height: 100%;
            }
        `,
    ];

    constructor() {
        super();
        this.collapsed = readShellSidebarCollapsed();
        this.logoSrc = '';
        this.logoText = '';
        this.logoOpensServices = false;
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.useDomEvent(window.matchMedia(COMPACT_SIDEBAR_QUERY), 'change', () => {
            const collapsed = readShellSidebarCollapsed();
            if (collapsed === this.collapsed) return;
            this.collapsed = collapsed;
            this.emit('collapse-change', { collapsed });
        });
    }

    _onCollapseChange(e: CustomEvent<{ collapsed?: unknown }>): void {
        e.stopPropagation();
        const next = e.detail?.collapsed;
        if (typeof next !== 'boolean') {
            throw new Error('platform-sidebar collapse-change: expected detail.collapsed boolean');
        }
        this.collapsed = next;
        writeShellSidebarCollapsed(next);
        this.emit('collapse-change', { collapsed: next });
    }

    _userLogoSlotPresent(): boolean {
        return Array.from(this.children).some((n) => n instanceof Element && n.getAttribute('slot') === 'logo');
    }

    override render(): TemplateResult {
        const logoBridge = this._userLogoSlotPresent()
            ? html`<slot name="logo" slot="logo"></slot>`
            : null;
        return html`
            <platform-sidebar
                logo-src=${this.logoSrc}
                logo-text=${this.logoText}
                ?logo-opens-services=${this.logoOpensServices}
                ?collapsed=${this.collapsed}
                @collapse-change=${this._onCollapseChange}
            >
                ${logoBridge}
                <slot name="header" slot="header"></slot>
                <slot></slot>
                <slot name="footer" slot="footer"></slot>
            </platform-sidebar>
        `;
    }
}

customElements.define('platform-service-sidebar', PlatformServiceSidebar);
