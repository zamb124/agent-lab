/**
 * Лист «проблема по строке задания» (`stock/tsd_exception` bottom sheet).
 *
 * Оператор физически не может выполнить строку: товара нет на полке,
 * он битый или не тот. Лист спрашивает причину и недостачу — backend
 * (`move_lines/report_exception`) укорачивает строку, отпускает резерв
 * недостачи и ставит задание пересчёта ячейки. После репорта сессия
 * исполнения закрывается — следующую работу даст очередь.
 */

import { randomUuid } from '@platform/lib/utils/uuid.js';
import { renderFileInput } from '@platform/lib/components/file-input.js';
import { scannerHeading } from '../../styles/scanner.styles.js';
import { html, css } from 'lit';
import type { PropertyDeclarations, TemplateResult } from 'lit';
import { createRef } from 'lit/directives/ref.js';
import { PlatformBottomSheet } from '@platform/lib/components/layout/platform-bottom-sheet.js';
import { registerBottomSheetKind } from '@platform/lib/utils/bottom-sheet-registry.js';
import { buildFileCreateSpecJson } from '@platform/lib/utils/file-create-spec.js';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import {
    TSD_OUTBOX_LIMIT,
    tsdOffline,
    tsdOutboxItem,
} from '../../events/resources/stock-tsd.resource.js';
import type { StockTsdContextState } from '../../events/resources/stock-tsd.resource.js';
import { renderTsdQuantity, tsdQuantityStyles } from './tsd-quantity.js';
import { tsdOpRetry } from './scan/tsd-scan-lock.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-spinner.js';

const REASONS = ['not_on_shelf', 'damaged', 'wrong_item', 'other'] as const;
const MAX_PHOTOS = 8;

interface PhotoEntry {
    file: File;
    preview: string;
    file_id: string;
    uploading: boolean;
    failed: boolean;
}

export class StockTsdExceptionSheet extends PlatformBottomSheet {
    static i18nNamespace = 'stock_tsd';
    static bottomSheetKind = 'stock.tsd_exception';

    static override properties: PropertyDeclarations = {
        ...PlatformBottomSheet.properties,
        move_line_id: { type: String },
        max_qty: { type: String },
        _reason: { state: true },
        _qty: { state: true },
        _photos: { state: true },
    };

    declare move_line_id: string;
    declare max_qty: string;
    declare private _reason: string;
    declare private _qty: string;
    declare private _photos: PhotoEntry[];

    private _contextSel: SelectController<StockTsdContextState>;
    private _exception: ControllerFor<'stock/move_lines_exception'>;
    private _fileCreate: ControllerFor<'platform/file_create'>;
    private _session: ControllerFor<'stock/tsd_session'>;
    private _outbox: ControllerFor<'stock/tsd_outbox'>;
    private readonly _photoInput = createRef<HTMLInputElement>();

    static override styles = [
        PlatformBottomSheet.styles,
        tsdQuantityStyles,
        css`
            /* Глухая панель терминала — см. entity-sheet. */
            .panel { background: var(--bg-surface); }
            .exc {
                display: flex;
                flex-direction: column;
                gap: var(--space-4);
                padding-bottom: var(--space-2);
            }
            .exc-title {
                display: flex;
                align-items: center;
                gap: var(--space-3);
                font-size: var(--text-xl);
                font-weight: var(--font-bold);
                color: var(--text-primary);
            }
            .exc-icon {
                display: flex;
                align-items: center;
                justify-content: center;
                width: 52px;
                height: 52px;
                border-radius: var(--radius-xl);
                background: var(--tsd-error-subtle);
                color: var(--tsd-error);
                flex-shrink: 0;
            }
            .section-title { ${scannerHeading} }
            .reasons {
                display: grid;
                grid-template-columns: 1fr 1fr;
                gap: var(--space-3);
            }
            .reasons .reason {
                min-height: var(--tsd-touch-lg);
                padding: var(--space-3);
                border-radius: var(--radius-2xl);
                font-size: var(--tsd-text-body);
                white-space: normal;
            }
            .reason[aria-pressed="true"] {
                background: var(--tsd-error-subtle);
                color: var(--tsd-error);
                font-weight: var(--font-semibold);
            }
            .qty-max {
                text-align: center;
                font-size: var(--text-sm);
                color: var(--text-secondary);
            }
            .reasons .reason[aria-pressed="true"] {
                box-shadow: inset 0 0 0 2px var(--tsd-error);
            }
            .photos {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-3);
            }
            .photo-add {
                display: flex;
                flex-direction: column;
                align-items: center;
                justify-content: center;
                gap: var(--space-1);
                width: 84px;
                height: 84px;
                border: 1.5px dashed var(--border-strong, var(--border-default));
                border-radius: var(--radius-xl);
                background: var(--bg-surface);
                color: var(--text-secondary);
                font-size: var(--text-xs);
                font-weight: var(--font-medium);
                cursor: pointer;
            }
            .photo-thumb {
                position: relative;
                width: 84px;
                height: 84px;
                border-radius: var(--radius-xl);
                overflow: hidden;
                border: 1px solid var(--border-default);
                background: var(--bg-subtle, var(--bg-surface));
            }
            .photo-thumb img {
                width: 100%;
                height: 100%;
                object-fit: cover;
                display: block;
            }
            .photo-thumb.busy img,
            .photo-thumb.failed img { opacity: 0.35; }
            .photo-state {
                position: absolute;
                inset: 0;
                display: flex;
                align-items: center;
                justify-content: center;
                color: var(--tsd-error);
            }
            .photo-thumb.failed { width: calc(2 * var(--tsd-touch-min) + var(--space-2)); }
            .photo-thumb .btn {
                position: absolute;
                top: 50%;
                transform: translateY(-50%);
                min-height: var(--tsd-touch-min);
                width: var(--tsd-touch-min);
                padding: 0;
            }
            .photo-thumb .photo-state.btn { left: 0; bottom: auto; right: auto; }
            .photo-thumb .photo-remove { right: 0; }
            .exc .submit {
                min-height: var(--tsd-touch-xl);
                border-radius: var(--radius-2xl);
                font-size: var(--tsd-text-title);
                white-space: normal;
            }
        `,
    ];

