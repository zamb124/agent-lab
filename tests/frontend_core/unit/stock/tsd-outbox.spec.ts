/**
 * @vitest-environment node
 *
 * Редьюсер и хелперы `stock/tsd_outbox`: постановка, доставка, попытки,
 * сброс, гидратация и фиксация ключа идемпотентности до первой отправки.
 */

import { describe, expect, it } from 'vitest';
import { createEvent, type PlatformEvent } from '@platform/lib/events/contract.js';
import { instantMilliseconds } from '@platform/lib/utils/instant.js';
import {
    stockTsdOutboxSlice,
    tsdOutboxItem,
    TSD_OUTBOX_LIMIT,
    type StockTsdOutboxState,
    type TsdOutboxItem,
} from '../../../../apps/stock/ui/events/resources/stock-tsd.resource.js';

const now = instantMilliseconds('2026-08-01T12:00:00Z');
const ev = (type: string | undefined, payload: unknown): PlatformEvent => {
    if (!type) throw new Error('Event type required');
    return createEvent(type, payload, { ts: now });
};

const reduce = (state: StockTsdOutboxState | undefined, event: PlatformEvent): StockTsdOutboxState =>
    stockTsdOutboxSlice.reducer(state, event);

const initial = (): StockTsdOutboxState => stockTsdOutboxSlice.slice.initial as StockTsdOutboxState;

const enqueue = (state: StockTsdOutboxState, item: TsdOutboxItem): StockTsdOutboxState =>
    reduce(state, ev(stockTsdOutboxSlice.events.ENQUEUED, item));

function makeItem(overrides: Partial<TsdOutboxItem> = {}): TsdOutboxItem {
    return {
        outbox_id: 'obx-1',
        op: 'stock/scan_commit',
        payload: { move_id: 'm1', context: {}, idempotency_key: overrides.outbox_id ?? 'idem-1' },
        enqueued_at: '2026-08-01T12:00:00Z',
        attempts: 0,
        last_error: '',
        ...overrides,
    };
}

describe('tsdOutboxItem', () => {
    it('фиксирует idempotency_key до первой попытки отправки', () => {
        const item = tsdOutboxItem('stock/scan_commit', { move_id: 'm1', context: {} });
        expect(typeof item.payload.idempotency_key).toBe('string');
        expect(String(item.payload.idempotency_key).length).toBeGreaterThan(0);
    });

    it('не перетирает готовый idempotency_key', () => {
        const item = tsdOutboxItem('stock/scan_commit', { idempotency_key: 'idem-fixed' });
        expect(item.payload.idempotency_key).toBe('idem-fixed');
    });

    it('два вызова дают разные outbox_id', () => {
        const a = tsdOutboxItem('stock/scan_commit', {});
        const b = tsdOutboxItem('stock/scan_commit', {});
        expect(a.outbox_id).not.toBe(b.outbox_id);
    });
});

