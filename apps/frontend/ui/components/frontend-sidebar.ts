/**
 * FrontendSidebar — навигация консоли через events.
 */

import { navigationHeading } from '@platform/lib/styles/shared/records.styles.js';
import { html, css } from 'lit';
import { PlatformServiceNavigation } from '@platform/lib/components/layout/platform-service-navigation.js';
import { getPlatformBrandBootstrap } from '@platform/lib/utils/platform-brand.js';
import '@platform/lib/components/platform-icon.js';
import type {CSSResultGroup, TemplateResult} from 'lit';
import { routeChain } from '@platform/lib/events/reducers/router.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';

export class FrontendSidebar extends PlatformServiceNavigation {
    static override styles: CSSResultGroup = [
        PlatformServiceNavigation.styles,
        css`
            .nav-icon {
                width: 32px; height: 32px;
                display: flex; align-items: center; justify-content: center;
                flex-shrink: 0; border-radius: var(--radius-md);
                background: var(--glass-solid-medium);
                color: var(--text-secondary);
            }
            .nav-item.active .nav-icon, .nav-item:hover .nav-icon { color: inherit; }
            .nav-icon platform-icon { display: flex; }
            .services-section {
                padding-top: var(--space-4);
                border-top: 1px solid var(--glass-border-subtle);
                margin-top: var(--space-4);
            }
            .section-title { ${navigationHeading} }
            .service-link {
                display: flex; align-items: center; gap: var(--space-3);
                padding: var(--space-3) var(--space-4);
                border-radius: var(--radius-xl);
                cursor: pointer; background: transparent;
                border: 1px solid transparent;
                color: var(--text-secondary);
                font-size: var(--text-sm); font-weight: var(--font-medium);
                transition: var(--motion-transition-interactive);
                margin-bottom: var(--space-2); text-decoration: none; width: 100%; text-align: left;
            }
            .service-link:hover {
                background: var(--glass-solid-medium);
                border-color: var(--glass-border-subtle);
                color: var(--text-primary); transform: translateX(4px);
            }
            platform-service-sidebar[collapsed] .section-title,
            platform-service-sidebar[collapsed] .service-link span:not(.nav-icon) { display: none; }
            platform-service-sidebar[collapsed] .service-link { justify-content: center; padding: var(--space-3); }
            platform-service-sidebar[collapsed] .service-link:hover { transform: none; }
        `,
    ];

    constructor() {
        super();
        this._routeKeySel = this.select(({ router }) => {
            const key = router.routeKey ?? 'dashboard';
            return routeChain(router.routes, key).find(route => route.parent === 'dashboard')?.key ?? key;
        });
        this._authSel = this.select((s) => ({
            activeCompanyId: s.auth.activeCompanyId,
            canAdmin: s.auth.user?.canAdmin === true,
        }));
    }
    private readonly _routeKeySel: SelectController<string>;
    private _authSel: SelectController<any>;

    override render(): TemplateResult {
        const currentView = this._routeKeySel.value;
        const auth = this._authSel.value;
        const isSystem = auth.activeCompanyId === 'system';
        const t = (k: string, fallback?: string) => this.t(k) || fallback || k;
        const brand = getPlatformBrandBootstrap();
        const logoText = (brand === undefined || brand === null || typeof brand.platformName !== 'string' ? '' : brand.platformName).toUpperCase();

        return this.renderServiceSidebar(
            '/static/core/assets/service_logos/frontend_logo.svg',
            logoText,
            html`
                <nav>
                    ${this._renderNavItem('dashboard', 'chart', t('console_sidebar.dashboard', 'Dashboard'), currentView)}
                    ${this._renderNavItem('team', 'user', t('console_sidebar.team', 'Team'), currentView)}
                    ${this._renderNavItem('access', 'shield', t('console_sidebar.access', 'Access'), currentView)}
                    ${this._renderNavItem('namespaces', 'folder', t('console_sidebar.namespaces', 'Namespaces'), currentView)}
                    ${this._renderNavItem('ai-router', 'llm_node', t('routes.product-ai-router'), currentView)}
                    ${this._renderNavItem('api-keys', 'key', t('console_sidebar.api_keys', 'API keys'), currentView)}
                    ${this._renderNavItem('company-variables', 'variable', t('console_sidebar.company_variables', 'Company variables'), currentView)}
                    ${this._renderNavItem('company-voice-providers', 'microphone', t('console_sidebar.voice_providers', 'Voice providers'), currentView)}
                    ${this._renderNavItem('embed-configs', 'chat', t('console_sidebar.embed', 'Embed widgets'), currentView)}
                    ${this._renderNavItem('billing', 'database', t('console_sidebar.billing', 'Billing'), currentView)}
                    ${this._renderNavItem('settings', 'settings', t('console_sidebar.settings', 'Settings'), currentView)}
                    ${this._renderNavItem('scheduler-tasks', 'clock', t('console_sidebar.scheduler', 'Scheduler'), currentView)}
                    ${isSystem ? html`
                        ${this._renderNavItem('lead-requests', 'access-request', t('console_sidebar.leads', 'Leads'), currentView)}
                        ${this._renderNavItem('platform-tracing', 'workflow', t('console_sidebar.tracing', 'Tracing'), currentView)}
                        ${this._renderNavItem('crawl-report', 'globe', t('console_sidebar.crawl_report', 'Crawl report'), currentView)}
                        ${this._renderNavItem('platform-billing', 'database', t('console_sidebar.billing_admin', 'Billing admin'), currentView)}
                    ` : ''}
                </nav>

                <div class="services-section" data-hide-collapsed>
                    <div class="section-title">${t('console_sidebar.docs_section', 'Resources')}</div>
                    ${isSystem && auth.canAdmin ? html`
                        <a class="service-link" href="/ai-router/models">
                            <span class="nav-icon"><platform-icon name="database" size="18"></platform-icon></span>
                            <span>${t('console_sidebar.inference_service')}</span>
                        </a>
                    ` : ''}
                    <a class="service-link" href="/documentation">
                        <span class="nav-icon"><platform-icon name="book-open" size="18"></platform-icon></span>
                        <span>${t('console_sidebar.docs_link', 'Documentation')}</span>
                    </a>
                </div>
            `,
        );
    }

    _renderNavItem(view: string, icon: string, label: string, currentView: string) {
        return html`
            <button class="nav-item ${currentView === view ? 'active' : ''}" @click=${() => this.navigate(view)}>
                <span class="nav-icon"><platform-icon name=${icon} size="18"></platform-icon></span>
                <span class="nav-label">${label}</span>
            </button>
        `;
    }

}

customElements.define('frontend-sidebar', FrontendSidebar);