    constructor() {
        super();
        this._contextSel = this.select((s) => s.stockTsdContext as StockTsdContextState);
        this._exception = this.useOp('stock/move_lines_exception');
        this._fileCreate = this.useOp('platform/file_create');
        this._session = this.useSlice('stock/tsd_session');
        this._outbox = this.useSlice('stock/tsd_outbox');
        this._reason = REASONS[0];
        this._qty = '1';
        this._photos = [];
        this._reportKey = randomUuid();
    }

    /** Стабильный ключ репорта: повтор после потерянного ответа не
     *  даст двойной недостачи — леджер-команды идемпотентны по ключу. */
    private _reportKey: string;

    private _max(): number {
        const max = Number(this.max_qty);
        return Number.isFinite(max) && max > 0 ? max : 999999;
    }

    private _shortage(): string {
        return String(Math.min(this._max(), Number(this._qty)));
    }

    private _photoSpec(): string {
        return buildFileCreateSpecJson({
            sourceKind: 'stock_entity',
            sourceRef: { entity_id: this.move_line_id, entity_type: 'move_line' },
        });
    }

    private _onPhotoPicked(event: Event): void {
        const input = event.target as HTMLInputElement;
        const files = Array.from(input.files ?? []);
        input.value = '';
        for (const file of files.slice(0, MAX_PHOTOS - this._photos.length)) {
            void this._uploadPhoto(file);
        }
    }

    private async _uploadPhoto(file: File): Promise<void> {
        const entry: PhotoEntry = {
            file,
            preview: URL.createObjectURL(file),
            file_id: '',
            uploading: true,
            failed: false,
        };
        this._photos = [...this._photos, entry];
        try {
            const uploaded = await this._fileCreate.run({ file, spec: this._photoSpec() });
            const fileId = uploaded !== null && typeof uploaded.file_id === 'string'
                ? uploaded.file_id
                : '';
            if (fileId === '') throw new Error('platform/file_create: file_id missing');
            this._photos = this._photos.map((item) =>
                item === entry ? { ...item, file_id: fileId, uploading: false } : item,
            );
        } catch {
            this._photos = this._photos.map((item) =>
                item === entry ? { ...item, uploading: false, failed: true } : item,
            );
        }
    }

    private _removePhoto(entry: PhotoEntry): void {
        URL.revokeObjectURL(entry.preview);
        this._photos = this._photos.filter((item) => item !== entry);
    }

    private _retryPhoto(entry: PhotoEntry): void {
        this._photos = this._photos.filter((item) => item !== entry);
        URL.revokeObjectURL(entry.preview);
        void this._uploadPhoto(entry.file);
    }

    private _submitDisabled(): boolean {
        return this._exception.busy || this._photos.some((photo) => photo.uploading || photo.failed);
    }

