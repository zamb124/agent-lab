/**
 * Карточка «что я отсканировал» (`stock/tsd_entity` bottom sheet).
 *
 * Скан любой метки на рабочем столе открывает лист: товар — фото,
 * название, штрихкоды и остатки по ячейкам (грузятся асинхронно);
 * ячейка/контейнер — содержимое; накладная — вход в исполнение;
 * техника — привязка ресурса к оператору. Действия листа запускают
 * скан-сессии (`count` без документа, `scan/open` по документу).
 */

import { html, css } from 'lit';
import type { PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformBottomSheet } from '@platform/lib/components/layout/platform-bottom-sheet.js';
import { registerBottomSheetKind } from '@platform/lib/utils/bottom-sheet-registry.js';
import { buildPlatformFileDownloadUrl } from '@platform/lib/utils/platform-files-url.js';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type {
    ScanResolution,
    StockLocation,
    StockLot,
    StockProductView,
    StockQuant,
    StockResource,
    StockScanOpenResponse,
    StockTransferDetail,
} from '@platform/lib/events/wire/stock.gen.js';
import type { StockTsdContextState, StockTsdSessionState } from '../../events/resources/stock-tsd.resource.js';
import { tsdFormatQty, tsdVirtualLocationKey } from './tsd-format.js';
import { tsdOpRetry, tsdScanTransition } from './scan/tsd-scan-lock.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-spinner.js';

export class StockTsdEntitySheet extends PlatformBottomSheet {
    static i18nNamespace = 'stock_tsd';
    static bottomSheetKind = 'stock.tsd_entity';

    static override properties: PropertyDeclarations = {
        ...PlatformBottomSheet.properties,
        _product: { state: true },
        _location: { state: true },
        _transfer: { state: true },
        _resource: { state: true },
        _containerQuants: { state: true },
        _lot: { state: true },
        _failed: { state: true },
    };

    declare private _product: StockProductView | null;
    declare private _location: StockLocation | null;
    declare private _transfer: StockTransferDetail | null;
    declare private _resource: StockResource | null;
    declare private _containerQuants: StockQuant[];
    declare private _lot: StockLot | null;
    declare private _failed: boolean;

    private _contextSel: SelectController<StockTsdContextState>;
    private _sessionSel: SelectController<StockTsdSessionState>;
    private _loadedKey = '';
    private _quants: ControllerFor<'stock/quants'>;
    private _products: ControllerFor<'stock/products'>;
    private _locations: ControllerFor<'stock/locations'>;
    private _productItem: ControllerFor<'stock/product_item'>;
    private _locationItem: ControllerFor<'stock/location_item'>;
    private _containerItem: ControllerFor<'stock/container_item'>;
    private _transferItem: ControllerFor<'stock/transfer_item'>;
    private _resourceLogin: ControllerFor<'stock/resource_login'>;
    private _scanOpen: ControllerFor<'stock/scan_open'>;
    private _lotsList: ControllerFor<'stock/lots_list'>;
    private _transferReturn: ControllerFor<'stock/transfer_return'>;
    private _session: ControllerFor<'stock/tsd_session'>;
    private _context: ControllerFor<'stock/tsd_context'>;

