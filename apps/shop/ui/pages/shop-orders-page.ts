/**
 * Заказы магазина: доска по статусам, действия перехода по матрице backend'а.
 * Список живёт в `lastResult` опа `shop/orders_list`: push `shop/order/*`
 * перезапускает его в фабрике — доска обновляется realtime без ручного state.
 */

import { html, css, nothing } from 'lit';
import type { PropertyValues } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import type { OpController, ResourceController } from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import { formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import { formatPlatformNumber } from '@platform/lib/utils/format-platform-number.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-empty-state.js';
import '@platform/lib/components/platform-icon.js';
import '../components/shop-page-head.js';
import { shopHeadRow } from '../components/shop-page-head.js';
import type { ShopHeadRow } from '../components/shop-page-head.js';

const COLUMNS = ['new', 'accepted', 'preparing', 'delivering', 'done', 'cancelled'] as const;
const NEXT: Record<string, string[]> = {
    new: ['accepted', 'cancelled'],
    accepted: ['preparing', 'cancelled'],
    preparing: ['delivering', 'done', 'cancelled'],
    delivering: ['done'],
};
const ACTION_ICON: Record<string, string> = {
    accepted: 'check',
    preparing: 'restaurant',
    delivering: 'truck',
    done: 'done-all',
    cancelled: 'close',
};

interface OrderItemRow {
    product_id: string;
    name: string;
    qty: number;
    price_minor: number;
}

interface OrderRow {
    shop_order_id: string;
    public_code: string;
    status: string;
    customer_name: string;
    customer_phone: string;
    delivery_type: string;
    table_label: string;
    address: string;
    delivery_eta_minutes?: number | null;
    delivery_flat?: string;
    delivery_entrance?: string;
    delivery_floor?: string;
    delivery_intercom?: string;
    comment: string;
    items_total_minor: number;
    delivery_fee_minor: number;
    total_minor: number;
    currency: string;
    created_at?: string;
    items: OrderItemRow[];
}

interface OrdersPage {
    items?: OrderRow[];
}

export class ShopOrdersPage extends PlatformPage {
    static i18nNamespace = 'shop';

    declare shopId: string;

    private _shops: ResourceController;
    private _listOp: OpController;
    private _statusOp: OpController;
    private _locale: SelectController<string>;
    private _prevStatus = new Map<string, string>();
    private _moved = new Set<string>();
    private _primed = false;
    private _movedTimer: number | undefined;
    private _collapsed = new Set<string>(['done', 'cancelled']);
    private _staleResult: unknown = undefined;

    static override properties = {
        shopId: { type: String, attribute: 'shop-id' },
    };

    static override styles = [
        PlatformPage.styles,
        css`
            :host { display: block; height: 100%; overflow: hidden; }
            .wrap { height: 100%; display: flex; flex-direction: column; padding: var(--island-page-inset) var(--island-page-inset) 0; }
            .board {
                flex: 1;
                min-height: 0;
                display: flex;
                gap: var(--space-3);
                overflow-x: auto;
                padding-bottom: var(--space-6);
            }
            .col {
                flex: 1 1 0;
                min-width: 200px;
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                overflow-y: auto;
                border-radius: var(--radius-lg);
                background: color-mix(in srgb, var(--text-primary) 3%, transparent);
                padding: var(--space-2);
            }
            .col.collapsed {
                flex: 0 0 48px;
                min-width: 0;
                align-items: center;
                padding: var(--space-2) 0;
            }
            .col.collapsed .col-title {
                writing-mode: vertical-rl;
                transform: rotate(180deg);
                white-space: nowrap;
                flex: 1;
            }
            button.col-title {
                appearance: none;
                background: none;
                border: 0;
                font: inherit;
                font-size: var(--text-xs);
                font-weight: var(--font-semibold);
                color: var(--text-tertiary);
                text-transform: uppercase;
                letter-spacing: 0.04em;
                padding: var(--space-1) var(--space-2);
                cursor: pointer;
                text-align: left;
            }
            .col-title.new { color: var(--color-primary, var(--text-secondary)); }
            .card {
                background: var(--bg-surface);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-md);
                padding: var(--space-3);
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                box-shadow: var(--shadow-xs, 0 1px 2px rgb(0 0 0 / 0.05));
            }
            .card.moved { animation: orderMoved 0.9s var(--motion-ease-standard) 2; }
            @keyframes orderMoved {
                0% {
                    border-color: var(--color-primary, var(--text-primary));
                    box-shadow: 0 0 0 4px color-mix(in srgb, var(--color-primary, var(--text-primary)) 30%, transparent);
                }
                100% {
                    border-color: var(--glass-border-subtle);
                    box-shadow: var(--shadow-xs, 0 1px 2px rgb(0 0 0 / 0.05));
                }
            }
            .card-top { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-2); }
            .card-top .top-right { display: flex; align-items: center; gap: var(--space-1); min-width: 0; }
            .card-top .top-right .time { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
            .card-top .top-right .act-cancel { flex-shrink: 0; }
            .card-top .act-cancel { margin-block: -4px; opacity: 0.55; }
            .card-top .act-cancel:hover { opacity: 1; }
            .code { font-weight: var(--font-semibold); color: var(--text-primary); font-variant-numeric: tabular-nums; }
            .time { font-size: var(--text-2xs, 10px); color: var(--text-tertiary); font-variant-numeric: tabular-nums; }
            .meta { font-size: var(--text-xs); color: var(--text-tertiary); }
            .comment { font-size: var(--text-xs); color: var(--text-secondary); font-style: italic; }
            .items {
                font-size: var(--text-xs);
                color: var(--text-secondary);
                max-height: 6.5em;
                overflow-y: auto;
                flex: 0 0 auto;
            }
            .items div { display: flex; justify-content: space-between; gap: var(--space-2); }
            .items div span:first-child { min-width: 0; }
            .items div span:last-child { flex-shrink: 0; white-space: nowrap; font-variant-numeric: tabular-nums; }
            .totals { display: flex; flex-direction: column; gap: 2px; border-top: 1px solid var(--glass-border-subtle); padding-top: var(--space-2); }
            .fee { font-size: var(--text-2xs, 10px); color: var(--text-tertiary); display: flex; justify-content: space-between; }
            .total { font-weight: var(--font-semibold); color: var(--text-primary); font-variant-numeric: tabular-nums; display: flex; justify-content: space-between; }
            .card-actions { display: flex; flex-direction: column; gap: var(--space-1); }
            .card-actions platform-button {
                min-width: 0;
                --btn-padding: 5px 12px;
                --btn-font-size: var(--text-sm);
                --btn-radius: var(--radius-md);
            }
            .card-actions platform-button platform-icon { flex-shrink: 0; }
        `,
    ];

    constructor() {
        super();
        this._shops = this.useResource('shop/shops');
        this._listOp = this.useOp('shop/orders_list');
        this._statusOp = this.useOp('shop/order_set_status');
        this._locale = this.select((state) => (state.i18n.locale === '' ? 'en' : state.i18n.locale));
    }

    override connectedCallback(): void {
        super.connectedCallback();
        void this._loadOrders();
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        const prevShopId = changed.get('shopId');
        if (typeof prevShopId === 'string' && prevShopId !== this.shopId) {
            this._primed = false;
            this._prevStatus.clear();
            // lastResult ещё относится к прежнему магазину — праймиться по нему нельзя.
            this._staleResult = this._listOp.lastResult;
            void this._loadOrders();
        }
        this._diffOrders();
    }

    private _diffOrders(): void {
        const rows = this._orders();
        if (!this._primed) {
            // Не подсвечиваем и не тостим на первой загрузке — только на дельте.
            if (this._listOp.lastResult === null || this._listOp.lastResult === undefined || this._listOp.lastResult === this._staleResult) return;
            this._primed = true;
            this._prevStatus = new Map(rows.map((o) => [o.shop_order_id, o.status]));
            return;
        }
        let changed = false;
        for (const order of rows) {
            const prev = this._prevStatus.get(order.shop_order_id);
            if (prev === undefined && order.status === 'new') {
                this.toast('toast.order_arrived', { type: 'info', vars: { code: `#${order.public_code}` } });
                this._moved.add(order.shop_order_id);
                changed = true;
            } else if (prev !== undefined && prev !== order.status) {
                this._moved.add(order.shop_order_id);
                changed = true;
            }
        }
        this._prevStatus = new Map(rows.map((o) => [o.shop_order_id, o.status]));
        if (changed) {
            this.requestUpdate();
            window.clearTimeout(this._movedTimer);
            this._movedTimer = window.setTimeout(() => {
                this._moved.clear();
                this.requestUpdate();
            }, 2500);
        }
    }

    private _toggleColumn(col: string): void {
        if (!this._collapsed.delete(col)) this._collapsed.add(col);
        this.requestUpdate();
    }

    private async _loadOrders(): Promise<void> {
        if (this.shopId === '') return;
        await Promise.all([
            this._listOp.run({ shop_id: this.shopId, limit: 200 }),
            this._shops.load(),
        ]);
    }

    private _shop(): ShopHeadRow | null {
        const row = this._shops.items.find((s) => (s as { shop_id?: string }).shop_id === this.shopId);
        return shopHeadRow(row);
    }

    private _orders(): OrderRow[] {
        const result = this._listOp.lastResult as OrdersPage | null;
        return Array.isArray(result?.items) ? result.items : [];
    }

    private _money(minor: number, currency: string): string {
        return `${formatPlatformNumber(minor / 100, this._locale.value, { minimumFractionDigits: 0, maximumFractionDigits: 2 })} ${currency}`;
    }

    private _time(iso: string | undefined): string {
        if (iso === undefined || iso === '') return '';
        const date = new Date(iso);
        return Number.isNaN(date.getTime()) ? '' : formatPlatformDateTime(date, this._locale.value);
    }

    private async _setStatus(order: OrderRow, status: string) {
        await this._statusOp.run({
            shop_id: this.shopId,
            shop_order_id: order.shop_order_id,
            status,
        });
    }

    private _deliveryDetails(order: OrderRow): string {
        // «кв. 12, подъезд 2, этаж 3, домофон 45» — подробности для курьера.
        return [
            [this.t('orders.addr_flat'), order.delivery_flat],
            [this.t('orders.addr_entrance'), order.delivery_entrance],
            [this.t('orders.addr_floor'), order.delivery_floor],
            [this.t('orders.addr_intercom'), order.delivery_intercom],
        ]
            .filter(([, v]) => typeof v === 'string' && v !== '')
            .map(([k, v]) => `${k} ${v}`)
            .join(', ');
    }

    private _card(order: OrderRow) {
        const fee = order.delivery_fee_minor;
        const details = this._deliveryDetails(order);
        return html`
            <div class="card ${this._moved.has(order.shop_order_id) ? 'moved' : ''}">
                <div class="card-top">
                    <span class="code">#${order.public_code}</span>
                    <span class="top-right">
                        <span class="time">${this._time(order.created_at)}</span>
                        ${(NEXT[order.status] ?? []).includes('cancelled')
                            ? html`<platform-button
                                icon-only density="dense" variant="ghost" class="act-cancel"
                                title=${this.t('orders.action.cancelled')}
                                ?loading=${this._statusOp.busy}
                                @click=${() => this._setStatus(order, 'cancelled')}
                            ><platform-icon name="close" size="14"></platform-icon></platform-button>`
                            : nothing}
                    </span>
                </div>
                <span class="meta">${order.customer_phone === '' ? order.customer_name : `${order.customer_name} · ${order.customer_phone}`}</span>
                <span class="meta">
                    ${this.t(`orders.delivery.${order.delivery_type}`)}${order.delivery_type === 'delivery' && order.delivery_eta_minutes ? ` · ${this.t('orders.eta', { min: order.delivery_eta_minutes })}` : ''}${order.delivery_type === 'onsite' && order.table_label !== '' ? ` · ${order.table_label}` : ''}${order.delivery_type === 'delivery' && order.address !== '' ? ` · ${order.address}` : ''}
                </span>
                ${details === '' ? nothing : html`<span class="meta">${details}</span>`}
                ${order.comment === '' ? nothing : html`<span class="comment">«${order.comment}»</span>`}
                <div class="items">
                    ${order.items.map((item) => html`
                        <div><span>${item.qty}× ${item.name}</span><span>${this._money(item.price_minor * item.qty, order.currency)}</span></div>
                    `)}
                </div>
                <div class="totals">
                    ${fee === 0 ? nothing : html`<span class="fee"><span>${this.t('orders.fee')}</span><span>${this._money(fee, order.currency)}</span></span>`}
                    <span class="total"><span>${this.t('orders.total')}</span><span>${this._money(order.total_minor, order.currency)}</span></span>
                </div>
                <div class="card-actions">
                    ${(NEXT[order.status] ?? [])
                        .filter((next) => next !== 'cancelled')
                        .filter((next) => !(order.delivery_type !== 'delivery' && next === 'delivering'))
                        .map((next, i) => html`
                        <platform-button
                            variant=${i === 0 ? 'primary' : 'secondary'}
                            ?loading=${this._statusOp.busy}
                            @click=${() => this._setStatus(order, next)}
                        ><platform-icon name=${ACTION_ICON[next] ?? 'check'} size="14"></platform-icon><span>${this.t(`orders.action.${next}`)}</span></platform-button>
                        `)}
                </div>
            </div>
        `;
    }

    override render() {
        const orders = this._orders();
        return html`
            <div class="wrap">
                <shop-page-head
                    .shop=${this._shop()}
                    shop-id=${this.shopId}
                    section=${this.t('routes.shop_orders')}
                ></shop-page-head>
                ${this._listOp.busy && orders.length === 0
                    ? html`<platform-empty-state loading></platform-empty-state>`
                    : orders.length === 0
                    ? html`<platform-empty-state icon="scroll-text" title=${this.t('orders.empty')}></platform-empty-state>`
                    : html`
                        <div class="board">
                            ${COLUMNS.map((col) => {
                                const rows = orders.filter((o) => o.status === col);
                                const collapsed = this._collapsed.has(col);
                                return html`
                                    <div class="col ${collapsed ? 'collapsed' : ''}">
                                        <button class="col-title ${col}" @click=${() => this._toggleColumn(col)}>${this.t(`orders.status.${col}`)} · ${rows.length}</button>
                                        ${collapsed ? nothing : rows.map((o) => this._card(o))}
                                    </div>
                                `;
                            })}
                        </div>
                    `}
            </div>
        `;
    }
}

customElements.define('shop-orders-page', ShopOrdersPage);
