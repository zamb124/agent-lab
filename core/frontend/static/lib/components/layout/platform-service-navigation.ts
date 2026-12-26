import { css, html, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { sidebarNavItemStyles } from '../../styles/shared/sidebar.styles.js';
import { PlatformElement } from '../../platform-element/index.js';
import { serviceLogoSrc, type PlatformServiceId } from '../../utils/platform-services-catalog.js';
import { readShellSidebarCollapsed } from '../../utils/shell-sidebar-preference.js';
import './platform-service-sidebar.js';
import '../platform-icon.js';
import '../platform-user.js';
import '../platform-notification-manager.js';
import '../platform-deployment-version.js';

interface ServiceRoute {
    route: string;
    label_key: string;
    icon: string;
    params?: Record<string, string>;
    search?: string;
    disabled?: boolean;
    count?: number;
}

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

    /** Flat, fixed service menus. The service resolves detail routes and access. */
    protected renderRouteMenu(items: readonly ServiceRoute[], current: string | null): TemplateResult {
        return html`<nav>
            ${items.map(item => {
                const label = this.t(item.label_key);
                const count = item.count ?? 0;
                return html`
                    <button class="nav-item" type="button" data-route-key=${item.route} ?disabled=${item.disabled}
                        aria-current=${!item.disabled && current === item.route ? 'page' : nothing}
                        title=${this.collapsed || count > 99 ? (count ? `${label} · ${count}` : label) : nothing}
                        @click=${() => this.navigate(item.route, item.params, item.search ? { search: item.search } : undefined)}>
                        <platform-icon name=${item.icon} size="18"></platform-icon>
                        <span class="nav-label">${label}</span>
                        ${count > 0 ? html`<span class="nav-badge">${count > 99 ? '99+' : count}</span>` : nothing}
                    </button>
                `;
            })}
        </nav>`;
    }

    protected renderServiceSidebar(service: PlatformServiceId, logoText: string, content: TemplateResult): TemplateResult {
        return html`
            <platform-service-sidebar
                logo-src=${serviceLogoSrc(service)}
                logo-text=${logoText}
                logo-opens-services
                ?collapsed=${this.collapsed}
                @collapse-change=${(e: CustomEvent<{ collapsed: boolean }>) => { this.collapsed = e.detail.collapsed; }}
            >
                ${content}
                <div slot="footer" class="service-profile">
                    <platform-user block data-notification-frame>
                        <platform-notification-manager slot="user-toolbar"></platform-notification-manager>
                    </platform-user>
                    <platform-deployment-version footer></platform-deployment-version>
                </div>
            </platform-service-sidebar>
        `;
    }
}
