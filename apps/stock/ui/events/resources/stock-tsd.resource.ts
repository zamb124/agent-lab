/**
 * Фабрики ТСД-терминала склада (`/stock/tsd`).
 *
 * `stock/tsd_context` — клиентский контекст оператора: выбранный склад, к
 * которому адресуются очередь заданий и скан-сессии. Сетевого транспорта
 * нет — slice живёт в bus между экранами приложения.
 */

import { randomUuid } from '@platform/lib/utils/uuid.js';
import { isFreshUtcInstant, utcNow } from '@platform/lib/utils/instant.js';
import { createAsyncOp, createSlice } from '@platform/lib/events/index.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type {
    ScanContext,
    ScanResolution,
    StockLocation,
    StockMoveLineClaimResult,
    StockMoveLineExceptionResult,
    StockMoveLineNextResponse,
    StockOperatorPulseResponse,
    StockProductView,
    StockPutawaySuggestResponse,
    StockResource,
    StockResourceLogoutResult,
    StockScanCommitResponse,
    StockScanCountCommitResponse,
    StockScanExpected,
    StockScanOpenResponse,
    StockScanStepResponse,
    StockTransfer,
} from '@platform/lib/events/wire/stock.gen.js';

export interface StockOperatorLoginResult {
    user_id: string;
    company_id: string;
    display_name: string;
}

export const stockOperatorLoginOp = createAsyncOp<StockOperatorLoginResult>({
    name: 'stock/operator_login',
    silent: true,
    transport: 'http',
    restMirror: { method: 'POST', path: '/stock/api/auth/login/badge' },
    request: async ({ payload }) => {
        const { httpRequest } = await import('@platform/lib/events/http.js');
        return (await httpRequest({ method: 'POST', url: '/stock/api/auth/login/badge', body: payload })) as StockOperatorLoginResult;
    },
});

export const stockScanStepOp = createAsyncOp<StockScanStepResponse>({
    name: 'stock/scan_step',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 15_000,
    commandType: 'stock/scan/step_requested',
    restMirror: { method: 'POST', path: '/stock/api/v1/scan/step' },
});

export const stockScanQuantityOp = createAsyncOp<StockScanStepResponse>({
    name: 'stock/scan_quantity',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 15_000,
    commandType: 'stock/scan/quantity_requested',
    restMirror: { method: 'POST', path: '/stock/api/v1/scan/quantity' },
});

export const stockScanLotOp = createAsyncOp<StockScanStepResponse>({
    name: 'stock/scan_lot',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 15_000,
    commandType: 'stock/scan/lot_requested',
    restMirror: { method: 'POST', path: '/stock/api/v1/scan/lot' },
});

export const stockScanCommitOp = createAsyncOp<StockScanCommitResponse>({
    name: 'stock/scan_commit',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 15_000,
    commandType: 'stock/scan/commit_requested',
    restMirror: { method: 'POST', path: '/stock/api/v1/scan/commit' },
});

export const stockScanCountCommitOp = createAsyncOp<StockScanCountCommitResponse>({
    name: 'stock/scan_count_commit',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 15_000,
    commandType: 'stock/scan/count_commit_requested',
    restMirror: { method: 'POST', path: '/stock/api/v1/scan/count-commit' },
});

export const stockScanAdhocCommitOp = createAsyncOp<StockTransfer>({
    name: 'stock/scan_adhoc_commit',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 15_000,
    commandType: 'stock/scan/adhoc_commit_requested',
    restMirror: { method: 'POST', path: '/stock/api/v1/scan/adhoc-commit' },
});

export const stockPutawaySuggestOp = createAsyncOp<StockPutawaySuggestResponse>({
    name: 'stock/putaway_suggest',
    readOnly: true,
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 15_000,
    commandType: 'stock/putaway/suggest_requested',
    restMirror: { method: 'POST', path: '/stock/api/v1/putaway/suggest' },
});