    private async _submit(): Promise<void> {
        if (this._submitDisabled()) return;
        const warehouseId = this._contextSel.value.warehouse_id;
        const fileIds = this._photos
            .map((photo) => photo.file_id)
            .filter((fileId) => fileId !== '');
        const payload = {
            warehouse_id: warehouseId,
            move_line_id: this.move_line_id,
            shortage: this._shortage(),
            reason: this._reason,
            file_ids: fileIds,
            idempotency_key: this._reportKey,
        };
        const queued = tsdOffline() || this._outbox.value.items.length > 0;
        if (queued) {
            if (this._outbox.value.items.length >= TSD_OUTBOX_LIMIT) {
                this.toast('outbox.full', { type: 'error' });
                return;
            }
            this._outbox.enqueued(tsdOutboxItem('stock/move_lines_exception', payload));
        } else if (await tsdOpRetry(this._exception, payload) === null) {
            return;
        }
        for (const photo of this._photos) URL.revokeObjectURL(photo.preview);
        this._session.sessionCleared(null);
        this.toast(queued ? 'exc.queued' : 'exc.reported', { type: queued ? 'info' : 'success' });
        this._requestClose();
    }

    override renderBody(): TemplateResult {
        return html`
            <div class="exc">
                <div class="exc-title">
                    <span class="exc-icon"><platform-icon name="alert-triangle" size="26"></platform-icon></span>
                    ${this.t('exc.title')}
                </div>
                <div class="section-title">${this.t('exc.reason_title')}</div>
                <div class="reasons">
                    ${REASONS.map((reason) => html`
                        <button
                            ?disabled=${this._exception.busy} aria-pressed=${String(this._reason === reason)}
                            class="reason btn secondary"
                            @click=${() => { this._reason = reason; }}
                        >${this.t(`exc.reason_${reason}`)}</button>
                    `)}
                </div>
                <div class="section-title">${this.t('exc.qty_title')}</div>
                ${renderTsdQuantity(this, {
                    value: this._shortage(),
                    label: this.t('exc.qty_title'),
                    disabled: this._exception.busy,
                    min: Math.min(1, this._max()),
                    max: this._max(),
                    onChange: (value) => { this._qty = value; },
                })}
                <div class="qty-max">${this.t('exc.qty_max', { qty: String(this._max()) })}</div>
                <div class="section-title">${this.t('exc.photos_title')}</div>
                <div class="photos">
                    ${this._photos.map(
                        (photo) => html`
                            <div class="photo-thumb ${photo.uploading ? 'busy' : ''} ${photo.failed ? 'failed' : ''}">
                                <img src=${photo.preview} alt="" />
                                ${photo.uploading
                                    ? html`<span class="photo-state"><platform-spinner size="20"></platform-spinner></span>`
                                    : ''}
                                ${photo.failed
                                    ? html`<button class="photo-state btn secondary" @click=${() => this._retryPhoto(photo)} aria-label=${this.t('exc.photo_retry')}>
                                        <platform-icon name="refresh" size="22"></platform-icon>
                                    </button>`
                                    : ''}
                                ${photo.uploading ? '' : html`<button class="photo-remove btn secondary" ?disabled=${this._exception.busy} @click=${() => this._removePhoto(photo)} aria-label=${this.t('exc.photo_remove')}>
                                        <platform-icon name="x" size="20"></platform-icon>
                                    </button>`}
                            </div>
                        `,
                    )}
                    ${this._photos.length < MAX_PHOTOS
                        ? html`
                            <button class="photo-add btn secondary" ?disabled=${this._exception.busy} @click=${() => this._photoInput.value?.click()}>
                                <platform-icon name="image" size="24"></platform-icon>
                                ${this.t('exc.photo_add')}
                            </button>
                        `
                        : ''}
                </div>
                ${renderFileInput({
                    accept: 'image/*',
                    capture: 'environment',
                    inputRef: this._photoInput,
                    multiple: true,
                    onChange: this._onPhotoPicked,
                })}
                <button class="submit btn danger" aria-busy=${String(this._exception.busy)}
                    ?disabled=${this._submitDisabled()} @click=${() => void this._submit()}>
                    ${this._exception.busy
                        ? html`<platform-spinner size="20"></platform-spinner>`
                        : html`<platform-icon name="alert-triangle" size="24"></platform-icon>`}
                    ${this.t('exc.submit')}
                </button>
            </div>
        `;
    }
}

customElements.define('stock-tsd-exception-sheet', StockTsdExceptionSheet);
registerBottomSheetKind(StockTsdExceptionSheet.bottomSheetKind, 'stock-tsd-exception-sheet');
