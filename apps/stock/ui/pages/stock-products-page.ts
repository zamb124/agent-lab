/**
 * Номенклатура склада: продукты и метод оценки карточки.
 *
 * «Новый товар» открывает picker каталога — подключить существующий
 * (`stock/product_create` с `product_id`) или создать новый в модалке.
 * Клик по строке — правка карточки.
 */

import { mutedBadge } from '@platform/lib/styles/shared/badge.styles.js';
import { thumbnail } from '@platform/lib/styles/shared/thumbnail.styles.js';
import { html, css, nothing } from 'lit';
import { ChangedEntries } from '@platform/lib/platform-element/change-highlight.js';
import { changeStyles } from '@platform/lib/styles/shared/records.styles.js';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import type { ResourceController } from '@platform/lib/base/use-resource.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { buildPlatformFileDownloadUrl } from '@platform/lib/utils/platform-files-url.js';
import type { StockProductView } from '@platform/lib/events/wire/stock.gen.js';
import { PlatformCatalogProductPicker } from '@platform/lib/catalog/product-picker.js';
import type { CatalogProductPick } from '@platform/lib/catalog/product-picker.js';
import { StockProductModal } from '../modals/stock-product-modal.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-empty-state.js';
import { stockPageStyles } from '../styles/stock-page.styles.js';

export class StockProductsPage extends PlatformPage {
    static i18nNamespace = 'stock';

    private _products: ResourceController;

    static override styles = [
        PlatformPage.styles,
        stockPageStyles,
        changeStyles,
        css`
            tbody tr { cursor: pointer; }
            tbody tr.off td { opacity: 0.45; }
            .ptag {
                ${mutedBadge}
                margin-inline-start: var(--space-2);
                vertical-align: middle;
            }
            .pimg, .pimg-ph {
                ${thumbnail(28)}
                background: var(--bg-tertiary);
            }
            .pimg { display: block; }
            .pimg-ph {
                display: flex; align-items: center; justify-content: center;
                color: var(--text-tertiary);
            }
            platform-empty-state { margin-top: var(--space-8); }
        `,
    ];

    constructor() {
        super();
        this._products = this.useResource('stock/products', { autoload: true });
    }

    private _openCreate(): void {
        this.openModal(PlatformCatalogProductPicker, {
            suggestOpName: 'stock/catalog_products_suggest',
            onPick: (item: CatalogProductPick) => {
                this.openModal(StockProductModal, {
                    product: null,
                    attachProduct: item,
                    onSaved: () => this._products.load(),
                });
            },
            onCreateNew: (initialName: string) => {
                this.openModal(StockProductModal, {
                    product: null,
                    initialName,
                    onSaved: () => this._products.load(),
                });
            },
        });
    }

    private _openEdit(row: unknown): void {
        if (!isPlainRecord(row) || typeof row.product_id !== 'string') return;
        this.openModal(StockProductModal, {
            product: row as unknown as StockProductView,
            onSaved: () => this._products.load(),
        });
    }

    private _productImage(row: unknown) {
        const fileId = isPlainRecord(row) && Array.isArray(row.image_file_ids)
            ? row.image_file_ids[0] : null;
        return typeof fileId === 'string' && fileId !== ''
            ? html`<img class="pimg" src=${buildPlatformFileDownloadUrl(fileId)} alt="">`
            : html`<div class="pimg-ph"><platform-icon name="package" size="14"></platform-icon></div>`;
    }

    private readonly changes = new ChangedEntries(this);
    private readonly company = this.select(s => s.auth.activeCompanyId);

    override updated() {
        this.changes.revealOnce(id => this.renderRoot.querySelector<HTMLElement>(`tr[data-product-id="${CSS.escape(id)}"]`));
    }

    override render() {
        this.changes.observeList(String(this.company.value), this._products.state, 'product_id',
            ['name', 'sku', 'barcodes', 'valuation_method', 'standard_price', 'tracking', 'is_archived', 'is_active']);
        const items = this._products.items;
        return html`
            <div class="wrap">
                <page-header title=${this.t('products.title')}>
                    <platform-button slot="actions" icon="plus"
                        aria-label=${this.t('products.create')}
                        variant="primary" @click=${this._openCreate}></platform-button>
                </page-header>
                ${this._products.loading
                    ? html`<platform-empty-state loading></platform-empty-state>`
                    : items.length === 0
                    ? html`<platform-empty-state icon="tag" title=${this.t('products.empty')}></platform-empty-state>`
                    : html`
                        <div class="records-table-scroll"><table class="records-table">
                            <thead><tr>
                                <th></th>
                                <th>${this.t('fields.sku')}</th>
                                <th>${this.t('fields.name')}</th>
                                <th>${this.t('fields.barcodes')}</th>
                                <th>${this.t('fields.valuation_method')}</th>
                                <th class="num">${this.t('fields.standard_price')}</th>
                                <th>${this.t('fields.tracking')}</th>
                            </tr></thead>
                            <tbody>
                                ${items.map((row) => html`
                                    <tr ?data-remote-change=${this.changes.has(String(row.product_id))} class=${row.is_archived || row.is_active === false ? 'off' : ''}
                                        data-product-id=${isPlainRecord(row) ? String(row.product_id ?? '') : ''}
                                        @click=${() => this._openEdit(row)}>
                                        <td class="record-controls">${this._productImage(row)}</td>
                                        <td data-label=${this.t('fields.sku')}>${row.sku}</td>
                                        <td data-label=${this.t('fields.name')}>${row.name}${row.is_archived
                                            ? html`<span class="ptag"><platform-icon name="box" size="11"></platform-icon>${this.t('products.archived')}</span>`
                                            : nothing}${row.is_active === false
                                            ? html`<span class="ptag">${this.t('products.inactive')}</span>`
                                            : nothing}</td>
                                        <td data-label=${this.t('fields.barcodes')}>${Array.isArray(row.barcodes) ? (row.barcodes as string[]).join(', ') : ''}</td>
                                        <td data-label=${this.t('fields.valuation_method')}>${this.t(`product_options.${row.valuation_method}`)}</td>
                                        <td class="num" data-label=${this.t('fields.standard_price')}>${row.standard_price}</td>
                                        <td data-label=${this.t('fields.tracking')}>${this.t(`product_options.${row.tracking}`)}</td>
                                    </tr>
                                `)}
                            </tbody>
                        </table></div>
                    `}
            </div>
        `;
    }
}

customElements.define('stock-products-page', StockProductsPage);