export const stockMoveLinesNextOp = createAsyncOp<StockMoveLineNextResponse>({
    name: 'stock/move_lines_next',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 15_000,
    commandType: 'stock/move_lines/next_requested',
    restMirror: { method: 'POST', path: '/stock/api/v1/move-lines/next' },
    // `stock/move_line/assigned` мержит `stock/queue` (extraReducer +
    // reloadLastList): `next` — мутация с claim, её перезапуск на
    // push-событие клеймил бы очередь в бесконечном цикле.
});

export const stockMoveLinesReleaseOp = createAsyncOp<StockMoveLineClaimResult>({
    name: 'stock/move_lines_release',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 15_000,
    commandType: 'stock/move_lines/release_requested',
    restMirror: { method: 'POST', path: '/stock/api/v1/move-lines/release' },
});

export const stockScanOpenOp = createAsyncOp<StockScanOpenResponse>({
    name: 'stock/scan_open',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 15_000,
    commandType: 'stock/scan/open_requested',
    restMirror: { method: 'POST', path: '/stock/api/v1/scan/open' },
});

export const stockOperatorPulseOp = createAsyncOp<StockOperatorPulseResponse>({
    name: 'stock/operator_pulse',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'stock/operator/pulse_requested',
    restMirror: { method: 'GET', path: '/stock/api/v1/warehouses/{warehouse_id}/operator-pulse' },
});

export const stockMoveLinesExceptionOp = createAsyncOp<StockMoveLineExceptionResult>({
    name: 'stock/move_lines_exception',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 15_000,
    commandType: 'stock/move_lines/report_exception_requested',
    restMirror: { method: 'POST', path: '/stock/api/v1/move-lines/report-exception' },
});

export const stockProductItemOp = createAsyncOp<StockProductView>({
    name: 'stock/product_item',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'stock/products/item_requested',
    restMirror: { method: 'GET', path: '/stock/api/v1/products/{product_id}' },
});

export const stockLocationItemOp = createAsyncOp<StockLocation>({
    name: 'stock/location_item',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'stock/locations/item_requested',
    restMirror: { method: 'GET', path: '/stock/api/v1/locations/{location_id}' },
});

export interface StockTsdSessionState extends Record<string, unknown> {
    context: ScanContext | null;
    resolution: ScanResolution | null;
    last_barcode: string;
    outcome: '' | 'ok' | 'error';
    hint: string;
    error: string | null;
    move_id: string;
    expected: StockScanExpected | null;
    commit_key: string;
}

function _requireScanContext(payload: Record<string, unknown>, action: string): ScanContext {
    const context = payload.context;
    if (!isPlainRecord(context)) {
        throw new Error(`stock/tsd_session.${action}: context required`);
    }
    return context as unknown as ScanContext;
}

// Состояние сессии живёт в контексте, который терминал эхом возвращает
// с каждой командой: ответ scan_step, отправленный до завершения
// параллельного lot/qty-подтверждения, прилетает со старым хвостом lines
// и при замене контекста теряет уже записанную строку. lines по домену
// append-only (сократить их может только локальный lineRemoved на review),
// поэтому входящий контекст со строгим префиксом текущих lines — устаревшее
// эхо: переносим актуальные lines на остальной ответ, остальное — из него.
function _mergeScanContext(prev: ScanContext | null, next: ScanContext): ScanContext {
    if (prev === null) return next;
    const prevLines = Array.isArray(prev.lines) ? prev.lines : [];
    const nextLines = Array.isArray(next.lines) ? next.lines : [];
    if (nextLines.length >= prevLines.length) return next;
    const isStaleEcho = nextLines.every(
        (line, idx) => JSON.stringify(line) === JSON.stringify(prevLines[idx]),
    );
    return isStaleEcho ? { ...next, lines: prevLines } : next;
}

