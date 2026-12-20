import { expect } from '../helpers/render.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { CoreEvents } from '@platform/lib/events/contract.js';
import { utcFromMilliseconds } from '@platform/lib/utils/instant.js';
import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';
import { createTsdPersistEffect } from '../../../../apps/stock/ui/events/tsd-persist.effect.js';
import {
    stockTsdOutboxSlice, stockTsdSessionSlice, stockTsdContextSlice, tsdOutboxItem, TSD_OUTBOX_LIMIT,
} from '../../../../apps/stock/ui/events/resources/stock-tsd.resource.js';

const keys = ['tsd.outbox', 'tsd.session', 'tsd.context'].map(name => platformStorageKey('stock', name));
const outbox = platformStorageKey('stock', 'tsd.outbox');
const session = platformStorageKey('stock', 'tsd.session');
const context = platformStorageKey('stock', 'tsd.context');
const boot = () => {
    resetPlatformState();
    return bootstrapTestBus({
        factories: [stockTsdOutboxSlice, stockTsdSessionSlice, stockTsdContextSlice],
        effects: [createTsdPersistEffect()],
    });
};
// Storage effects and all their resulting events drain in microtasks.
const settled = () => new Promise<void>(resolve => setTimeout(resolve, 0));

describe('stock terminal UTC storage', () => {
    afterEach(() => {
        resetPlatformState();
        for (const key of keys) localStorage.removeItem(key);
    });

    it('preserves the original expiry and exact payload through two restarts, then clears on company switch', async () => {
        const at = utcFromMilliseconds(Date.now() - 23 * 3_600_000).replace('Z', '450Z');
        const entry = { ...tsdOutboxItem('stock/scan_commit', { move_id: 'move' }), enqueued_at: at };
        const run = { at, context: { flow: 'pick', step: 'product', lines: [] }, move_id: 'move', commit_key: 'once' };
        const place = { at, warehouse_id: 'warehouse' };
        localStorage.setItem(outbox, JSON.stringify({ items: [entry, entry] }));
        localStorage.setItem(session, JSON.stringify(run));
        localStorage.setItem(context, JSON.stringify(place));
        for (let i = 0; i < 2; i++) {
            const bus = boot();
            await settled();
            expect(stockTsdSessionSlice.selectors.slice(bus.getState()).commit_key).to.equal('once');
            expect(stockTsdContextSlice.selectors.slice(bus.getState()).warehouse_id).to.equal('warehouse');
            expect(stockTsdOutboxSlice.selectors.slice(bus.getState()).items).to.deep.equal([entry]);
            expect(localStorage.getItem(outbox)).to.equal(JSON.stringify({ items: [entry] }));
            expect(localStorage.getItem(session)).to.equal(JSON.stringify(run));
            expect(localStorage.getItem(context)).to.equal(JSON.stringify(place));
            if (i === 1) {
                bus.dispatch(CoreEvents.AUTH_COMPANY_SWITCHED, { company_id: 'other' });
                await settled();
                for (const key of keys) expect(localStorage.getItem(key)).to.equal(null);
                expect(stockTsdOutboxSlice.selectors.slice(bus.getState()).items).to.deep.equal([]);
                expect(stockTsdSessionSlice.selectors.slice(bus.getState()).context).to.equal(null);
                expect(stockTsdContextSlice.selectors.slice(bus.getState()).warehouse_id).to.equal('');
            }
        }
    });

    it('rejects future, expired and unzoned snapshots without renewing them', async () => {
        const now = Date.now();
        for (const at of [
            utcFromMilliseconds(now - 86_400_001), utcFromMilliseconds(now + 86_400_000),
            '2026-10-25T02:30:00', '2026-10-25T02:30:00+01:00',
        ]) {
            const item = { ...tsdOutboxItem('stock/scan_commit', {}), enqueued_at: at };
            localStorage.setItem(outbox, JSON.stringify({ items: [item] }));
            localStorage.setItem(session, JSON.stringify({ at, context: { flow: 'pick' }, commit_key: 'bad' }));
            localStorage.setItem(context, JSON.stringify({ at, warehouse_id: 'bad' }));
            const bus = boot();
            await settled();
            expect(stockTsdOutboxSlice.selectors.slice(bus.getState()).items).to.deep.equal([]);
            expect(stockTsdSessionSlice.selectors.slice(bus.getState()).context).to.equal(null);
            expect(stockTsdContextSlice.selectors.slice(bus.getState()).warehouse_id).to.equal('');
            expect(localStorage.getItem(session)).to.equal(null);
            expect(localStorage.getItem(context)).to.equal(null);
        }
    });

    it('keeps a new scan arriving during the initial storage read after the prior one', async () => {
        const saved = Array.from({ length: TSD_OUTBOX_LIMIT }, (_, i) =>
            tsdOutboxItem('stock/scan_commit', { move_id: String(i) }));
        const next = tsdOutboxItem('stock/scan_commit', { move_id: 'next' });
        localStorage.setItem(outbox, JSON.stringify({ items: saved }));
        const bus = boot();
        const type = stockTsdOutboxSlice.events.ENQUEUED;
        if (!type) throw new Error('Missing enqueue event');
        bus.dispatch(type, next);
        await settled();
        expect(stockTsdOutboxSlice.selectors.slice(bus.getState()).items).to.deep.equal([...saved, next]);
        const restarted = boot();
        await settled();
        expect(stockTsdOutboxSlice.selectors.slice(restarted.getState()).items).to.deep.equal([...saved, next]);
        expect(localStorage.getItem(outbox)).to.equal(JSON.stringify({ items: [...saved, next] }));
    });
});