    static override styles = [
        PlatformBottomSheet.styles,
        css`
            /* Терминалу нужна глухая панель: подложка рабочего стола не
               должна мерцать сквозь лист на ходу одной рукой. */
            .panel { background: var(--bg-surface); }
            .entity {
                display: flex;
                flex-direction: column;
                gap: var(--space-4);
                padding-bottom: var(--space-2);
            }
            .head {
                display: flex;
                align-items: center;
                gap: var(--space-4);
            }
            .photo {
                width: 84px;
                height: 84px;
                border-radius: var(--radius-xl);
                background: var(--bg-secondary);
                object-fit: cover;
                flex-shrink: 0;
            }
            .photo-placeholder {
                display: flex;
                align-items: center;
                justify-content: center;
                width: 84px;
                height: 84px;
                border-radius: var(--radius-xl);
                background: var(--bg-secondary);
                color: var(--text-tertiary);
                flex-shrink: 0;
            }
            .head-body {
                display: flex;
                flex-direction: column;
                gap: var(--space-1);
                min-width: 0;
            }
            .kind {
                font-size: var(--text-xs);
                font-weight: var(--font-semibold);
                text-transform: uppercase;
                letter-spacing: var(--tracking-wide);
                color: var(--text-tertiary);
            }
            .name {
                font-size: var(--text-xl);
                font-weight: var(--font-bold);
                color: var(--text-primary);
                word-break: break-word;
            }
            .code {
                font-size: var(--text-sm);
                color: var(--text-secondary);
                font-variant-numeric: tabular-nums;
            }
            .section-title {
                font-size: var(--text-sm);
                font-weight: var(--font-semibold);
                color: var(--text-secondary);
                text-transform: uppercase;
                letter-spacing: var(--tracking-wide);
            }
            .quant-list {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
            }
            .lot-card {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                padding: var(--space-3) var(--space-4);
                border-radius: var(--radius-lg);
                background: var(--bg-secondary);
            }
            .lot-row {
                display: flex;
                align-items: baseline;
                justify-content: space-between;
                gap: var(--space-3);
            }
            .lot-label {
                font-size: var(--text-sm);
                color: var(--text-secondary);
            }
            .lot-value {
                font-size: var(--text-base);
                font-weight: var(--font-semibold);
                color: var(--text-primary);
            }
            .lot-expired { color: var(--danger, #f87171); }
            .quant-row {
                display: flex;
                align-items: center;
                gap: var(--space-3);
                padding: var(--space-3) var(--space-4);
                border: 1px solid var(--border-default);
                border-radius: var(--radius-xl);
                background: var(--bg-surface);
            }
            .quant-loc {
                flex: 1;
                min-width: 0;
                font-weight: var(--font-medium);
                color: var(--text-primary);
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }
            .quant-qty {
                font-weight: var(--font-bold);
                color: var(--text-primary);
                font-variant-numeric: tabular-nums;
            }
            .quant-res {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
            }
            .skeleton {
                height: 52px;
                border-radius: var(--radius-xl);
                background: linear-gradient(90deg, var(--bg-secondary) 25%, var(--bg-surface) 50%, var(--bg-secondary) 75%);
                background-size: 200% 100%;
                animation: tsd-shimmer 1.4s ease-in-out infinite;
            }
            .name-shimmer {
                display: inline-block;
                width: 140px;
                height: 14px;
                border-radius: var(--radius-md);
                background: linear-gradient(90deg, var(--bg-secondary) 25%, var(--bg-surface) 50%, var(--bg-secondary) 75%);
                background-size: 200% 100%;
                animation: tsd-shimmer 1.4s ease-in-out infinite;
                vertical-align: middle;
            }
            @keyframes tsd-shimmer {
                from { background-position: 200% 0; }
                to { background-position: -200% 0; }
            }
            .actions {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
            }
            .action {
                display: flex;
                align-items: center;
                justify-content: center;
                gap: var(--space-3);
                min-height: var(--tsd-touch-lg);
                border: none;
                border-radius: var(--radius-2xl);
                background: var(--accent);
                color: var(--text-inverse);
                font-size: var(--tsd-text-body);
                font-weight: var(--font-bold);
                cursor: pointer;
                -webkit-tap-highlight-color: transparent;
            }
            .action.secondary {
                border: 1px solid var(--border-default);
                background: var(--bg-surface);
                color: var(--text-primary);
            }
            .action:disabled { opacity: 0.6; }
            .empty {
                padding: var(--space-4);
                text-align: center;
                color: var(--text-secondary);
                font-size: var(--text-sm);
            }
        `,
    ];

    constructor() {
        super();
        this._contextSel = this.select((s) => s.stockTsdContext as StockTsdContextState);
        this._sessionSel = this.select((s) => s.stockTsdSession as StockTsdSessionState);
        this._quants = this.useResource('stock/quants');
        this._products = this.useResource('stock/products');
        this._locations = this.useResource('stock/locations');
        this._productItem = this.useOp('stock/product_item');
        this._locationItem = this.useOp('stock/location_item');
        this._containerItem = this.useOp('stock/container_item');
        this._transferItem = this.useOp('stock/transfer_item');
        this._resourceLogin = this.useOp('stock/resource_login');
        this._scanOpen = this.useOp('stock/scan_open');
        this._lotsList = this.useOp('stock/lots_list');
        this._transferReturn = this.useOp('stock/transfer_return');
        this._session = this.useSlice('stock/tsd_session');
        this._context = this.useSlice('stock/tsd_context');
        this._product = null;
        this._location = null;
        this._transfer = null;
        this._resource = null;
        this._containerQuants = [];
        this._failed = false;
    }