export const stockTsdSessionSlice = createSlice<StockTsdSessionState, {
    stepApplied: string;
    scanRejected: string;
    runOpened: string;
    lineRemoved: string;
    sessionCleared: string;
    sessionHydrated: string;
    commitKeyEnsured: string;
}>({
    name: 'stock/tsd_session',
    extraInitial: {
        context: null,
        resolution: null,
        last_barcode: '',
        outcome: '',
        hint: '',
        error: null,
        move_id: '',
        expected: null,
        commit_key: '',
    },
    extraEvents: {
        STEP_APPLIED: 'step_applied',
        SCAN_REJECTED: 'scan_rejected',
        RUN_OPENED: 'run_opened',
        LINE_REMOVED: 'line_removed',
        SESSION_CLEARED: 'session_cleared',
        SESSION_HYDRATED: 'session_hydrated',
        COMMIT_KEY_ENSURED: 'commit_key_ensured',
    },
    actions: {
        stepApplied: 'step_applied',
        scanRejected: 'scan_rejected',
        runOpened: 'run_opened',
        lineRemoved: 'line_removed',
        sessionCleared: 'session_cleared',
        sessionHydrated: 'session_hydrated',
        commitKeyEnsured: 'commit_key_ensured',
    },
    extraReducer: (state, event, events) => {
        if (event.type === events.STEP_APPLIED) {
            const payload = event.payload;
            if (!isPlainRecord(payload)) {
                throw new Error('stock/tsd_session.stepApplied: payload required');
            }
            const context = _mergeScanContext(state.context, _requireScanContext(payload, 'stepApplied'));
            const resolution = isPlainRecord(payload.resolution) ? (payload.resolution as unknown as ScanResolution) : null;
            const barcode = typeof payload.barcode === 'string' ? payload.barcode : '';
            const error = typeof payload.error === 'string' ? payload.error : null;
            const hint = typeof payload.hint === 'string' ? payload.hint : '';
            const expected = isPlainRecord(payload.expected) ? (payload.expected as unknown as StockScanExpected) : state.expected;
            return {
                ...state,
                // inquiry — свободный осмотр, а не сессия исполнения:
                // иначе рабочий стол переключался бы в режим «идёт
                // задание» под карточкой сущности и прятал очередь.
                context: context.flow === 'inquiry' ? null : context,
                resolution,
                last_barcode: barcode,
                outcome: error !== null ? 'error' : 'ok',
                hint,
                error,
                expected,
            };
        }
        if (event.type === events.SCAN_REJECTED) {
            const payload = event.payload;
            if (!isPlainRecord(payload)) {
                throw new Error('stock/tsd_session.scanRejected: payload required');
            }
            const barcode = typeof payload.barcode === 'string' ? payload.barcode : '';
            const hint = typeof payload.hint === 'string' ? payload.hint : '';
            return { ...state, last_barcode: barcode, outcome: 'error', hint, error: null };
        }
        if (event.type === events.RUN_OPENED) {
            const payload = event.payload;
            if (!isPlainRecord(payload)) {
                throw new Error('stock/tsd_session.runOpened: payload required');
            }
            const context = _requireScanContext(payload, 'runOpened');
            const moveId = payload.move_id;
            if (typeof moveId !== 'string' || moveId === '') {
                throw new Error('stock/tsd_session.runOpened: move_id required');
            }
            const expected = isPlainRecord(payload.expected) ? (payload.expected as unknown as StockScanExpected) : null;
            return {
                ...state,
                context,
                resolution: null,
                last_barcode: '',
                outcome: '',
                hint: '',
                error: null,
                move_id: moveId,
                expected,
                // Новая строка работы — новый коммит-ключ: повтор
                // коммита по той же строке идемпотентен, а следующая
                // строка — другой факт леджера.
                commit_key: '',
            };
        }
        if (event.type === events.COMMIT_KEY_ENSURED) {
            const payload = event.payload;
            if (!isPlainRecord(payload) || typeof payload.key !== 'string' || payload.key === '') {
                throw new Error('stock/tsd_session.commitKeyEnsured: key required');
            }
            // Первый ключ сессии остаётся до конца строки — именно он
            // и нужен персисту: перезагрузка после потерянного ответа
            // переотправит коммит тем же ключом, и полоса вернёт
            // исходный результат вместо двойной проводки.
            if (state.commit_key !== '') return null;
            return { ...state, commit_key: payload.key };
        }
        if (event.type === events.LINE_REMOVED) {
            // Удаление набранной строки на review — контекст живёт
            // в терминале, леджер ещё не тронут: чистая правка сессии.
            const payload = event.payload;
            if (!isPlainRecord(payload) || typeof payload.index !== 'number') {
                throw new Error('stock/tsd_session.lineRemoved: index required');
            }
            const context = state.context;
            if (context === null || context.step !== 'review') return null;
            const lines = Array.isArray(context.lines) ? context.lines : [];
            if (payload.index < 0 || payload.index >= lines.length) return null;
            return {
                ...state,
                context: {
                    ...context,
                    lines: lines.filter((_, idx) => idx !== payload.index),
                },
            };
        }
        if (event.type === events.SESSION_HYDRATED) {
            // Восстановление после перезагрузки терминала: контекст
            // и подсказка expected возвращаются как есть — следующий
            // scan_step всё равно пересчитает их из backend-состояния.
            const payload = event.payload;
            if (!isPlainRecord(payload)) {
                throw new Error('stock/tsd_session.sessionHydrated: payload required');
            }
            const context = isPlainRecord(payload.context) ? (payload.context as unknown as ScanContext) : null;
            if (context === null || context.flow === 'inquiry') {
                // inquiry-контекст старых персистов — не сессия (см. stepApplied).
                return { ...state, context: null, resolution: null, last_barcode: '', outcome: '', hint: '', error: null, move_id: '', expected: null, commit_key: '' };
            }
            const moveId = typeof payload.move_id === 'string' ? payload.move_id : '';
            const commitKey = typeof payload.commit_key === 'string' ? payload.commit_key : '';
            const expected = isPlainRecord(payload.expected) ? (payload.expected as unknown as StockScanExpected) : null;
            return { ...state, context, resolution: null, last_barcode: '', outcome: '', hint: '', error: null, move_id: moveId, expected, commit_key: commitKey };
        }
        if (event.type === events.SESSION_CLEARED) {
            return { ...state, context: null, resolution: null, last_barcode: '', outcome: '', hint: '', error: null, move_id: '', expected: null, commit_key: '' };
        }
        return null;
    },
});

