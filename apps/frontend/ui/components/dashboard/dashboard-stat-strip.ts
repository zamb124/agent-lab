/**
 * dashboard-stat-strip — четыре сводных метрики:
 *   - текущий тариф;
 *   - баланс компании;
 *   - потрачено в этом месяце;
 *   - количество здоровых сервисов.
 *
 * Container: читает подписку и статус сервисов, маппит результат в plain-props и отдаёт
 * пресентейшнл-плиткам.
 */

import { responsiveColumns } from '@platform/lib/styles/shared/grid.styles.js';
import { html, css } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { formatBillingRub } from '@platform/lib/utils/company-prices.js';
import './dashboard-stat-tile.js';
import type {CSSResultGroup, TemplateResult} from 'lit';
import type { OpController } from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

export class DashboardStatStrip extends PlatformElement {
    static i18nNamespace = 'frontend';

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host { display: block; }
            .strip {
                display: grid;
                ${responsiveColumns('auto-fit', 220)}
                gap: var(--space-4);
            }
        `,
    ];

    constructor() {
        super();
        this._subscription = this.useOp('frontend/billing_subscription');
        this._status = this.useOp('frontend/services_status_load');
        this._locale = this.select((s) => {
            const locale = s.i18n.locale;
            if (locale.length === 0) {
                throw new Error('dashboard-stat-strip: locale required');
            }
            return locale;
        });
        this._loaded = false;
    }
    private _subscription: OpController;
    private _status: OpController;
    private _locale: SelectController<string>;
    private _loaded: boolean;


    override platformBusReady(): void {
        if (this._loaded) return;
        this._loaded = true;
        this._subscription.run(null);
    }

    _planValue(subscription: unknown) {
        if (!isPlainRecord(subscription) || typeof subscription.plan !== 'string' || subscription.plan.length === 0) {
            return '—';
        }
        return this.t(`tariff_plans.${subscription.plan}.name`, null, 'billing');
    }

    _servicesValue(statusResult: unknown) {
        if (!isPlainRecord(statusResult) || !Array.isArray(statusResult.items)) {
            return '—';
        }
        const total = statusResult.items.length;
        const online = statusResult.items.filter((item: unknown) => isPlainRecord(item) && item.status === 'healthy').length;
        return `${online} / ${total}`;
    }

    override render(): TemplateResult {
        const result = this._subscription.lastResult;
        const subscription = isPlainRecord(result) ? result : null;
        const statusResult = this._status.lastResult;
        return html`
            <div class="strip">
                <dashboard-stat-tile
                    icon="target"
                    tone="accent"
                    label=${this.t('console_home.stat_plan')}
                    value=${this._planValue(subscription)}
                ></dashboard-stat-tile>
                <dashboard-stat-tile
                    icon="chart"
                    tone="success"
                    label=${this.t('console_home.stat_balance')}
                    value=${formatBillingRub(subscription?.available_balance, this._locale.value)}
                ></dashboard-stat-tile>
                <dashboard-stat-tile
                    icon="schedule"
                    tone="warning"
                    label=${this.t('console_home.stat_spent_month')}
                    value=${formatBillingRub(subscription?.current_month_spent, this._locale.value)}
                ></dashboard-stat-tile>
                <dashboard-stat-tile
                    icon="server"
                    tone="info"
                    label=${this.t('console_home.stat_services_online')}
                    value=${this._servicesValue(statusResult)}
                ></dashboard-stat-tile>
            </div>
        `;
    }
}

customElements.define('dashboard-stat-strip', DashboardStatStrip);