    // Лист — проекция `stock/tsd_session.resolution`: повторный скан
    // на рабочем столе подменяет карточку по месту, нового листа в
    // стеке не появляется.
    private get _res(): ScanResolution | null {
        return this._sessionSel.value.resolution;
    }

    private get _barcode(): string {
        return this._sessionSel.value.last_barcode;
    }

    private get _entityKind(): string {
        return this._res?.entity_kind ?? 'unknown';
    }

    private get _entityId(): string {
        return this._res?.entity_id ?? '';
    }

    private get _productId(): string {
        return this._res?.product_id ?? '';
    }

    private get _serial(): string {
        return this._res?.serial ?? '';
    }

    private get _quantity(): number | string | null {
        return this._res?.quantity ?? null;
    }

    override updated(changed: PropertyValues): void {
        const res = this._res;
        const entityId = res?.entity_id;
        const key = typeof entityId === 'string' && entityId !== ''
            ? `${res?.entity_kind ?? 'unknown'}:${entityId}` : '';
        if (key === this._loadedKey) return;
        this._loadedKey = key;
        if (key !== '') void this._load();
    }

    private async _load(): Promise<void> {
        this._product = null;
        this._location = null;
        this._transfer = null;
        this._resource = null;
        this._containerQuants = [];
        this._lot = null;
        this._failed = false;
        const kind = this._entityKind;
        try {
            if (kind === 'product' || kind === 'packaging' || kind === 'lot') {
                const productId = this._productId !== '' ? this._productId : this._entityId;
                const product = await this._productItem.run({ product_id: productId });
                this._product = product;
                const warehouseId = this._contextSel.value.warehouse_id;
                // Остатки только этого склада: оператору с терминала
                // чужие склады — шум и лишние строки на экране.
                this._loadQuants(
                    warehouseId === ''
                        ? { product_id: productId }
                        : { product_id: productId, warehouse_id: warehouseId },
                );
                if (warehouseId !== '') this._locations.load({ warehouse_id: warehouseId, include_virtual: true });
                if (kind === 'lot') void this._loadLot(productId);
            } else if (kind === 'location') {
                this._location = await this._locationItem.run({ location_id: this._entityId });
                this._loadQuants({ location_id: this._entityId });
                this._products.load({ limit: 500 });
            } else if (kind === 'container') {
                const contents = await this._containerItem.run({ container_id: this._entityId });
                this._location = contents === null ? null : contents.container;
                this._containerQuants = contents === null ? [] : contents.quants;
                this._products.load({ limit: 500 });
            } else if (kind === 'document') {
                this._transfer = await this._transferItem.run({ transfer_id: this._entityId });
            }
        } catch {
            this._failed = true;
        }
    }

    private _loadQuants(query: Record<string, unknown>): void {
        this._quants.load(query);
    }

    private async _loadLot(productId: string): Promise<void> {
        const result = await this._lotsList.run({ product_id: productId });
        const items = isPlainRecord(result) && Array.isArray(result.items) ? result.items : [];
        this._lot = (items.find((l) => isPlainRecord(l) && l.lot_id === this._entityId) ?? null) as StockLot | null;
    }

    private _renderLotCard(): TemplateResult | string {
        const lot = this._lot;
        if (this._entityKind !== 'lot') return '';
        if (lot === null) {
            return this._lotsList.busy
                ? html`<div class="lot-card"><div class="skeleton"></div></div>`
                : '';
        }
        const exp = typeof lot.expiration_at === 'string' && lot.expiration_at !== '' ? lot.expiration_at.slice(0, 10) : null;
        const expired = exp !== null && new Date(lot.expiration_at as string).getTime() < Date.now();
        return html`
            <div class="lot-card">
                <div class="lot-row">
                    <span class="lot-label">${this.t('entity.lot_name')}</span>
                    <span class="lot-value">${lot.name}</span>
                </div>
                ${exp !== null ? html`
                    <div class="lot-row">
                        <span class="lot-label">${this.t('entity.lot_expiration')}</span>
                        <span class="lot-value ${expired ? 'lot-expired' : ''}">${exp}${expired ? ` · ${this.t('entity.lot_expired')}` : ''}</span>
                    </div>
                ` : ''}
                ${typeof lot.best_before_at === 'string' && lot.best_before_at !== '' ? html`
                    <div class="lot-row">
                        <span class="lot-label">${this.t('entity.lot_best_before')}</span>
                        <span class="lot-value">${lot.best_before_at.slice(0, 10)}</span>
                    </div>
                ` : ''}
            </div>
        `;
    }

