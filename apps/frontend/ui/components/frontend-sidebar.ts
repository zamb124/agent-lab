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

const COMMON_ROUTES = [
    { route: 'dashboard', icon: 'chart', label_key: 'console_sidebar.dashboard' },
    { route: 'team', icon: 'user', label_key: 'console_sidebar.team' },
    { route: 'access', icon: 'shield', label_key: 'console_sidebar.access' },
    { route: 'namespaces', icon: 'folder', label_key: 'console_sidebar.namespaces' },
    { route: 'ai-router', icon: 'llm_node', label_key: 'routes.product-ai-router' },
    { route: 'api-keys', icon: 'key', label_key: 'console_sidebar.api_keys' },
    { route: 'company-variables', icon: 'variable', label_key: 'console_sidebar.company_variables' },
    { route: 'company-voice-providers', icon: 'microphone', label_key: 'console_sidebar.voice_providers' },
    { route: 'embed-configs', icon: 'chat', label_key: 'console_sidebar.embed' },
    { route: 'billing', icon: 'database', label_key: 'console_sidebar.billing' },
    { route: 'settings', icon: 'settings', label_key: 'console_sidebar.settings' },
    { route: 'scheduler-tasks', icon: 'clock', label_key: 'console_sidebar.scheduler' },
] as const;

const SYSTEM_ROUTES = [
    { route: 'lead-requests', icon: 'access-request', label_key: 'console_sidebar.leads' },
    { route: 'platform-tracing', icon: 'workflow', label_key: 'console_sidebar.tracing' },
    { route: 'crawl-report', icon: 'globe', label_key: 'console_sidebar.crawl_report' },
    { route: 'platform-billing', icon: 'database', label_key: 'console_sidebar.billing_admin' },
] as const;

export class FrontendSidebar extends PlatformServiceNavigation {
    static override styles: CSSResultGroup = [
        PlatformServiceNavigation.styles,
        css`
            .services-section {
                padding-top: var(--space-4);
                border-top: 1px solid var(--glass-border-subtle);
                margin-top: var(--space-4);
            }
            .section-title { ${navigationHeading} }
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
    private readonly _authSel: SelectController<{ activeCompanyId: string | null; canAdmin: boolean }>;

    override render(): TemplateResult {
        const currentView = this._routeKeySel.value;
        const auth = this._authSel.value;
        const isSystem = auth.activeCompanyId === 'system';
        const brand = getPlatformBrandBootstrap();
        const logoText = (brand === undefined || brand === null || typeof brand.platformName !== 'string' ? '' : brand.platformName).toUpperCase();

        return this.renderServiceSidebar(
            '/static/core/assets/service_logos/frontend_logo.svg',
            logoText,
            html`
                ${this.renderRouteMenu(isSystem ? [...COMMON_ROUTES, ...SYSTEM_ROUTES] : COMMON_ROUTES, currentView)}
                <div class="services-section" data-hide-collapsed>
                    <div class="section-title">${this.t('console_sidebar.docs_section')}</div>
                    ${isSystem && auth.canAdmin ? html`
                        <a class="nav-item" href="/ai-router/models">
                            <platform-icon name="database" size="18"></platform-icon>
                            <span class="nav-label">${this.t('console_sidebar.inference_service')}</span>
                        </a>
                    ` : ''}
                    <a class="nav-item" href="/documentation">
                        <platform-icon name="book-open" size="18"></platform-icon>
                        <span class="nav-label">${this.t('console_sidebar.docs_link')}</span>
                    </a>
                </div>
            `,
        );
    }

}

customElements.define('frontend-sidebar', FrontendSidebar);
