/**
 * Пульс склада: остатки со стоимостью и открытые переводы первого склада.
 */

import { html, css } from 'lit';
import type { PropertyValues } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import type { OpController, ResourceController } from '@platform/lib/base/use-resource.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-empty-state.js';
import { stockNames, stockStateLabel } from '../_helpers/stock-names.js';
import { stockPageStyles } from '../styles/stock-page.styles.js';

interface PulseQuantRow {
    product_id?: unknown;
    location_id?: unknown;
    quantity?: unknown;
    reserved_quantity?: unknown;
    available_quantity?: unknown;
    avg_cost?: unknown;
    value?: unknown;
}

interface PulseTransferRow {
    name?: unknown;
    operation_code?: unknown;
    state?: unknown;
}

interface WarehousePulseResult {
    quants?: PulseQuantRow[];
    transfers?: PulseTransferRow[];
}

function isWarehousePulse(value: unknown): value is WarehousePulseResult {
    if (!isPlainRecord(value)) {
        return false;
    }
    if (value.quants !== undefined && !Array.isArray(value.quants)) {
        return false;
    }
    if (value.transfers !== undefined && !Array.isArray(value.transfers)) {
        return false;
    }
    return true;
}

export class StockHomePage extends PlatformPage {
    static i18nNamespace = 'stock';

    private _warehouseId: string;
    private _warehouses: ResourceController;
    private _pulse: OpController;
    private _products: ResourceController;
    private _locations: ResourceController;

    static override styles = [
        PlatformPage.styles,
        stockPageStyles,
        css`
            .section-title {
                color: var(--text-tertiary); font-size: var(--text-xs);
                font-weight: var(--font-semibold); letter-spacing: var(--tracking-wide);
                text-transform: uppercase; margin-bottom: var(--space-2);
            }
            .records-table-scroll { margin-bottom: var(--space-4); }
            platform-empty-state:not([compact]) { margin-top: var(--space-8); }
            platform-empty-state[compact] { margin-bottom: var(--space-4); }
        `,
    ];

    constructor() {
        super();
        this._warehouses = this.useResource('stock/warehouses', { autoload: true });
        this._pulse = this.useOp('stock/warehouse_pulse');
        this._warehouseId = '';
        this._products = this.useResource('stock/products', { autoload: true });
        this._locations = this.useResource('stock/locations', { autoload: true });
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (this._warehouseId === '') {
            const first = this._warehouses.items[0];
            if (first && typeof first.warehouse_id === 'string') {
                this._warehouseId = first.warehouse_id;
                void this._pulse.run({ warehouse_id: first.warehouse_id });
            }
        }
    }

    override render() {
        const rawPulse = this._pulse.lastResult;
        const pulse = isWarehousePulse(rawPulse) ? rawPulse : null;
        const quants = pulse?.quants ?? [];
        const transfers = pulse?.transfers ?? [];
        const products = stockNames(this._products.items, 'product_id');
        const locations = stockNames(this._locations.items, 'location_id');
        return html`
            <div class="wrap">
                <page-header title=${this.t('home.title')} subtitle=${this.t('home.subtitle')}></page-header>
                ${this._warehouses.loading || this._pulse.busy
                    ? html`<platform-empty-state loading></platform-empty-state>`
                    : !pulse
                    ? html`<platform-empty-state icon="box" title=${this.t('home.empty')}></platform-empty-state>`
                    : html`
                    <div class="section-title">${this.t('home.quants')}</div>
                    ${quants.length === 0
                        ? html`<platform-empty-state compact title=${this.t('home.empty_quants')}></platform-empty-state>`
                        : html`<div class="records-table-scroll"><table class="records-table">
                            <thead><tr>
                                <th>${this.t('fields.product')}</th>
                                <th>${this.t('fields.location')}</th>
                                <th class="num">${this.t('fields.qty')}</th>
                                <th class="num">${this.t('fields.reserved')}</th>
                                <th class="num">${this.t('fields.available')}</th>
                                <th class="num">${this.t('fields.avg_cost')}</th>
                                <th class="num">${this.t('fields.value')}</th>
                            </tr></thead>
                            <tbody>
                                ${quants.map((row: PulseQuantRow) => html`
                                    <tr>
                                        <td data-label=${this.t('fields.product')}>${products.get(String(row.product_id)) ?? row.product_id}</td>
                                        <td data-label=${this.t('fields.location')}>${locations.get(String(row.location_id)) ?? row.location_id}</td>
                                        <td class="num" data-label=${this.t('fields.qty')}>${row.quantity}</td>
                                        <td class="num" data-label=${this.t('fields.reserved')}>${row.reserved_quantity}</td>
                                        <td class="num" data-label=${this.t('fields.available')}>${row.available_quantity}</td>
                                        <td class="num" data-label=${this.t('fields.avg_cost')}>${row.avg_cost}</td>
                                        <td class="num" data-label=${this.t('fields.value')}>${row.value}</td>
                                    </tr>
                                `)}
                            </tbody>
                        </table></div>`}
                    <div class="section-title">${this.t('home.transfers')}</div>
                    ${transfers.length === 0
                        ? html`<platform-empty-state compact title=${this.t('transfers.empty')}></platform-empty-state>`
                        : html`<div class="records-table-scroll"><table class="records-table">
                            <thead><tr>
                                <th>${this.t('fields.name')}</th>
                                <th>${this.t('fields.type')}</th>
                                <th>${this.t('fields.state')}</th>
                            </tr></thead>
                            <tbody>
                                ${transfers.map((row: PulseTransferRow) => html`
                                    <tr>
                                        <td data-label=${this.t('fields.name')}>${row.name}</td>
                                        <td data-label=${this.t('fields.type')}>${row.operation_code}</td>
                                        <td data-label=${this.t('fields.state')}>${stockStateLabel(this, row.state)}</td>
                                    </tr>
                                `)}
                            </tbody>
                        </table></div>`}
                `}
            </div>
        `;
    }
}

customElements.define('stock-home-page', StockHomePage);
