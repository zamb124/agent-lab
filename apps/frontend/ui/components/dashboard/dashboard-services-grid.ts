/** The dashboard supplies service health and handles product page navigation. */
import { html, css } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { PLATFORM_SERVICES } from '@platform/lib/utils/platform-services-catalog.js';
import '@platform/lib/components/platform-services-launcher.js';
import type {CSSResultGroup, TemplateResult} from 'lit';
import type { OpController } from '@platform/lib/base/use-resource.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

const DASHBOARD_SERVICES = PLATFORM_SERVICES.filter((s) => s.id !== 'frontend');
const SERVICE_IDS = DASHBOARD_SERVICES.map(service => service.id);

export class DashboardServicesGrid extends PlatformElement {
    static i18nNamespace = 'frontend';

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                min-width: 0;
                max-width: 100%;
                box-sizing: border-box;
            }
            .header { margin-bottom: var(--space-5); }
            .title {
                font-size: var(--text-2xl);
                font-weight: var(--font-semibold);
                color: var(--text-primary);
                margin: 0;
            }
            @media (max-width: 767px) {
                .header { margin-bottom: var(--space-3); }
                .title { font-size: var(--text-xl); }
            }
        `,
    ];

    private readonly _status: OpController = this.useOp('frontend/services_status_load');

    _healthForService(statusResult: unknown, healthName: string) {
        if (!isPlainRecord(statusResult) || !Array.isArray(statusResult.items)) {
            return 'unknown';
        }
        for (const item of statusResult.items) {
            if (!isPlainRecord(item)) continue;
            if (item.name !== healthName) continue;
            return item.status === 'healthy' ? 'healthy' : 'unhealthy';
        }
        return 'unknown';
    }

    override render(): TemplateResult {
        const status = this._status.lastResult;
        const healthByServiceId = Object.fromEntries(DASHBOARD_SERVICES.map(service =>
            [service.id, this._healthForService(status, service.healthName)]));
        return html`
            <div class="header">
                <h2 class="title">${this.t('console_home.services_title')}</h2>
            </div>
            <platform-services-launcher
                layout="catalog"
                .includeServiceIds=${SERVICE_IDS}
                .healthByServiceId=${healthByServiceId}
                @product-info=${(event: CustomEvent<{ product: string }>) => this.navigate(`product-${event.detail.product}`)}
            ></platform-services-launcher>
        `;
    }
}

customElements.define('dashboard-services-grid', DashboardServicesGrid);