    private _locationName(locationId: string): string | null {
        if (this._location !== null && this._location.location_id === locationId) {
            return this._location.complete_name ?? this._location.name;
        }
        const row = this._locations.items.find((item) => item.location_id === locationId);
        if (row !== undefined) {
            const virtual = tsdVirtualLocationKey(row.usage, row.partner_role);
            return virtual !== null ? this.t(virtual) : (row.complete_name ?? row.name);
        }
        return this._locations.loading ? null : locationId;
    }

    private _productName(productId: string): string | null {
        if (this._product !== null && this._product.product_id === productId) {
            return this._product.name;
        }
        const row = this._products.items.find((item) => item.product_id === productId);
        if (row !== undefined) return row.name;
        return this._products.loading ? null : productId;
    }

    private _renderQuantRow(quant: StockQuant): TemplateResult {
        const qty = quant.quantity ?? 0;
        const reserved = quant.reserved_quantity ?? 0;
        const name = this._entityKind === 'product' || this._entityKind === 'packaging' || this._entityKind === 'lot'
            ? this._locationName(quant.location_id)
            : this._productName(quant.product_id);
        return html`
            <div class="quant-row">
                <span class="quant-loc">
                    ${name !== null ? name : html`<span class="name-shimmer"></span>`}
                </span>
                <span class="quant-res">${Number(reserved) > 0 ? this.t('entity.reserved', { qty: tsdFormatQty(reserved) }) : ''}</span>
                <span class="quant-qty">${tsdFormatQty(qty)}</span>
            </div>
        `;
    }

    private _renderQuants(): TemplateResult | string {
        if (!['product', 'packaging', 'lot', 'location', 'container'].includes(this._entityKind)) return '';
        const items = this._entityKind === 'container' ? this._containerQuants : this._quants.items.filter((q) => {
            if (this._entityKind === 'location' || this._entityKind === 'container') {
                return q.location_id === this._entityId;
            }
            const productId = this._productId !== '' ? this._productId : this._entityId;
            return q.product_id === productId;
        });
        return html`
            <div class="section-title">${this.t('entity.stock_title')}</div>
            ${this._quants.loading ? html`
                <div class="quant-list">
                    <div class="skeleton"></div>
                    <div class="skeleton"></div>
                </div>
            ` : items.length === 0 ? html`
                <div class="empty">${this.t('entity.stock_empty')}</div>
            ` : html`
                <div class="quant-list">
                    ${items.map((quant) => this._renderQuantRow(quant))}
                </div>
            `}
        `;
    }

    private _startFlow(context: Record<string, unknown>): void {
        this._session.stepApplied({
            context,
            resolution: null,
            barcode: '',
            error: null,
            hint: '',
            expected: null,
        });
        this._requestClose();
    }

    private _scannedProduct(): Record<string, unknown> {
        // Слоты уже отсканированной сущности: машина пропускает
        // шаги с заполненными слотами — товар, партию и серийник
        // повторно сканировать не нужно.
        const productId = this._productId !== '' ? this._productId : this._entityId;
        return {
            product_id: productId,
            lot_id: this._entityKind === 'lot' ? this._entityId : null,
            serial: this._serial !== '' ? this._serial : null,
            quantity: this._quantity,
        };
    }

    private _startCount(): void {
        const hasSource = this._entityKind === 'location' || this._entityKind === 'container';
        // Пересчёт всегда спрашивает факт у оператора: количество с
        // этикетки («на коробе написано 24») пропустило бы шаг ввода
        // и записало бы надпись как физический остаток. Серийник —
        // исключение: сам скан SN и есть «единица на месте».
        const scanned = { ...this._scannedProduct() };
        if (this._serial === '') scanned['quantity'] = null;
        this._startFlow(hasSource
            ? { flow: 'count', step: 'product', source_id: this._entityId }
            : { flow: 'count', step: 'location', ...scanned });
    }