export const stockResourceLoginOp = createAsyncOp<StockResource>({
    name: 'stock/resource_login',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 15_000,
    commandType: 'stock/resources/login_requested',
    restMirror: { method: 'POST', path: '/stock/api/v1/resources/login' },
});

export const stockResourcesLogoutOp = createAsyncOp<StockResourceLogoutResult>({
    name: 'stock/resources_logout',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 15_000,
    commandType: 'stock/resources/logout_requested',
    restMirror: { method: 'POST', path: '/stock/api/v1/resources/logout' },
});

export interface StockTsdContextState extends Record<string, unknown> {
    warehouse_id: string;
    warehouse_name: string;
    zone_location_id: string;
    zone_code: string;
    resource_id: string;
    resource_code: string;
    wave_id: string;
    wave_name: string;
}

function _requireString(payload: Record<string, unknown>, field: string, action: string): string {
    const value = payload[field];
    if (typeof value !== 'string' || value === '') {
        throw new Error(`stock/tsd_context.${action}: ${field} required`);
    }
    return value;
}

export const stockTsdContextSlice = createSlice<StockTsdContextState, {
    setWarehouse: string;
    setZone: string;
    setResource: string;
    setWave: string;
    clearBinding: string;
    resetContext: string;
    contextHydrated: string;
}>({
    name: 'stock/tsd_context',
    extraInitial: {
        warehouse_id: '',
        warehouse_name: '',
        zone_location_id: '',
        zone_code: '',
        resource_id: '',
        resource_code: '',
        wave_id: '',
        wave_name: '',
    },
    extraEvents: {
        WAREHOUSE_SET: 'warehouse_set',
        ZONE_SET: 'zone_set',
        RESOURCE_SET: 'resource_set',
        WAVE_SET: 'wave_set',
        BINDING_CLEARED: 'binding_cleared',
        CONTEXT_RESET: 'context_reset',
        CONTEXT_HYDRATED: 'context_hydrated',
    },
    actions: {
        setWarehouse: 'warehouse_set',
        setZone: 'zone_set',
        setResource: 'resource_set',
        setWave: 'wave_set',
        clearBinding: 'binding_cleared',
        resetContext: 'context_reset',
        contextHydrated: 'context_hydrated',
    },
    extraReducer: (state, event, events) => {
        if (event.type === events.WAREHOUSE_SET) {
            const payload = event.payload;
            if (!isPlainRecord(payload)) {
                throw new Error('stock/tsd_context.setWarehouse: payload required');
            }
            return {
                ...state,
                warehouse_id: _requireString(payload, 'warehouse_id', 'setWarehouse'),
                warehouse_name: _requireString(payload, 'warehouse_name', 'setWarehouse'),
                zone_location_id: '',
                zone_code: '',
                resource_id: '',
                resource_code: '',
                wave_id: '',
                wave_name: '',
            };
        }
        if (event.type === events.ZONE_SET) {
            const payload = event.payload;
            if (!isPlainRecord(payload)) {
                throw new Error('stock/tsd_context.setZone: payload required');
            }
            return {
                ...state,
                zone_location_id: _requireString(payload, 'zone_location_id', 'setZone'),
                zone_code: _requireString(payload, 'zone_code', 'setZone'),
            };
        }
        if (event.type === events.RESOURCE_SET) {
            const payload = event.payload;
            if (!isPlainRecord(payload)) {
                throw new Error('stock/tsd_context.setResource: payload required');
            }
            return {
                ...state,
                resource_id: _requireString(payload, 'resource_id', 'setResource'),
                resource_code: _requireString(payload, 'resource_code', 'setResource'),
            };
        }
        if (event.type === events.WAVE_SET) {
            const payload = event.payload;
            if (!isPlainRecord(payload)) {
                throw new Error('stock/tsd_context.setWave: payload required');
            }
            return {
                ...state,
                wave_id: _requireString(payload, 'wave_id', 'setWave'),
                wave_name: _requireString(payload, 'wave_name', 'setWave'),
            };
        }
        if (event.type === events.CONTEXT_HYDRATED) {
            // Терминал привязан к месту: склад/зона/техника/волна
            // восстанавливаются после перезагрузки — оператор не
            // выбирает их заново на том же рабочем месте.
            const payload = event.payload;
            if (!isPlainRecord(payload)) {
                throw new Error('stock/tsd_context.contextHydrated: payload required');
            }
            const read = (field: string): string =>
                typeof payload[field] === 'string' ? payload[field] as string : '';
            return {
                ...state,
                warehouse_id: read('warehouse_id'),
                warehouse_name: read('warehouse_name'),
                zone_location_id: read('zone_location_id'),
                zone_code: read('zone_code'),
                resource_id: read('resource_id'),
                resource_code: read('resource_code'),
                wave_id: read('wave_id'),
                wave_name: read('wave_name'),
            };
        }
        if (event.type === events.BINDING_CLEARED) {
            // Тап по активному чипу отцепляет привязку: зона снова
            // показывает весь склад, волна — все задания, техника
            // отпускается для других операторов.
            const payload = event.payload;
            if (!isPlainRecord(payload)) {
                throw new Error('stock/tsd_context.clearBinding: payload required');
            }
            const kind = payload['kind'];
            if (kind === 'zone') {
                return { ...state, zone_location_id: '', zone_code: '' };
            }
            if (kind === 'resource') {
                return { ...state, resource_id: '', resource_code: '' };
            }
            if (kind === 'wave') {
                return { ...state, wave_id: '', wave_name: '' };
            }
            throw new Error('stock/tsd_context.clearBinding: kind must be zone|resource|wave');
        }
        if (event.type === events.CONTEXT_RESET) {
            return {
                ...state,
                warehouse_id: '',
                warehouse_name: '',
                zone_location_id: '',
                zone_code: '',
                resource_id: '',
                resource_code: '',
                wave_id: '',
                wave_name: '',
            };
        }
        return null;
    },
});

