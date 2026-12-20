/**
 * «Тара и контейнеры» — список контейнеров (`usage=container`) слева,
 * карточка тары справа: тип, текущее место, содержимое (quants + вложенная
 * тара) из `stock/containers/item`, действие «Переместить».
 */

import { selectableRow } from '../styles/stock-shared.styles.js';
import { html, css } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import type { OpController, ResourceController } from '@platform/lib/base/use-resource.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type { StockLocation, StockQuant } from '@platform/lib/events/wire/stock.gen.js';
import { usageIcon } from '../_helpers/stock-location-tree.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-resizable-split.js';
import '@platform/lib/components/platform-searchable-combobox.js';
import '@platform/lib/components/platform-empty-state.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-button.js';
import { stockPageStyles, stockSplitPageStyles } from '../styles/stock-page.styles.js';

export class StockPackagesPage extends PlatformPage {
    static override properties = {
        _selectedId: { state: true },
        _warehouseId: { state: true },
        _moveOpen: { state: true },
        _moveDest: { state: true },
    };
    declare private _selectedId: string;
    declare private _warehouseId: string;
    declare private _moveOpen: boolean;
    declare private _moveDest: string;

    static i18nNamespace = 'stock';

    static override styles = [
        PlatformPage.styles,
        stockPageStyles,
        stockSplitPageStyles,
        css`
            .pkg { ${selectableRow} }
            .pkg:hover { background: var(--bg-secondary); }
            .pkg.active { background: var(--accent-subtle); font-weight: var(--font-medium); }
            .pkg .where { color: var(--text-tertiary); font-size: var(--text-xs); margin-left: auto; }
            .move-bar { display: flex; gap: var(--space-2); align-items: center; margin: var(--space-3) 0; padding: var(--space-3); border: 1px solid var(--glass-border-subtle); border-radius: var(--radius-md); }
            .move-bar platform-searchable-combobox { flex: 1; }
            .meta { color: var(--text-secondary); font-size: var(--text-sm); display: flex; gap: var(--space-4); flex-wrap: wrap; }
        `,
    ];

    private _containers: OpController;
    private _item: OpController;
    private _moveOp: OpController;
    private _locations: ResourceController;
    private _warehouses: ResourceController;
    private _products: ResourceController;

    constructor() {
        super();
        this._selectedId = '';
        this._warehouseId = '';
        this._moveOpen = false;
        this._moveDest = '';
        this._containers = this.useOp('stock/containers_list');
        this._item = this.useOp('stock/container_item');
        this._moveOp = this.useOp('stock/container_move');
        this._locations = this.useResource('stock/locations', { autoload: true });
        this._warehouses = this.useResource('stock/warehouses', { autoload: true });
        this._products = this.useResource('stock/products', { autoload: true });
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this._containers.run({});
    }

    private _containerItems(): StockLocation[] {
        const result = this._containers.lastResult;
        if (!isPlainRecord(result) || !Array.isArray(result.items)) return [];
        return result.items.filter(isPlainRecord) as unknown as StockLocation[];
    }

    private _locationName(id: string | null | undefined): string {
        if (id === null || id === undefined || id === '') return '—';
        const row = this._locations.items.find((r) => isPlainRecord(r) && r.location_id === id);
        if (!isPlainRecord(row)) return id;
        const loc = row as unknown as StockLocation;
        return loc.complete_name || loc.name;
    }

    private _productName(id: string): string {
        const row = this._products.items.find((r) => isPlainRecord(r) && r.product_id === id);
        if (!isPlainRecord(row)) return id;
        return typeof row.name === 'string' && row.name !== '' ? row.name : id;
    }

    private _select(id: string) {
        this._selectedId = id;
        if (id !== '') this._item.run({ container_id: id });
    }

    private async _submitMove() {
        await this._moveOp.run({
            container_id: this._selectedId,
            dest_location_id: this._moveDest,
        });
        this._moveOpen = false;
        this._moveDest = '';
        this._containers.run({});
        this._item.run({ container_id: this._selectedId });
    }

    private _contents(): { quants: StockQuant[]; nested: StockLocation[] } {
        const result = this._item.lastResult;
        if (!isPlainRecord(result)) return { quants: [], nested: [] };
        const quants = Array.isArray(result.quants) ? result.quants.filter(isPlainRecord) as unknown as StockQuant[] : [];
        const nested = Array.isArray(result.children) ? result.children.filter(isPlainRecord) as unknown as StockLocation[] : [];
        return { quants, nested };
    }