    private _startMove(): void {
        if (this._entityKind === 'location' || this._entityKind === 'container') {
            this._startFlow({ flow: 'move', step: 'product', source_id: this._entityId });
            return;
        }
        this._startFlow({ flow: 'move', step: 'location', ...this._scannedProduct() });
    }

    private _startPutaway(): void {
        if (this._entityKind === 'location') {
            this._startFlow({ flow: 'putaway', step: 'product', source_id: this._entityId });
            return;
        }
        this._startFlow({ flow: 'putaway', step: 'location', ...this._scannedProduct() });
    }

    private _startContainerMove(): void {
        this._startFlow({ flow: 'container_move', step: 'dest', container_id: this._entityId });
    }

    private _startReceive(): void {
        this._startFlow({ flow: 'receive', step: 'dest', ...this._scannedProduct() });
    }

    private async _startReturn(): Promise<void> {
        // Возврат — факт, а не заявка: обратная накладная создаётся и
        // проводится одной полосой, исполнимых строк на ней нет.
        // Оператору остаётся подтверждение с номером документа.
        const created = await tsdOpRetry(() => this._transferReturn.run({
            transfer_id: this._entityId,
            move_quantities: null,
            idempotency_key: null,
        }));
        if (!isPlainRecord(created) || typeof created.transfer_id !== 'string') return;
        this._requestClose();
    }

    private async _openDocument(): Promise<void> {
        const warehouseId = this._contextSel.value.warehouse_id;
        // Открытие документа переписывает session — скан посреди open
        // обязан ждать (барьер), а таймаут повторяем: claim идемпотентен.
        const opened: StockScanOpenResponse | null = await tsdScanTransition(
            () => tsdOpRetry(() => this._scanOpen.run({
                warehouse_id: warehouseId,
                move_id: null,
                transfer_id: this._entityId,
            })),
        );
        if (opened === null) return;
        this._session.runOpened({
            context: opened.context,
            move_id: opened.move_id,
            expected: opened.expected ?? null,
        });
        this._requestClose();
    }

    private async _bindResource(): Promise<void> {
        const warehouseId = this._contextSel.value.warehouse_id;
        const resource = await tsdOpRetry(() => this._resourceLogin.run({
            warehouse_id: warehouseId,
            barcode: this._barcode,
            resource_id: null,
            idempotency_key: null,
        }));
        if (resource === null) return;
        this._resource = resource;
        this._context.setResource({ resource_id: resource.resource_id, resource_code: resource.code });
        this.toast('entity.resource_bound', { type: 'success', vars: { code: resource.code } });
        this._requestClose();
    }

