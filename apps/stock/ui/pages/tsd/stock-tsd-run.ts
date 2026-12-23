/**
 * Экран исполнения ТСД (`<stock-tsd-run>`).
 *
 * Подчинён `stock/tsd_session`: backend-машина `ScanContext` диктует шаг —
 * экран показывает ЧТО сканировать дальше, подсказку `expected` из первой
 * открытой строки документа, набранные слоты и строки. Количество вводится
 * клавиатурой (`scan/quantity`), коммит — одной атомарной проводкой.
 * Сам компонент не читает сканер: ввод живёт на рабочем столе и шаги
 * едут через `scan/step` (любой экран, любой скан → своё действие).
 */

import { randomUuid } from '@platform/lib/utils/uuid.js';
import { processIcon } from '../../styles/scanner.styles.js';
import { html, css } from 'lit';
import type { PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type {
    ScanContext,
    ScanLineDraft,
    ScanFlow,
    StockOperationCode,
    StockScanStepResponse,
    StockPutawaySuggestionItem,
} from '@platform/lib/events/wire/stock.gen.js';
import {
    TSD_OUTBOX_LIMIT,
    tsdOffline,
    tsdOutboxItem,
} from '../../events/resources/stock-tsd.resource.js';
import type {
    StockTsdContextState,
    StockTsdSessionState,
} from '../../events/resources/stock-tsd.resource.js';
import { formatPlatformError } from '@platform/lib/utils/platform-error-message.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { renderTsdQuantity, tsdQuantityStyles } from './tsd-quantity.js';
import { tsdOpRetry, tsdScanTransition, tsdTransportFailure, type TsdOperation } from './scan/tsd-scan-lock.js';
import {
    tsdFormatQty,
    tsdLocationName,
    tsdLocationShortName,
    tsdProductImageUrl,
    tsdProductName,
} from './tsd-format.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/fields/platform-field.js';

const ADHOC_OPERATION_CODE: Partial<Record<ScanFlow, StockOperationCode>> = {
    receive: 'incoming',
    pick: 'outgoing',
    pack: 'outgoing',
    ship: 'outgoing',
    move: 'internal',
    putaway: 'internal',
};

/** Коммиты scan_commit/scan_count_commit несут `expected` —
 *  следующую исполнимую строку документа; ad-hoc и перевозка тары
 *  документа не имеют и продолжения не дают. */
function _commitNextLineId(result: unknown): string | null {
    if (typeof result !== 'object' || result === null) return null;
    const expected = (result as { expected?: { move_line_id?: string | null } | null }).expected;
    return expected?.move_line_id ?? null;
}

export class StockTsdRun extends PlatformElement {
    static i18nNamespace = 'stock_tsd';

    private _session: ControllerFor<'stock/tsd_session'>;
    private _outbox: ControllerFor<'stock/tsd_outbox'>;
    private _sessionSel: SelectController<StockTsdSessionState>;
    private _contextSel: SelectController<StockTsdContextState>;
    // Справочники загружает рабочий стол при выборе склада.
    private _products: ControllerFor<'stock/products'>;
    private _locations: ControllerFor<'stock/locations'>;
    private _scanStep: ControllerFor<'stock/scan_step'>;
    private _quantity: ControllerFor<'stock/scan_quantity'>;
    private _lotOp: ControllerFor<'stock/scan_lot'>;
    private _scanOpen: ControllerFor<'stock/scan_open'>;
    private _commit: ControllerFor<'stock/scan_commit'>;
    private _countCommit: ControllerFor<'stock/scan_count_commit'>;
    private _adhocCommit: ControllerFor<'stock/scan_adhoc_commit'>;
    private _drag: { track: HTMLElement; id: number; start: number; range: number; context: ScanContext } | null = null;
    private _pending = false;
    private _failure: { context: ScanContext; message: string } | null = null;
    private _containerMove: ControllerFor<'stock/container_move'>;
    private _release: ControllerFor<'stock/move_lines_release'>;
    private _putawaySuggest: ControllerFor<'stock/putaway_suggest'>;
    private _suggestedFor = '';
    private _suggestItems: StockPutawaySuggestionItem[] = [];
    private _draftContext: ScanContext | null = null;
    private _qtyInput = '';
    private _lotName = '';
    private _lotExp = '';

    static override styles = [
        PlatformElement.styles,
        tsdQuantityStyles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                flex: 1;
                min-height: 0;
            }
            .run {
                display: flex;
                flex-direction: column;
                gap: var(--space-4);
                flex: 1;
            }
            .run-head {
                display: flex;
                align-items: center;
                gap: var(--space-3);
            }
            .run-icon { ${processIcon} }
            .run-head > div:nth-child(2), .slot, .expected-body {
                min-width: 0;
                overflow-wrap: anywhere;
            }
            .run-title {
                margin: 0;
                font-size: var(--text-xl);
                font-weight: var(--font-bold);
                color: var(--text-primary);
                line-height: var(--leading-tight);
            }
            .run-sub {
                margin: 0;
                font-size: var(--text-sm);
                color: var(--text-secondary);
            }
            .run-actions {
                display: flex;
                align-items: center;
                gap: var(--space-3);
                margin-left: auto;
                flex-shrink: 0;
            }
            .run-close, .line-del {
                flex: none;
                width: var(--tsd-touch-min);
                height: var(--tsd-touch-min);
                padding: 0;
                border-radius: 50%;
            }
            .run-close.problem {
                border-color: var(--tsd-warn);
                background: var(--tsd-warn-subtle);
                color: var(--tsd-warn);
            }
            .release-status {
                margin: 0;
                color: var(--text-secondary);
                font-size: var(--text-sm);
            }
            .release-error {
                display: flex;
                align-items: flex-start;
                gap: var(--space-2);
                padding: var(--space-2) var(--space-3);
                border-radius: var(--radius-lg);
                background: color-mix(in srgb, var(--error) 14%, transparent);
                color: var(--error);
                font-size: var(--text-sm);
                line-height: 1.35;
            }
            .expected {
                display: flex;
                align-items: center;
                gap: var(--space-3);
                padding: var(--space-4);
                border: 1px solid var(--tsd-info);
                border-radius: var(--radius-2xl);
                background: var(--tsd-info-subtle);
                font-size: var(--tsd-text-body);
                color: var(--text-primary);
            }
            .expected-icon { color: var(--tsd-info); flex-shrink: 0; }
            .expected-img {
                width: 56px;
                height: 56px;
                border-radius: var(--radius-lg);
                object-fit: cover;
                flex-shrink: 0;
                background: var(--bg-surface);
            }
            .line-img {
                width: 32px;
                height: 32px;
                border-radius: var(--radius-md);
                object-fit: cover;
                flex-shrink: 0;
                background: var(--bg-surface);
            }
            .expected-body {
                display: flex;
                flex-direction: column;
                gap: 2px;
                min-width: 0;
            }
            .expected-route {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                font-weight: var(--font-semibold);
                flex-wrap: wrap;
            }
            .expected-meta {
                font-size: var(--text-sm);
                color: var(--text-secondary);
            }
            .suggest {
                display: flex;
                align-items: center;
                gap: var(--space-3);
                flex-wrap: wrap;
                padding: var(--space-3) var(--space-4);
                border-radius: var(--radius-2xl);
                background: var(--bg-surface);
                border: 1px solid var(--border-default);
            }
            .suggest-title {
                font-size: var(--text-sm);
                color: var(--text-secondary);
                font-weight: var(--font-semibold);
            }
            .suggest-chip {
                display: inline-flex;
                align-items: center;
                gap: var(--space-1);
                padding: var(--space-2) var(--space-3);
                border-radius: var(--radius-full);
                background: var(--tsd-info-subtle);
                border: 1px solid var(--tsd-info);
                color: var(--text-primary);
                font-size: var(--tsd-text-body);
            }
            .suggest-name { font-weight: var(--font-bold); }
            .suggest-reason {
                font-size: var(--text-sm);
                color: var(--text-secondary);
            }
            .step-banner {
                display: flex;
                flex-direction: column;
                align-items: center;
                gap: var(--space-3);
                padding: var(--space-4);
                border: 2px dashed var(--accent);
                border-radius: var(--radius-2xl);
                background: var(--accent-subtle);
                text-align: center;
            }
            /* Review — компактная строка: крупный баннер нужен на шаге
               сканирования (цель на расстоянии руки), на подтверждении
               он вытеснял бы слайдер за нижнюю кромку экрана. */
            .step-banner.review {
                flex-direction: row;
                justify-content: flex-start;
                text-align: left;
                padding: var(--space-3) var(--space-4);
                border-style: solid;
                border-color: var(--tsd-ok);
                background: var(--tsd-ok-subtle);
            }
            .step-banner.review .step-icon { width: 44px; height: 44px; flex-shrink: 0; }
            .step-banner.review .step-title { font-size: var(--text-lg); }
            .step-banner.error { border-color: var(--tsd-error); background: var(--tsd-error-subtle); }
            .step-icon {
                display: flex;
                align-items: center;
                justify-content: center;
                width: 72px;
                height: 72px;
                border-radius: 50%;
                background: var(--accent);
                color: var(--text-on-accent);
            }
            .step-banner.review .step-icon { background: var(--tsd-ok); }
            .step-banner.error .step-icon { background: var(--tsd-error); }
            .step-title {
                margin: 0;
                font-size: var(--tsd-text-title);
                font-weight: var(--font-bold);
                color: var(--text-primary);
            }
            .step-hint {
                margin: 0;
                font-size: var(--tsd-text-body);
                color: var(--text-secondary);
            }
            .slots {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-2);
            }
            .slot {
                display: inline-flex;
                align-items: center;
                gap: var(--space-2);
                min-height: 40px;
                padding: 0 var(--space-3);
                border-radius: var(--radius-full);
                background: var(--tsd-ok-subtle);
                color: var(--tsd-ok);
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
            }
            .qty-panel {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                padding: var(--space-3);
                border: 1px solid var(--border-default);
                border-radius: var(--radius-2xl);
                background: var(--bg-surface);
            }
            .lot-panel { padding: var(--space-4); }
            .qty-panel .btn:not(.qty-btn) {
                border-radius: var(--radius-xl);
                min-height: var(--tsd-touch-min);
                white-space: normal;
                font-size: var(--tsd-text-body);
            }
            .numpad {
                display: grid;
                grid-template-columns: repeat(3, minmax(0, 1fr));
                gap: var(--space-2);
            }
            .numpad .btn:not(.ok) {
                font-size: var(--tsd-text-title);
                font-variant-numeric: tabular-nums;
                padding: 0;
            }
            .numpad .ok { grid-column: 1 / -1; }
            .run.quantity { gap: var(--space-2); }
            .run.quantity .step-banner {
                color: var(--text-primary);
                border: none;
                background: transparent;
                padding: 0;
                gap: var(--space-1);
            }
            .run.quantity .step-banner.error { color: var(--tsd-error); }
            .run.quantity .step-icon { display: none; }
            .run.quantity .step-title { font-size: var(--tsd-text-body); color: inherit; }
            .lot-title {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                font-size: var(--tsd-text-title);
                font-weight: var(--font-semibold);
                color: var(--text-primary);
            }
            .lines {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
            }
            .line-row {
                display: flex;
                align-items: center;
                gap: var(--space-3);
                padding: var(--space-3) var(--space-4);
                border: 1px solid var(--border-default);
                border-radius: var(--radius-xl);
                background: var(--bg-surface);
                font-size: var(--text-sm);
            }
            .line-product {
                flex: 1;
                min-width: 0;
                font-weight: var(--font-semibold);
                color: var(--text-primary);
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }
            .line-track {
                display: block;
                font-size: var(--text-xs);
                font-weight: var(--font-medium);
                color: var(--text-tertiary);
                font-variant-numeric: tabular-nums;
            }
            .line-route {
                display: flex;
                align-items: center;
                gap: var(--space-1);
                min-width: 0;
                max-width: 45%;
                flex-shrink: 1;
                color: var(--text-secondary);
            }
            .line-loc {
                min-width: 0;
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }
            .line-route platform-icon {
                flex-shrink: 0;
            }
            .line-qty {
                font-weight: var(--font-bold);
                color: var(--text-primary);
                font-variant-numeric: tabular-nums;
            }
            .line-del { border-radius: var(--radius-lg); }
            @media (max-width: 480px) {
                .line-row {
                    display: grid;
                    grid-template-columns: auto minmax(0, 1fr) auto var(--tsd-touch-min);
                    gap: var(--space-1) var(--space-2);
                    padding: var(--space-2);
                }
                .line-img { grid-area: 1 / 1 / 3; }
                .line-product { grid-area: 1 / 2; white-space: normal; overflow-wrap: anywhere; }
                .line-route { grid-area: 2 / 2 / 3 / 4; max-width: none; }
                .line-qty { grid-area: 1 / 3; }
                .line-del { grid-area: 1 / 4 / 3; }
            }
            /* Slide-to-commit: свайп бегунка вправо вместо тапа —
               защита от случайной проводки перчаткой на ходу. Док
               прибит к нижней кромке scrollport над bottom-nav: кнопка
               главного действия видна при любом скролле. */
            .commit-dock {
                position: sticky;
                bottom: var(--app-content-bottom-padding-mobile, 0px);
                margin-top: auto;
                padding-top: var(--space-2);
            }
            .commit-btn {
                position: relative;
                width: 100%;
                height: var(--tsd-touch-xl);
                border: none;
                border-radius: var(--radius-2xl);
                background: linear-gradient(
                    160deg,
                    var(--tsd-ok) 0%,
                    color-mix(in srgb, var(--tsd-ok) 68%, black) 100%
                );
                color: var(--text-inverse);
                cursor: pointer;
                overflow: hidden;
                box-shadow:
                    0 8px 24px color-mix(in srgb, var(--tsd-ok) 30%, transparent),
                    inset 0 1px 0 color-mix(in srgb, white 25%, transparent);
                touch-action: none;
                user-select: none;
            }
            .commit-btn:focus-visible {
                outline: var(--focus-outline);
            }
            .commit-btn.busy { opacity: var(--opacity-disabled); cursor: not-allowed; }
            .commit-fill {
                position: absolute;
                inset: 0;
                transform-origin: left;
                transform: scaleX(var(--slide-ratio, 0));
                background: color-mix(in srgb, white 18%, transparent);
            }
            .commit-hint {
                position: absolute;
                inset: 0;
                display: flex;
                align-items: center;
                justify-content: center;
                gap: var(--space-2);
                font-size: var(--tsd-text-title);
                font-weight: var(--font-bold);
                pointer-events: none;
                white-space: nowrap;
            }
            @media (max-width: 480px) {
                .commit-hint {
                    padding-left: var(--tsd-touch-xl);
                    padding-right: var(--space-2);
                    gap: var(--space-1);
                    font-size: var(--tsd-text-body);
                    white-space: normal;
                    overflow-wrap: anywhere;
                }
                .commit-hint platform-icon:nth-of-type(n+2) { display: none; }
            }
            .commit-hint platform-icon {
                opacity: var(--opacity-disabled);
                animation: commit-chev 1.5s ease-in-out infinite;
            }
            .commit-hint platform-icon:nth-of-type(2) { animation-delay: 0.15s; }
            .commit-hint platform-icon:nth-of-type(3) { animation-delay: 0.3s; }
            @keyframes commit-chev {
                0%, 100% { opacity: var(--opacity-disabled); }
                50% { opacity: 1; }
            }
            .commit-thumb {
                position: absolute;
                left: 8px;
                top: 8px;
                bottom: 8px;
                width: 76px;
                display: flex;
                align-items: center;
                justify-content: center;
                border-radius: var(--radius-xl);
                background: var(--text-inverse);
                color: var(--tsd-ok);
                box-shadow: 0 4px 14px color-mix(in srgb, black 28%, transparent);
                transform: translateX(var(--slide-offset, 0px));
            }
            .commit-thumb, .commit-fill {
                transition: var(--motion-transition-interactive);
            }
            .commit-btn.sliding .commit-thumb,
            .commit-btn.sliding .commit-fill { transition: none; }
            @media (forced-colors: active) {
                .commit-btn, .commit-thumb { border: 2px solid ButtonText; box-sizing: border-box; }
                .commit-btn.sliding .commit-thumb { border-color: Highlight; }
            }
            .commit-btn.sliding .commit-thumb { box-shadow: var(--platform-btn-edge-pressed); }
            @media (prefers-reduced-motion: reduce) {
                .commit-hint platform-icon { animation: none; opacity: var(--opacity-disabled); }
                .commit-thumb, .commit-fill { transition: none; }
            }
        `,
    ];

    constructor() {
        super();
        this._session = this.useSlice('stock/tsd_session');
        this._outbox = this.useSlice('stock/tsd_outbox');
        this._sessionSel = this.select((s) => s.stockTsdSession as StockTsdSessionState);
        this._contextSel = this.select((s) => s.stockTsdContext as StockTsdContextState);
        this._products = this.useResource('stock/products');
        this._locations = this.useResource('stock/locations');
        this._scanStep = this.useOp('stock/scan_step');
        this._quantity = this.useOp('stock/scan_quantity');
        this._lotOp = this.useOp('stock/scan_lot');
        this._scanOpen = this.useOp('stock/scan_open');
        this._commit = this.useOp('stock/scan_commit');
        this._countCommit = this.useOp('stock/scan_count_commit');
        this._adhocCommit = this.useOp('stock/scan_adhoc_commit');
        this._containerMove = this.useOp('stock/container_move');
        this._release = this.useOp('stock/move_lines_release');
        this._putawaySuggest = this.useOp('stock/putaway_suggest');
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.useDomEvent(window, 'blur', () => this._cancelSlide());
        this.useDomEvent(window, 'resize', () => this._cancelSlide());
    }

    override disconnectedCallback(): void {
        this._cancelSlide();
        super.disconnectedCallback();
    }

    private _productName(productId: string): string {
        return tsdProductName(this._products.items, productId);
    }

    private _productImageUrl(productId: string): string | null {
        return tsdProductImageUrl(this._products.items, productId);
    }

    private _locationName(locationId: string): string {
        return tsdLocationName(this._locations.items, locationId, (k) => this.t(k));
    }

    /** Короткое имя ячейки для маршрута строки: полный путь уже виден
     * в чипах-подсказках, в «источник → приёмник» важна различимость
     * концов («А010 → Б010»), а не префикс склада. */
    private _locationShortName(locationId: string): string {
        return tsdLocationShortName(this._locations.items, locationId, (k) => this.t(k));
    }

    private _slot(icon: string, text: string): TemplateResult {
        return html`<span class="slot"><platform-icon name=${icon} size="15"></platform-icon>${text}</span>`;
    }

    private _renderExpected(session: StockTsdSessionState): TemplateResult | string {
        const expected = session.expected;
        if (expected === null) return '';
        const parts: TemplateResult[] = [];
        if (expected.location_id !== null && expected.location_id !== undefined) {
            parts.push(html`<span>${this._locationName(expected.location_id)}</span>`);
        }
        if (expected.product_id !== null && expected.product_id !== undefined) {
            parts.push(html`<span>${this._productName(expected.product_id)}</span>`);
        }
        // Задание пересчёта имеет приёмником ту же ячейку — «BIN → BIN»
        // в подсказке не несёт смысла, показываем точку один раз.
        const dest = expected.location_dest_id !== null
            && expected.location_dest_id !== undefined
            && expected.location_dest_id !== expected.location_id
            ? this._locationName(expected.location_dest_id) : '';
        if (parts.length === 0 && dest === '') return '';
        const imgUrl = expected.product_id !== null && expected.product_id !== undefined
            ? this._productImageUrl(expected.product_id) : null;
        return html`
            <div class="expected">
                ${imgUrl !== null
                    ? html`<img class="expected-img" src=${imgUrl} alt="">`
                    : html`<platform-icon class="expected-icon" name="zap" size="22"></platform-icon>`}
                <div class="expected-body">
                    <div class="expected-route">
                        ${parts}
                        ${expected.quantity !== null && expected.quantity !== undefined
                            ? html`<span>×${tsdFormatQty(expected.quantity)}</span>` : ''}
                        ${dest !== '' ? html`<platform-icon name="arrow-right" size="16"></platform-icon><span>${dest}</span>` : ''}
                    </div>
                    ${session.context?.step === 'quantity' || session.context?.step === 'review' ? ''
                        : html`<div class="expected-meta">${this.t('run.expected_hint')}</div>`}
                </div>
            </div>
        `;
    }

    private _renderSlots(context: ScanContext): TemplateResult | string {
        const slots: TemplateResult[] = [];
        if (context.source_id !== null && context.source_id !== undefined) {
            slots.push(this._slot('pin', this._locationName(context.source_id)));
        }
        if (context.product_id !== null && context.product_id !== undefined && context.product_id !== this._sessionSel.value.expected?.product_id) {
            slots.push(this._slot('package', this._productName(context.product_id)));
        }
        const lotLabel = context.serial ?? context.lot_name ?? context.lot_id ?? null;
        if (lotLabel !== null) {
            slots.push(this._slot('tag', lotLabel));
        }
        if (context.quantity !== null && context.quantity !== undefined) {
            slots.push(this._slot('hash', `×${tsdFormatQty(context.quantity)}`));
        }
        if (context.dest_id !== null && context.dest_id !== undefined) {
            slots.push(this._slot('pin', `→ ${this._locationName(context.dest_id)}`));
        }
        if (context.container_id !== null && context.container_id !== undefined) {
            slots.push(this._slot('box', this._locationName(context.container_id)));
        }
        if (slots.length === 0) return '';
        return html`<div class="slots">${slots}</div>`;
    }

    private _validQty(context: ScanContext): boolean {
        const value = Number(this._qtyInput);
        return this._qtyInput !== '' && Number.isFinite(value)
            && (value > 0 || (value === 0 && context.flow === 'count'));
    }

    private async _applyDraft(
        session: StockTsdSessionState,
        op: TsdOperation<StockScanStepResponse>,
        fields: Record<string, unknown>,
    ): Promise<boolean> {
        const context = session.context;
        if (context?.step !== 'quantity') return false;
        const warehouseId = this._warehouseId();
        const response = await tsdOpRetry(op, {
            warehouse_id: warehouseId,
            context,
            move_id: session.move_id === '' ? null : session.move_id,
            ...fields,
        });
        if (!this._current(context, warehouseId)) return false;
        if (response === null) {
            this._failure = { context, message: this.t('run.input_failed') };
            return false;
        }
        this._session.stepApplied({
            context: response.context,
            resolution: null,
            barcode: '',
            error: response.error ?? null,
            hint: response.hint ?? '',
            expected: response.expected ?? null,
        });
        // При отказе сервер возвращает тот же шаг с новым объектом контекста.
        if (response.error != null) this._draftContext = this._sessionSel.value.context;
        return response.error == null;
    }

    private async _qtyConfirm(): Promise<void> {
        const session = this._sessionSel.value;
        if (!session.context || !this._validQty(session.context)) return;
        if (await this._applyDraft(session, this._quantity, { quantity: Number(this._qtyInput) })) {
            this._qtyInput = '';
        }
    }

    private _warehouseId(): string {
        const warehouseId = this._contextSel.value.warehouse_id;
        if (warehouseId === '') {
            throw new Error('stock-tsd-run: warehouse context required');
        }
        return warehouseId;
    }

    private _productTracking(productId: string | null | undefined): string {
        if (productId === null || productId === undefined) return 'none';
        const row = this._products.items.find(
            (r) => isPlainRecord(r) && r['product_id'] === productId
        );
        const tracking = isPlainRecord(row) ? row['tracking'] : null;
        return typeof tracking === 'string' ? tracking : 'none';
    }

    private _renderQuantity(session: StockTsdSessionState): TemplateResult | string {
        const context = session.context;
        if (context === null || context.step !== 'quantity') return '';
        const tracking = this._productTracking(context.product_id);
        const lotPending = (tracking === 'lot' || tracking === 'serial')
            && (context.lot_id === null || context.lot_id === undefined)
            && (context.lot_name === null || context.lot_name === undefined)
            && (context.serial === null || context.serial === undefined);
        if (lotPending) return this._renderLotPanel(session, tracking);
        const expectedQty = session.expected?.quantity;
        const busy = this._busy();
        return html`
            <div class="qty-panel">
                ${renderTsdQuantity(this, {
                    value: this._qtyInput,
                    label: this.t('run.step_quantity'),
                    disabled: busy,
                    min: 0,
                    maxLength: 12,
                    onChange: (input) => this._setQty(input),
                })}
                ${expectedQty != null ? html`
                    <button class="qty-fill btn accent-secondary" ?disabled=${busy}
                        @click=${() => this._setQty(tsdFormatQty(expectedQty))}>
                        <platform-icon name="zap" size="18"></platform-icon>
                        ${this.t('run.qty_fill', { qty: tsdFormatQty(expectedQty) })}
                    </button>
                ` : ''}
                <div class="numpad">
                    ${['7', '8', '9', '4', '5', '6', '1', '2', '3', '0', '.', '⌫'].map((key) => html`
                        <button class="btn secondary" ?disabled=${busy || (key === '.' && this._qtyInput.includes('.'))}
                            aria-label=${key === '⌫' ? this.t('run.qty_erase') : key}
                            @click=${() => this._qtyKey(key)}>${key}</button>
                    `)}
                    <button class="ok btn primary" ?disabled=${busy || !this._validQty(context)}
                        aria-busy=${String(this._quantity.busy)} @click=${() => this._transition(() => this._qtyConfirm())}>
                        ${this._quantity.busy ? html`<platform-spinner size="20"></platform-spinner>` : ''}
                        ${this.t('run.qty_ok')}
                    </button>
                </div>
            </div>
        `;
    }

    /** Партия/серийник с бумажной этикетки — когда кода на упаковке нет.
     * Минимум полей: номер + «годен до» для партии, один номер для
     * серийника; серийник сам вводит количество (одна штука). */
    private _renderLotPanel(session: StockTsdSessionState, tracking: string): TemplateResult {
        const isSerial = tracking === 'serial';
        return html`
            <div class="qty-panel lot-panel">
                <div class="lot-title">
                    <platform-icon name=${isSerial ? 'hash' : 'tag'} size="18"></platform-icon>
                    ${this.t(isSerial ? 'run.serial_title' : 'run.lot_title')}
                </div>
                <platform-field touch ?disabled=${this._busy()} class="lot-input" type="string" mode="edit"
                    .placeholder=${this.t(isSerial ? 'run.serial_placeholder' : 'run.lot_placeholder')}
                    .value=${this._lotName}
                    @change=${(e: CustomEvent) => { this._lotName = String(e.detail.value ?? ''); this.requestUpdate(); }}
                ></platform-field>
                ${isSerial ? '' : html`
                    <platform-field touch ?disabled=${this._busy()} class="lot-input lot-date" type="date" mode="edit"
                        .placeholder=${this.t('run.lot_expiry')}
                        .value=${this._lotExp}
                        @change=${(e: CustomEvent) => { this._lotExp = String(e.detail.value ?? ''); this.requestUpdate(); }}
                    ></platform-field>
                `}
                <button class="lot-ok btn primary" ?disabled=${this._busy() || this._lotName.trim() === ''}
                    @click=${() => this._lotConfirm(session, isSerial)}>
                    ${this._lotOp.busy ? html`<platform-spinner size="20"></platform-spinner>` : this.t('run.lot_ok')}
                </button>
            </div>
        `;
    }

    private _lotConfirm(session: StockTsdSessionState, isSerial: boolean): void {
        const name = this._lotName.trim();
        if (name === '') return;
        this._transition(async () => {
            const applied = await this._applyDraft(session, this._lotOp, {
                lot_name: isSerial ? null : name,
                serial: isSerial ? name : null,
                expiration_date: !isSerial && this._lotExp !== '' ? this._lotExp : null,
            });
            if (!applied) return;
            this._lotName = '';
            this._lotExp = '';
            if (isSerial) {
                this._qtyInput = '1';
                await this._qtyConfirm();
            }
        });
    }

    private _setQty(input: string): void {
        if (this._busy()) return;
        this._qtyInput = input;
        this._failure = null;
        this.requestUpdate();
    }

    private _qtyKey(key: string): void {
        if (key === '⌫') {
            this._setQty(this._qtyInput.slice(0, -1));
        } else if (this._qtyInput.length < 12 && !(key === '.' && this._qtyInput.includes('.'))) {
            this._setQty(this._qtyInput + key);
        }
    }

    private _renderLine(line: ScanLineDraft, index: number): TemplateResult {
        const productId = line.product_id ?? '';
        const serial = line.serial ?? '';
        const track = serial !== '' ? serial : (line.lot_name ?? '');
        const source = line.location_id !== null && line.location_id !== undefined
            ? this._locationShortName(line.location_id) : '';
        const dest = line.location_dest_id !== null && line.location_dest_id !== undefined
            ? this._locationShortName(line.location_dest_id) : '';
        const imgUrl = productId !== '' ? this._productImageUrl(productId) : null;
        return html`
            <div class="line-row">
                ${imgUrl !== null ? html`<img class="line-img" src=${imgUrl} alt="">` : ''}
                <span class="line-product">
                    ${this._productName(productId)}
                    ${track !== '' ? html`<span class="line-track">${track}</span>` : ''}
                </span>
                <span class="line-route">
                    ${source !== '' ? html`<span class="line-loc">${source}</span>` : ''}
                    ${source !== '' && dest !== '' ? html`<platform-icon name="arrow-right" size="13"></platform-icon>` : ''}
                    ${dest !== '' ? html`<span class="line-loc">${dest}</span>` : ''}
                </span>
                <span class="line-qty">×${tsdFormatQty(line.quantity)}</span>
                <button class="line-del btn ghost-danger" ?disabled=${this._busy()}
                    @click=${() => { if (!this._busy()) this._session.lineRemoved({ index }); }}
                    aria-label=${this.t('run.line_remove')}>
                    <platform-icon name="trash" size="17"></platform-icon>
                </button>
            </div>
        `;
    }

    protected override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        const context = this._sessionSel.value.context;
        if (this._draftContext !== context) {
            this._draftContext = context;
            this._qtyInput = '';
            this._lotName = '';
            this._lotExp = '';
            this._failure = null;
        }
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        if (this._drag !== null && (this._drag.context !== this._sessionSel.value.context || this._busy())) {
            this._cancelSlide();
        }
        const context = this._sessionSel.value.context;
        const wantsHint = context !== null
            && context.step === 'dest'
            && (context.flow === 'receive' || context.flow === 'putaway')
            && context.product_id !== null
            && context.product_id !== undefined;
        const key = wantsHint && context !== null ? `${context.flow}:${context.product_id}` : '';
        if (key === this._suggestedFor) return;
        this._suggestedFor = key;
        if (key === '' || context === null || context.product_id === null || context.product_id === undefined) {
            this._suggestItems = [];
            return;
        }
        // Чтение подсказки — идемпотентно, таймаут повторяем прозрачно.
        void tsdOpRetry(this._putawaySuggest, {
            warehouse_id: this._warehouseId(),
            product_id: context.product_id,
            product_qty: null,
            location_dest_id: null,
            limit: 3,
        }).then((response) => {
            this._suggestItems = (response?.items ?? []).filter((item) => item.allowed);
            this.requestUpdate();
        });
    }

    private _renderPutawayHint(context: ScanContext): TemplateResult | string {
        if (context.step !== 'dest'
            || (context.flow !== 'receive' && context.flow !== 'putaway')) return '';
        if (this._putawaySuggest.busy) {
            return html`
                <div class="suggest">
                    <platform-spinner size="20"></platform-spinner>
                    <span class="suggest-title">${this.t('run.suggest_loading')}</span>
                </div>
            `;
        }
        const items = this._suggestItems;
        if (items.length === 0) return '';
        return html`
            <div class="suggest">
                <span class="suggest-title">${this.t('run.suggest_title')}</span>
                ${items.map((item) => html`
                    <div class="suggest-chip">
                        <platform-icon name="pin" size="15"></platform-icon>
                        <span class="suggest-name">${item.name}</span>
                        <span class="suggest-reason">${this.t(`run.suggest_reason_${item.reason_code}`)}</span>
                    </div>
                `)}
            </div>
        `;
    }

    /** Ключ идемпотентности коммита живёт в сессии и персистится:
     *  перезагрузка терминала после потерянного ответа переотправит
     *  коммит тем же ключом — полоса вернёт исходный исход, а не
     *  проведёт строку второй раз. */
    private _sessionKey(): string {
        const session = this._sessionSel.value;
        if (session.commit_key === '') {
            const key = randomUuid();
            this._session.commitKeyEnsured({ key });
            return key;
        }
        return session.commit_key;
    }

    private _commitPlan(
        session: StockTsdSessionState,
        context: ScanContext,
        warehouseId: string,
    ): { op: string; ctl: TsdOperation<unknown>; payload: Record<string, unknown> } | null {
        const key = this._sessionKey();
        if (context.flow === 'count') {
            return {
                op: 'stock/scan_count_commit',
                ctl: this._countCommit,
                payload: {
                    warehouse_id: warehouseId,
                    context,
                    move_id: session.move_id === '' ? null : session.move_id,
                    idempotency_key: key,
                },
            };
        }
        if (context.flow === 'container_move' && session.move_id === '') {
            // Ad-hoc перевозка без документа — физический rebind тары.
            // Doc-driven задача идёт через scan_commit: строка
            // kind=container документа закрывается фактом перевозки.
            const containerId = context.container_id;
            const destId = context.dest_id;
            if (containerId === null || containerId === undefined || destId === null || destId === undefined) return null;
            return {
                op: 'stock/container_move',
                ctl: this._containerMove,
                payload: { container_id: containerId, dest_location_id: destId, idempotency_key: key },
            };
        }
        if (session.move_id !== '') {
            return {
                op: 'stock/scan_commit',
                ctl: this._commit,
                payload: { move_id: session.move_id, context, idempotency_key: key },
            };
        }
        const operationCode = ADHOC_OPERATION_CODE[context.flow];
        if (operationCode === undefined) return null;
        return {
            op: 'stock/scan_adhoc_commit',
            ctl: this._adhocCommit,
            payload: {
                warehouse_id: warehouseId,
                operation_code: operationCode,
                context,
                idempotency_key: key,
            },
        };
    }

    private _commitRun(): void {
        const session = this._sessionSel.value;
        const context = session.context;
        if (context?.step !== 'review' || this._busy()) return;
        const warehouseId = this._warehouseId();
        const plan = this._commitPlan(session, context, warehouseId);
        if (plan === null) return;
        const enqueue = () => {
            if (this._outbox.value.items.length >= TSD_OUTBOX_LIMIT) {
                this._failure = { context, message: this.t('outbox.full') };
                this.requestUpdate();
                return;
            }
            this._outbox.enqueued(tsdOutboxItem(plan.op, plan.payload));
            this.toast('run.queued', { type: 'info' });
            this._session.sessionCleared(null);
        };
        // Мёртвая зона: леджер-команда встаёт в outbox — доставится
        // при возврате связи без дублей (ключ уже в payload).
        if (tsdOffline() || this._outbox.value.items.length > 0) {
            enqueue();
            return;
        }
        // Коммиты идемпотентны по idempotency_key — таймаут первой
        // попытки повторяем тем же ключом, двойной проводки не будет.
        this._transition(async () => {
            const result = await tsdOpRetry(plan.ctl, plan.payload);
            if (!this._current(context, warehouseId)) return;
            if (result !== null) {
                const nextLineId = _commitNextLineId(result);
                if (session.move_id !== '' && nextLineId !== null) {
                    await this._continueDoc(nextLineId, context, warehouseId);
                    return;
                }
                this._session.sessionCleared(null);
                this.toast('run.commit_done', { type: 'success' });
                return;
            }
            // Отказ при офлайне — в outbox с тем же ключом: доехавшая,
            // но потерянная первая попытка не даст двойной проводки.
            if (tsdOffline() && tsdTransportFailure(plan.ctl)) {
                enqueue();
                return;
            }
            this._failure = { context, message: this.t('run.commit_failed') };
        });
    }

    private _current(context: ScanContext, warehouseId: string): boolean {
        return this.isConnected && this._sessionSel.value.context === context
            && this._contextSel.value.warehouse_id === warehouseId;
    }

    /** Коммит по документу, у которого осталась работа: backend
     *  подсказал следующую исполнимую строку — переоткрываем сессию
     *  на ней (захват + контекст через канонический scan_open), не
     *  выбрасывая оператора в общую очередь между ячейками. */
    private async _continueDoc(moveLineId: string, context: ScanContext, warehouseId: string): Promise<void> {
        try {
            // Следующая строка документа может жить в другом move
            // (строки разворачиваются по продукту) — строка сама
            // определяет move, подсказанный id не нужен.
            const opened = await tsdOpRetry(this._scanOpen, {
                warehouse_id: warehouseId,
                move_id: null,
                transfer_id: null,
                move_line_id: moveLineId,
            });
            if (!this._current(context, warehouseId)) return;
            if (opened === null) throw new Error('stock/scan_open: empty response');
            this._session.runOpened({
                context: opened.context,
                move_id: opened.move_id,
                expected: opened.expected ?? null,
            });
        } catch {
            // Продолжение не открылось (строку перехватил коллега или
            // документ закрылся между коммитом и open) — честный выход
            // в очередь: захваченное backend на open-отказе отпускает.
            if (this._current(context, warehouseId)) this._session.sessionCleared(null);
        }
    }

    /** Выход возвращает захват в очередь. Сессия закрывается после
     *  ответа: отказ транспорта оставляет оператора в задании. */
    private async _exitRun(): Promise<void> {
        const session = this._sessionSel.value;
        if (session.context === null) return;
        const lineId = session.expected?.move_line_id;
        const warehouseId = this._contextSel.value.warehouse_id;
        if (session.move_id !== '' && lineId !== null && lineId !== undefined && warehouseId !== '') {
            const released = await tsdOpRetry(this._release, {
                warehouse_id: warehouseId,
                move_line_ids: [lineId],
                idempotency_key: null,
            });
            if (released === null) {
                if (this._releaseExitError() === null) {
                    throw new Error('stock-tsd-run: release failure message required');
                }
                return;
            }
        }
        if (this._current(session.context, warehouseId)) this._session.sessionCleared(null);
    }

    private _releaseExitError(): string | null {
        if (this._release.busy) return null;
        const message = this._release.error;
        if (message === null) return null;
        const request = this._release.state.lastRequest;
        if (request === null || !isPlainRecord(request.payload)) return null;
        const ids = request.payload.move_line_ids;
        if (!Array.isArray(ids)) return null;
        if (message.length === 0) {
            throw new Error('stock-tsd-run: release failure message required');
        }
        return message;
    }

    private _reportProblem(session: StockTsdSessionState): void {
        if (this._busy()) return;
        const expected = session.expected;
        if (expected === null) return;
        const moveLineId = expected.move_line_id;
        if (moveLineId === null || moveLineId === undefined) return;
        const maxQty = expected.quantity;
        this.openBottomSheet('stock.tsd_exception', {
            move_line_id: moveLineId,
            max_qty: maxQty === null || maxQty === undefined ? '1' : tsdFormatQty(maxQty),
        });
    }

    private _slideDown(e: PointerEvent): void {
        const context = this._sessionSel.value.context;
        if (!e.isPrimary || e.button !== 0 || this._busy() || this._drag || context?.step !== 'review') return;
        const track = e.currentTarget as HTMLElement;
        const thumb = track.querySelector<HTMLElement>('.commit-thumb');
        if (!thumb) return;
        const range = track.clientWidth - thumb.offsetWidth - 2 * thumb.offsetLeft;
        if (range <= 0) return;
        track.setPointerCapture(e.pointerId);
        this._drag = { track, id: e.pointerId, start: e.clientX, range, context };
        track.classList.add('sliding');
    }

    private _slideMove(e: PointerEvent): void {
        const drag = this._drag;
        if (drag === null || drag.id !== e.pointerId) return;
        const offset = Math.min(Math.max(0, e.clientX - drag.start), drag.range);
        const ratio = offset / drag.range;
        drag.track.style.setProperty('--slide-offset', `${offset}px`);
        drag.track.style.setProperty('--slide-ratio', String(ratio));
        drag.track.setAttribute('aria-valuenow', String(Math.round(ratio * 100)));
    }

    private _cancelSlide(e?: PointerEvent): void {
        const drag = this._drag;
        if (drag === null || (e && e.pointerId !== drag.id)) return;
        this._drag = null;
        const { track, id } = drag;
        if (track.hasPointerCapture(id)) track.releasePointerCapture(id);
        track.classList.remove('sliding');
        track.style.removeProperty('--slide-offset');
        track.style.removeProperty('--slide-ratio');
        track.setAttribute('aria-valuenow', '0');
    }

    private _slideEnd(e: PointerEvent): void {
        const drag = this._drag;
        if (drag === null || drag.id !== e.pointerId) return;
        this._cancelSlide();
        // Только отпускание на той же строке. Последний move может отстать от up.
        const bounds = drag.track.getBoundingClientRect();
        if (e.clientX < bounds.left || e.clientX > bounds.right || e.clientY < bounds.top || e.clientY > bounds.bottom) return;
        if (e.clientX - drag.start >= drag.range * 0.8 && drag.context === this._sessionSel.value.context) {
            this._commitRun();
        }
    }

    private _slideKey(e: KeyboardEvent): void {
        if (e.key === 'Escape') this._cancelSlide();
        if (e.key !== 'Enter' && e.key !== ' ') return;
        e.preventDefault();
        if (e.repeat || e.isComposing || this._drag || e.altKey || e.metaKey || e.ctrlKey) return;
        this._commitRun();
    }

    private _busy(): boolean {
        return this._pending || this._scanStep.busy || this._release.busy || this._scanOpen.busy || this._quantity.busy
            || this._lotOp.busy || this._commit.busy || this._countCommit.busy
            || this._adhocCommit.busy || this._containerMove.busy;
    }

    /** Один переход включает и применение ответа, и открытие следующей строки. */
    private _transition(work: () => Promise<void>): void {
        if (this._busy()) return;
        this._pending = true;
        this._failure = null;
        this._cancelSlide();
        this.requestUpdate();
        void tsdScanTransition(async () => {
            try {
                await work();
            } finally {
                this._pending = false;
                this.requestUpdate();
            }
        });
    }

    private _renderReview(session: StockTsdSessionState): TemplateResult | string {
        const context = session.context;
        if (context === null || context.step !== 'review') return '';
        const lines = context.lines ?? [];
        const busy = this._busy();
        return html`
            ${lines.length === 0 ? '' : html`
                <div class="lines">
                    ${lines.map((line, index) => this._renderLine(line, index))}
                </div>
            `}
            <div class="commit-dock">
                <div class="commit-btn ${busy ? 'busy' : ''}"
                role="slider" tabindex="${busy ? -1 : 0}"
                aria-label=${this.t('run.commit_slide')}
                aria-valuemin="0" aria-valuemax="100"
                aria-valuenow="0" aria-disabled=${String(busy)} aria-busy=${String(busy)}
                @pointerdown=${this._slideDown}
                @pointermove=${this._slideMove}
                @pointerup=${this._slideEnd}
                @pointercancel=${this._cancelSlide}
                @lostpointercapture=${this._cancelSlide}
                @keydown=${this._slideKey}>
                <div class="commit-fill"></div>
                <div class="commit-hint">
                    ${busy
                        ? html`<span>${this.t('run.commit_plain')}</span>`
                        : html`<platform-icon name="arrow-right" size="22"></platform-icon>
                               <platform-icon name="arrow-right" size="22"></platform-icon>
                               <platform-icon name="arrow-right" size="22"></platform-icon>
                               <span>${this.t('run.commit_slide')}${lines.length > 0 ? html` · ${lines.length}` : ''}</span>`}
                </div>
                <div class="commit-thumb">
                    ${busy
                        ? html`<platform-spinner size="20"></platform-spinner>`
                        : html`<platform-icon name="arrow-right" size="30"></platform-icon>`}
                </div>
                </div>
            </div>
        `;
    }

    override render(): TemplateResult {
        const session = this._sessionSel.value;
        const context = session.context;
        if (context === null) return html``;
        const flow = String(context.flow);
        const step = String(context.step);
        const errored = session.outcome === 'error';
        const review = step === 'review';
        return html`
            <div class="run ${step === 'quantity' ? 'quantity' : ''}">
                <div class="run-head">
                    <div class="run-icon"><platform-icon name="qr-code" size="26"></platform-icon></div>
                    <div>
                        <h2 class="run-title">${this.t(`run.flow_${flow}`)}</h2>
                        <p class="run-sub">${this.t(`run.step_${step}`)}</p>
                    </div>
                    <div class="run-actions">
                        ${session.expected !== null && session.expected.move_line_id !== null && session.expected.move_line_id !== undefined && flow !== 'count'
                            ? html`
                                <button class="run-close problem btn secondary" data-action="report-problem" ?disabled=${this._busy()}
                                    @click=${() => this._reportProblem(session)}
                                    aria-label=${this.t('run.problem')}>
                                    <platform-icon name="alert-triangle" size="22"></platform-icon>
                                </button>
                            ` : ''}
                        <button class="run-close btn secondary" ?disabled=${this._busy()} @click=${() => this._transition(() => this._exitRun())}
                            aria-label=${this.t('run.exit')}
                            aria-busy=${this._release.busy ? 'true' : 'false'}>
                            ${this._release.busy
                                ? html`<platform-spinner size="20"></platform-spinner>`
                                : html`<platform-icon name="x" size="22"></platform-icon>`}
                        </button>
                    </div>
                </div>
                ${this._release.busy ? html`<p class="release-status">${this.t('run.release_pending')}</p>` : ''}
                ${this._releaseExitError() !== null
                    ? html`<div class="release-error" role="alert"><platform-icon name="alert-circle" size="16"></platform-icon><span>${this._releaseExitError()}</span></div>`
                    : ''}
                ${this._renderExpected(session)}
                <div class="step-banner ${review ? 'review' : ''} ${errored ? 'error' : ''}">
                    <div class="step-icon">
                        <platform-icon name=${review ? 'check' : 'qr-code'} size=${review ? '24' : '34'}></platform-icon>
                    </div>
                    <p class="step-title">${this.t(`run.banner_${step}`)}</p>
                    ${session.error !== null && session.error !== undefined
                        ? html`<p class="step-hint">${formatPlatformError(session.error)}</p>`
                        : session.hint !== '' ? html`<p class="step-hint">${session.hint}</p>` : ''}
                </div>
                ${this._renderSlots(context)}
                ${this._renderPutawayHint(context)}
                ${this._failure?.context === context
                    ? html`<div class="release-error" role="alert">${this._failure.message}</div>` : ''}
                ${this._renderQuantity(session)}
                ${this._renderReview(session)}
            </div>
        `;
    }
}

customElements.define('stock-tsd-run', StockTsdRun);