    private _renderSide() {
        const whOptions = this._warehouses.items.filter(isPlainRecord).map((w) => ({ value: w.warehouse_id as string, label: w.name as string }));
        const containers = this._containerItems().filter((c) => this._warehouseId === '' || c.warehouse_id === this._warehouseId);
        return html`
            <platform-searchable-combobox density="dense"
                .label=${this.t('report.warehouse')}
                .value=${this._warehouseId}
                .options=${[{ value: '', label: this.t('report.all_warehouses') }, ...whOptions]}
                @change=${(e: CustomEvent) => { this._warehouseId = typeof e.detail.value === 'string' ? e.detail.value : ''; }}
            ></platform-searchable-combobox>
            ${containers.length === 0
                ? html`<platform-empty-state compact icon="box" title=${this.t('packages.empty')}></platform-empty-state>`
                : containers.map((c) => html`
                    <div class="pkg ${c.location_id === this._selectedId ? 'active' : ''}" @click=${() => this._select(c.location_id)}>
                        <platform-icon name="box" size="16"></platform-icon>
                        ${c.name}
                        <span class="where">${this._locationName(c.parent_id)}</span>
                    </div>
                `)}
        `;
    }

    private _renderMain() {
        if (this._selectedId === '') return html`<platform-empty-state icon="box" title=${this.t('packages.select_hint')}></platform-empty-state>`;
        const { quants, nested } = this._contents();
        const locOptions = this._locations.items.filter(isPlainRecord)
            .map((r) => r as unknown as StockLocation)
            .filter((l) => l.usage === 'view' || l.usage === 'bin')
            .map((l) => ({ value: l.location_id, label: l.complete_name || l.name }));
        return html`
            ${this._moveOpen ? html`
                <div class="move-bar">
                    <platform-searchable-combobox density="dense"
                        .label=${this.t('packages.move_dest')}
                        .value=${this._moveDest}
                        .options=${locOptions}
                        @change=${(e: CustomEvent) => { this._moveDest = typeof e.detail.value === 'string' ? e.detail.value : ''; }}
                    ></platform-searchable-combobox>
                    <platform-button variant="primary" ?disabled=${this._moveDest === ''} ?loading=${this._moveOp.busy}
                        @click=${() => this._submitMove()}>
                        <platform-icon name="truck" size="14"></platform-icon> ${this.t('packages.move')}
                    </platform-button>
                </div>
            ` : ''}
            <div class="section"><h2>${this.t('packages.contents')}</h2></div>
            ${quants.length === 0 && nested.length === 0
                ? html`<platform-empty-state title=${this.t('packages.empty_contents')}></platform-empty-state>`
                : html`<div class="records-table-scroll"><table class="records-table"><thead><tr>
                    <th>${this.t('report.col_product')}</th>
                    <th class="num">${this.t('report.col_qty')}</th>
                    <th class="num">${this.t('report.col_reserved')}</th>
                </tr></thead><tbody>
                    ${quants.map((q) => html`<tr>
                        <td data-label=${this.t('report.col_product')}>${this._productName(q.product_id)}</td>
                        <td class="num" data-label=${this.t('report.col_qty')}>${q.quantity}</td>
                        <td class="num" data-label=${this.t('report.col_reserved')}>${q.reserved_quantity}</td>
                    </tr>`)}
                    ${nested.map((n) => html`<tr>
                        <td colspan="3"><platform-icon name=${usageIcon(n.usage)} size="14"></platform-icon> ${n.name} <span style="color:var(--text-tertiary)">(${this.t('packages.nested')})</span></td>
                    </tr>`)}
                </tbody></table></div>`}
        `;
    }

    override render() {
        const c = this._containerItems().find((x) => x.location_id === this._selectedId);
        return html`
            <page-header
                title=${c?.name ?? (this._selectedId || this.t('routes.stock_packages'))}
                subtitle=${this._selectedId ? `${this.t('packages.current_location')}: ${this._locationName(c?.parent_id)}` : ''}
            >
                ${this._selectedId !== '' ? html`
                    <platform-button slot="actions" variant="secondary" density="compact" @click=${() => { this._moveOpen = !this._moveOpen; }}>
                        <platform-icon name="truck" size="14"></platform-icon> ${this.t('packages.move')}
                    </platform-button>
                ` : ''}
            </page-header>
            <platform-resizable-split storage-key="packages" storage-scope="stock" min-size="220" max-size="420">
                <div class="side" slot="side">${this._renderSide()}</div>
                <div class="main">${this._renderMain()}</div>
            </platform-resizable-split>
        `;
    }
}

customElements.define('stock-packages-page', StockPackagesPage);
