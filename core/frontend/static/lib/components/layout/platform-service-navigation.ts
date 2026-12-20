import { css, html } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { sidebarNavItemStyles } from '../../styles/shared/sidebar.styles.js';
import { PlatformElement } from '../../platform-element/index.js';
import { readShellSidebarCollapsed } from '../../utils/shell-sidebar-preference.js';
import './platform-service-sidebar.js';
import '../platform-user.js';
import '../platform-notification-manager.js';
import '../platform-deployment-version.js';

/** Сервис задаёт логотип и навигацию. Оболочка и профиль общие для всех приложений. */
export abstract class PlatformServiceNavigation extends PlatformElement {
    static override properties: PropertyDeclarations = {
        collapsed: { type: Boolean, reflect: true },
    };

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        sidebarNavItemStyles,
        css`
            :host { display: block; height: 100%; }

            .service-profile {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                min-width: 0;
                width: 100%;
            }

            :host([collapsed]) .service-profile { align-items: center; }
            :host([collapsed]) platform-deployment-version { display: none; }
        `,
    ];

    declare collapsed: boolean;

    constructor() {
        super();
        this.collapsed = readShellSidebarCollapsed();
    }

    protected renderServiceSidebar(logoSrc: string, logoText: string, content: TemplateResult): TemplateResult {
        return html`
            <platform-service-sidebar
                logo-src=${logoSrc}
                logo-text=${logoText}
                logo-opens-services
                ?collapsed=${this.collapsed}
                @collapse-change=${(e: CustomEvent<{ collapsed: boolean }>) => { this.collapsed = e.detail.collapsed; }}
            >
                ${content}
                <div slot="footer" class="service-profile">
                    <platform-user block>
                        <platform-notification-manager slot="user-toolbar"></platform-notification-manager>
                    </platform-user>
                    <platform-deployment-version footer></platform-deployment-version>
                </div>
            </platform-service-sidebar>
        `;
    }
}