/**
 * Офлайн-outbox ТСД: команды с леджер-эффектом, поставленные в очередь
 * в мёртвой зоне (подвал, дальний угол). `idempotency_key` фиксируется
 * при постановке — повторы replay и ручные ретраи дедуплируются
 * backend'ом, двойной проводки нет. Персист — `tsd-persist.effect`.
 */
export interface TsdOutboxItem {
    outbox_id: string;
    op: string;
    payload: Record<string, unknown>;
    enqueued_at: string;
    attempts: number;
    last_error: string;
}

export interface StockTsdOutboxState extends Record<string, unknown> {
    items: TsdOutboxItem[];
}

export const TSD_OUTBOX_OPS = new Set([
    'stock/scan_commit',
    'stock/scan_count_commit',
    'stock/scan_adhoc_commit',
    'stock/move_lines_exception',
    'stock/container_move',
]);

export const TSD_OUTBOX_LIMIT = 50;

const TSD_TTL_MS = 24 * 60 * 60 * 1000;

export function tsdRecordIsCurrent(at: unknown, nowMs: number): at is string {
    return isFreshUtcInstant(at, nowMs, TSD_TTL_MS);
}

function readOutboxItem(item: unknown, nowMs: number): TsdOutboxItem | string {
    if (!isPlainRecord(item)) return 'item required';
    if (typeof item.outbox_id !== 'string' || !item.outbox_id.trim()) return 'outbox_id required';
    if (typeof item.op !== 'string' || !TSD_OUTBOX_OPS.has(item.op)) return 'op not queueable';
    if (!isPlainRecord(item.payload)) return 'payload required';
    const key = item.payload.idempotency_key;
    if (typeof key !== 'string' || !key.trim()) return 'idempotency_key required';
    if (!tsdRecordIsCurrent(item.enqueued_at, nowMs)) return 'current UTC enqueued_at required';
    if (typeof item.attempts !== 'number' || !Number.isSafeInteger(item.attempts) || item.attempts < 0
        || typeof item.last_error !== 'string') return 'invalid retry state';
    const { outbox_id, op, payload, enqueued_at, attempts, last_error } = item;
    return { outbox_id, op, payload, enqueued_at, attempts, last_error };
}