describe('stock/tsd_outbox reducer', () => {
    it('enqueued добавляет легальную команду', () => {
        const state = enqueue(initial(), makeItem());
        expect(state.items).toHaveLength(1);
        expect(state.items[0]?.op).toBe('stock/scan_commit');
    });

    it('enqueued принимает все queueable op из TSD_OUTBOX_OPS', () => {
        let state = initial();
        const ops = [
            'stock/scan_commit',
            'stock/scan_count_commit',
            'stock/scan_adhoc_commit',
            'stock/move_lines_exception',
            'stock/container_move',
        ];
        ops.forEach((op, i) => {
            state = enqueue(state, makeItem({ outbox_id: `obx-${i}`, op }));
        });
        expect(state.items).toHaveLength(ops.length);
    });

    it('enqueued отклоняет команду вне whitelist', () => {
        expect(() => enqueue(initial(), makeItem({ op: 'stock/products_create' }))).toThrow(/op not queueable/);
    });

    it('enqueued отклоняет запись без outbox_id и payload', () => {
        expect(() => enqueue(initial(), makeItem({ outbox_id: '' }))).toThrow(/outbox_id required/);
        const bad = { ...makeItem(), payload: null };
        expect(() => reduce(initial(), ev(stockTsdOutboxSlice.events.ENQUEUED, bad))).toThrow(/payload required/);
    });

    it('enqueued отклоняет переполнение очереди', () => {
        let state = initial();
        for (let i = 0; i < TSD_OUTBOX_LIMIT; i += 1) {
            state = enqueue(state, makeItem({ outbox_id: `obx-${i}` }));
        }
        expect(() => enqueue(state, makeItem({ outbox_id: 'overflow' }))).toThrow(/queue full/);
    });

    it('delivered снимает элемент по outbox_id', () => {
        let state = enqueue(initial(), makeItem({ outbox_id: 'a' }));
        state = enqueue(state, makeItem({ outbox_id: 'b' }));
        state = reduce(state, ev(stockTsdOutboxSlice.events.DELIVERED, { outbox_id: 'a' }));
        expect(state.items.map((i) => i.outbox_id)).toEqual(['b']);
    });

    it('dropped снимает элемент по outbox_id', () => {
        let state = enqueue(initial(), makeItem({ outbox_id: 'a' }));
        state = reduce(state, ev(stockTsdOutboxSlice.events.DROPPED, { outbox_id: 'a' }));
        expect(state.items).toHaveLength(0);
    });

    it('attemptFailed инкрементирует attempts и пишет last_error', () => {
        let state = enqueue(initial(), makeItem({ outbox_id: 'a' }));
        state = reduce(state, ev(stockTsdOutboxSlice.events.ATTEMPT_FAILED, { outbox_id: 'a', error: 'ws_timeout' }));
        state = reduce(state, ev(stockTsdOutboxSlice.events.ATTEMPT_FAILED, { outbox_id: 'a', error: 'conflict' }));
        const item = state.items[0];
        expect(item?.attempts).toBe(2);
        expect(item?.last_error).toBe('conflict');
    });

    it('checks the exact UTC window on enqueue and hydration without rounding microseconds', () => {
        const good = makeItem({ enqueued_at: '2026-07-31T12:00:00.000001Z' });
        const invalid = [
            '2026-07-31T12:00:00Z', '2026-08-01T12:00:00.000001Z',
            '2026-08-01T12:00:00', '2026-08-01T12:00:00+00:00', '2026-08-01T13:00:00+01:00',
            '2026-08-01T12:00:00-00:00', '', 0, null, undefined,
        ].map((enqueued_at, i) => ({ ...makeItem({ outbox_id: String(i) }), enqueued_at }));
        for (const item of invalid) {
            expect(() => reduce(initial(), ev(stockTsdOutboxSlice.events.ENQUEUED, item))).toThrow(/enqueued_at/);
        }
        expect(enqueue(initial(), good).items).toEqual([good]);
        expect(reduce(initial(), ev(stockTsdOutboxSlice.events.HYDRATED, { items: [...invalid, good] })).items).toEqual([good]);
    });

    it('never invents a retry key, timestamp or attempt state during recovery', () => {
        const item = makeItem();
        const invalid = [
            { ...item, payload: {} }, { ...item, attempts: -1 }, { ...item, attempts: 0.1 },
            { ...item, last_error: null }, { ...item, outbox_id: '' },
        ];
        expect(reduce(initial(), ev(stockTsdOutboxSlice.events.HYDRATED, { items: invalid })).items).toEqual([]);
    });

    it('preserves the first command and distinct scans under repeated delivery', () => {
        const first = makeItem();
        const repeat = { ...first, outbox_id: 'retry' };
        const next = makeItem({ outbox_id: 'next' });
        const queued = enqueue(initial(), first);
        expect(enqueue(queued, repeat).items).toEqual([first]);
        const items = [first, first, repeat, next];
        expect(reduce(initial(), ev(stockTsdOutboxSlice.events.HYDRATED, { items })).items).toEqual([first, next]);
    });

    it('hydrated отбрасывает битые записи и сохраняет уже принятые сверх лимита', () => {
        const items = [
            makeItem({ outbox_id: 'ok' }),
            { outbox_id: 'no-op' },
            { outbox_id: 'bad-op', op: 'stock/products_create', payload: {} },
            { outbox_id: 'no-payload', op: 'stock/scan_commit' },
        ];
        const state = reduce(initial(), ev(stockTsdOutboxSlice.events.HYDRATED, { items }));
        expect(state.items.map((i) => i.outbox_id)).toEqual(['ok']);
        const many = Array.from({ length: TSD_OUTBOX_LIMIT + 1 }, (_, i) => makeItem({ outbox_id: String(i) }));
        const loaded = reduce(initial(), ev(stockTsdOutboxSlice.events.HYDRATED, { items: many }));
        expect(loaded.items).toEqual(many);
        expect(() => enqueue(loaded, makeItem({ outbox_id: 'new' }))).toThrow(/queue full/);
    });
});
