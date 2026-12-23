/**
 * Страница dashboard — главная страница консоли. Тонкая композиция четырёх
 * атомарных секций: hero, strip метрик, витрина сервисов, быстрые действия.
 */

import { html, css } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import '@platform/lib/components/layout/page-header.js';
import '../components/dashboard/dashboard-hero.js';
import '../components/dashboard/dashboard-stat-strip.js';
import '../components/dashboard/dashboard-services-grid.js';
import '../components/dashboard/dashboard-quick-actions.js';
import type {CSSResultGroup, TemplateResult} from 'lit';

export class DashboardPage extends PlatformPage {
    static i18nNamespace = 'frontend';

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        css`
            :host {
                display: flex;
                flex-direction: column;
            }
            section { margin-bottom: var(--space-8); }
            section:last-child { margin-bottom: 0; }
            @media (min-width: 768px) {
                .section--hero { order: 1; }
                .section--stats { order: 2; }
                .section--services { order: 3; }
                .section--quick { order: 4; }
            }
            @media (max-width: 767px) {
                section { margin-bottom: var(--page-section-gap); }
                .section--services { order: 1; }
                .section--hero { order: 2; }
                .section--stats { order: 3; }
                .section--quick { order: 4; }
            }
        `,
    ];

    private readonly _status = this.useOp('frontend/services_status_load');

    override platformBusReady(): void {
        // Both the counters and the mobile launcher observe this shared operation.
        if (!this._status.busy) void this._status.run(null);
    }

    override render(): TemplateResult {
        return html`
            <page-header title=${this.t('routes.dashboard')}></page-header>
            <section class="section--hero"><dashboard-hero></dashboard-hero></section>
            <section class="section--stats"><dashboard-stat-strip></dashboard-stat-strip></section>
            <section class="section--services"><dashboard-services-grid></dashboard-services-grid></section>
            <section class="section--quick"><dashboard-quick-actions></dashboard-quick-actions></section>
        `;
    }
}

customElements.define('dashboard-page', DashboardPage);