/** Один ключ для повторов операции, другой — для адресации записи очереди. */
function outboxKeys(item: TsdOutboxItem): string[] {
    return [`id:${item.outbox_id}`, `op:${item.op}:${item.payload.idempotency_key}`];
}

/** Постановка в outbox: ключ идемпотентности фиксируется до первой попытки отправки. */
export function tsdOutboxItem(op: string, payload: Record<string, unknown>): TsdOutboxItem {
    const body = { ...payload };
    if (body.idempotency_key === null || body.idempotency_key === undefined) {
        body.idempotency_key = randomUuid();
    }
    return {
        outbox_id: randomUuid(),
        op,
        payload: body,
        enqueued_at: utcNow(),
        attempts: 0,
        last_error: '',
    };
}

export function tsdOffline(): boolean {
    return typeof navigator !== 'undefined' && navigator.onLine === false;
}

export const stockTsdOutboxSlice = createSlice<StockTsdOutboxState, {
    enqueued: string;
    delivered: string;
    attemptFailed: string;
    dropped: string;
    hydrated: string;
}>({
    name: 'stock/tsd_outbox',
    extraInitial: { items: [] },
    extraEvents: {
        ENQUEUED: 'outbox_enqueued',
        DELIVERED: 'outbox_delivered',
        ATTEMPT_FAILED: 'outbox_attempt_failed',
        DROPPED: 'outbox_dropped',
        HYDRATED: 'outbox_hydrated',
    },
    actions: {
        enqueued: 'outbox_enqueued',
        delivered: 'outbox_delivered',
        attemptFailed: 'outbox_attempt_failed',
        dropped: 'outbox_dropped',
        hydrated: 'outbox_hydrated',
    },
    extraReducer: (state, event, events) => {
        if (event.type === events.ENQUEUED) {
            const next = readOutboxItem(event.payload, event.meta.ts);
            if (typeof next === 'string') throw new Error(`stock/tsd_outbox.enqueued: ${next}`);
            const existing = new Set(state.items.flatMap(outboxKeys));
            if (outboxKeys(next).some(key => existing.has(key))) return state;
            if (state.items.length >= TSD_OUTBOX_LIMIT) {
                throw new Error('stock/tsd_outbox.enqueued: queue full');
            }
            return { ...state, items: [...state.items, next] };
        }
        if (event.type === events.DELIVERED || event.type === events.DROPPED) {
            const payload = event.payload;
            const outboxId = isPlainRecord(payload) && typeof payload.outbox_id === 'string'
                ? payload.outbox_id
                : '';
            if (outboxId === '') {
                throw new Error(`stock/tsd_outbox.${event.type}: outbox_id required`);
            }
            return {
                ...state,
                items: state.items.filter((item) => item.outbox_id !== outboxId),
            };
        }
        if (event.type === events.ATTEMPT_FAILED) {
            const payload = event.payload;
            if (!isPlainRecord(payload)) {
                throw new Error('stock/tsd_outbox.attemptFailed: payload required');
            }
            const outboxId = typeof payload.outbox_id === 'string' ? payload.outbox_id : '';
            const error = typeof payload.error === 'string' ? payload.error : 'unknown';
            return {
                ...state,
                items: state.items.map((item) =>
                    item.outbox_id === outboxId
                        ? { ...item, attempts: item.attempts + 1, last_error: error }
                        : item,
                ),
            };
        }
        if (event.type === events.HYDRATED) {
            const payload = event.payload;
            if (!isPlainRecord(payload) || !Array.isArray(payload.items)) {
                throw new Error('stock/tsd_outbox.hydrated: items required');
            }
            // Лимит действует при постановке. Скан, принятый во время чтения
            // заполненной очереди, уже подтверждён оператору и не должен пропасть.
            const seen = new Set<string>();
            const items: TsdOutboxItem[] = [];
            for (const entry of payload.items) {
                const item = readOutboxItem(entry, event.meta.ts);
                if (typeof item === 'string') continue;
                const keys = outboxKeys(item);
                if (keys.some(key => seen.has(key))) continue;
                for (const key of keys) seen.add(key);
                items.push(item);
            }
            return { ...state, items };
        }
        return null;
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'stock/tsd_context': typeof stockTsdContextSlice;
        'stock/tsd_session': typeof stockTsdSessionSlice;
        'stock/tsd_outbox': typeof stockTsdOutboxSlice;
        'stock/operator_login': typeof stockOperatorLoginOp;
        'stock/resource_login': typeof stockResourceLoginOp;
        'stock/resources_logout': typeof stockResourcesLogoutOp;
        'stock/move_lines_next': typeof stockMoveLinesNextOp;
        'stock/move_lines_release': typeof stockMoveLinesReleaseOp;
        'stock/move_lines_exception': typeof stockMoveLinesExceptionOp;
        'stock/operator_pulse': typeof stockOperatorPulseOp;
        'stock/scan_open': typeof stockScanOpenOp;
        'stock/product_item': typeof stockProductItemOp;
        'stock/location_item': typeof stockLocationItemOp;
        'stock/scan_step': typeof stockScanStepOp;
        'stock/scan_quantity': typeof stockScanQuantityOp;
        'stock/scan_lot': typeof stockScanLotOp;
        'stock/scan_commit': typeof stockScanCommitOp;
        'stock/scan_count_commit': typeof stockScanCountCommitOp;
        'stock/scan_adhoc_commit': typeof stockScanAdhocCommitOp;
        'stock/putaway_suggest': typeof stockPutawaySuggestOp;
    }
}