    private _renderActions(): TemplateResult | string {
        const kind = this._entityKind;
        if (kind === 'document') {
            const done = this._transfer?.transfer.state === 'done';
            return html`
                <div class="actions">
                    <button class="action" ?disabled=${this._scanOpen.busy} @click=${() => void this._openDocument()}>
                        ${this._scanOpen.busy ? html`<platform-spinner size="s"></platform-spinner>` : html`<platform-icon name="play" size="20"></platform-icon>`}
                        ${this.t('entity.action_open_document')}
                    </button>
                    ${done ? html`
                        <button class="action secondary" data-action="return" ?disabled=${this._transferReturn.busy}
                            @click=${() => void this._startReturn()}>
                            ${this._transferReturn.busy ? html`<platform-spinner size="s"></platform-spinner>` : html`<platform-icon name="rotate-left" size="20"></platform-icon>`}
                            ${this.t('entity.action_return')}
                        </button>
                    ` : ''}
                </div>
            `;
        }
        if (kind === 'resource') {
            return html`
                <div class="actions">
                    <button class="action" ?disabled=${this._resourceLogin.busy} @click=${() => void this._bindResource()}>
                        ${this._resourceLogin.busy ? html`<platform-spinner size="s"></platform-spinner>` : html`<platform-icon name="link" size="20"></platform-icon>`}
                        ${this.t('entity.action_bind_resource')}
                    </button>
                </div>
            `;
        }
        if (['product', 'packaging', 'lot'].includes(kind)) {
            return html`
                <div class="actions">
                    <button class="action" data-action="move" @click=${() => this._startMove()}>
                        <platform-icon name="arrow-right" size="20"></platform-icon>
                        ${this.t('entity.action_move')}
                    </button>
                    <button class="action secondary" data-action="receive" @click=${() => this._startReceive()}>
                        <platform-icon name="download" size="20"></platform-icon>
                        ${this.t('entity.action_receive')}
                    </button>
                    <button class="action secondary" data-action="putaway" @click=${() => this._startPutaway()}>
                        <platform-icon name="box" size="20"></platform-icon>
                        ${this.t('entity.action_putaway')}
                    </button>
                    <button class="action secondary" data-action="count" @click=${() => this._startCount()}>
                        <platform-icon name="checklist" size="20"></platform-icon>
                        ${this.t('entity.action_count')}
                    </button>
                </div>
            `;
        }
        if (kind === 'location') {
            return html`
                <div class="actions">
                    <button class="action" data-action="move" @click=${() => this._startMove()}>
                        <platform-icon name="arrow-right" size="20"></platform-icon>
                        ${this.t('entity.action_move')}
                    </button>
                    <button class="action secondary" data-action="putaway" @click=${() => this._startPutaway()}>
                        <platform-icon name="box" size="20"></platform-icon>
                        ${this.t('entity.action_putaway')}
                    </button>
                    <button class="action secondary" data-action="count" @click=${() => this._startCount()}>
                        <platform-icon name="checklist" size="20"></platform-icon>
                        ${this.t('entity.action_count')}
                    </button>
                </div>
            `;
        }
        if (kind === 'container') {
            return html`
                <div class="actions">
                    <button class="action" data-action="container_move" @click=${() => this._startContainerMove()}>
                        <platform-icon name="arrow-right" size="20"></platform-icon>
                        ${this.t('entity.action_move')}
                    </button>
                    <button class="action secondary" data-action="count" @click=${() => this._startCount()}>
                        <platform-icon name="checklist" size="20"></platform-icon>
                        ${this.t('entity.action_count')}
                    </button>
                </div>
            `;
        }
        return '';
    }

    override renderBody(): TemplateResult {
        const kind = this._entityKind;
        const product = this._product;
        const photoId = product !== null && product.image_file_ids.length > 0 ? (product.image_file_ids[0] ?? null) : null;
        const title = product !== null
            ? product.name
            : this._location !== null
              ? (this._location.complete_name ?? this._location.name)
              : this._transfer !== null
                ? this._transfer.transfer.name
                : this._resource !== null
                  ? this._resource.code
                  : this._barcode;
        const meta = product !== null
            ? (product.sku ?? this._barcode)
            : this._transfer !== null
              ? this.t('entity.document_meta', { lines: String(this._transfer.lines.length) })
              : this._barcode;
        return html`
            <div class="entity">
                <div class="head">
                    ${photoId !== null
                        ? html`<img class="photo" src=${buildPlatformFileDownloadUrl(photoId)} alt="">`
                        : html`<div class="photo-placeholder"><platform-icon name=${this._kindIcon(kind)} size="34"></platform-icon></div>`}
                    <div class="head-body">
                        <span class="kind">${this.t(`entity.kind_${kind}`)}</span>
                        <span class="name">${title}</span>
                        <span class="code">${meta}</span>
                    </div>
                </div>
                ${this._failed ? html`<div class="empty">${this.t('entity.load_failed')}</div>` : ''}
                ${this._renderLotCard()}
                ${this._renderQuants()}
                ${this._renderActions()}
            </div>
        `;
    }

    private _kindIcon(kind: string): string {
        switch (kind) {
            case 'product': return 'package';
            case 'packaging': return 'box';
            case 'lot': return 'layers';
            case 'location': return 'pin';
            case 'container': return 'box';
            case 'document': return 'file-text';
            case 'resource': return 'truck';
            default: return 'qr-code';
        }
    }
}

customElements.define('stock-tsd-entity-sheet', StockTsdEntitySheet);
registerBottomSheetKind(StockTsdEntitySheet.bottomSheetKind, 'stock-tsd-entity-sheet');
