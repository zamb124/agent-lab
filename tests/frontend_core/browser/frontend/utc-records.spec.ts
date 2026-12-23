import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { PlatformLogViewer } from '@platform/lib/components/platform-log-viewer.js';
import { createEvent } from '@platform/lib/events/contract.js';
import { expect } from '../helpers/render.js';
import { apiKeysResource } from '../../../../apps/frontend/ui/events/resources/api-keys.resource.js';
import { documentsOp } from '../../../../apps/office/ui/events/resources/documents.resource.js';

const created_at = '2026-10-25T01:30:00.123450Z';
const later = '2026-10-25T01:30:00.123451Z';
const key = { key_id: 'one', name: 'Key', paused: false, revision: 0, key_prefix: 'hum_prefix', scopes: ['agents:read'], created_at, last_used: null };

describe('UTC records from server events', () => {
    const { events, slice } = apiKeysResource;

    it('shows precise UTC in the log and never guesses a missing zone', async () => {
        resetPlatformState();
        bootstrapTestBus();
        const viewer = new PlatformLogViewer();
        viewer.entries = [
            { timestamp: '2026-10-25T02:30:00.123451+01:00', message: 'Valid' },
            { timestamp: '2026-10-25T02:30:00', message: 'No zone' },
        ];
        document.body.append(viewer);
        try {
            await viewer.updateComplete;
            const labels = viewer.shadowRoot?.querySelectorAll('.log-ts');
            expect(Array.from(labels ?? [], node => node.textContent)).to.deep.equal([
                '2026-10-25 01:30:00.123451 UTC', '—',
            ]);
        } finally {
            viewer.remove();
            resetPlatformState();
        }
    });

    it('keeps the exact persisted time through create, rename and reload, excluding the secret from rows', () => {
        const request = createEvent(events.CREATE_REQUESTED, { name: key.name, scopes: key.scopes }, { source: 'local' });
        const pending = slice.reducer(slice.initial, request);
        const payload = { item: { ...key, secret: 'once' } };
        const issued = slice.reducer(pending, createEvent(events.CREATED, payload, { causation_id: request.id }));
        expect(issued.items).to.deep.equal([key]);
        expect(issued.lastSecret).to.deep.equal({ key_id: key.key_id, secret: 'once' });
        const unsolicited = slice.reducer(slice.initial, createEvent(events.CREATED, payload));
        expect(unsolicited.items).to.deep.equal([key]);
        expect(unsolicited.lastSecret).to.equal(null);
        const item = { ...key, name: 'Next', last_used: later };
        const renamed = slice.reducer(issued, createEvent(events.UPDATED, { item: { ...item, success: true } }));
        const loaded = slice.reducer(renamed, createEvent(events.LIST_LOADED, { items: [item], total: 1 }));
        expect(renamed.items).to.deep.equal([item]);
        expect(loaded.items).to.deep.equal([item]);
    });

    it('rejects incomplete and non-UTC records on every path', () => {
        for (const item of [
            { ...key, created_at: undefined }, { ...key, created_at: created_at.slice(0, -1) },
            { ...key, last_used: undefined }, { ...key, last_used: '2026-10-25T04:30:00+03:00' },
        ]) {
            for (const type of [events.CREATED, events.UPDATED, events.LIST_LOADED]) {
                const payload = type === events.LIST_LOADED ? { items: [item], total: 1 } : { item };
                expect(() => slice.reducer(slice.initial, createEvent(type, payload))).to.throw(RangeError);
            }
        }
    });

    it('orders Office saves one microsecond apart and ignores repeats and late titles', () => {
        const docs = documentsOp.slice;
        const item = {
            file_id: 'doc', catalog_id: 'cat', title: 'First', file_category: 'text', file_size: 10,
            created_at, updated_at: created_at, created_by_user_id: 'owner', created_by_display_name: 'Owner',
        };
        const saved = (updated_at: string | undefined, title: string) => createEvent(
            'office/document/saved', { file_id: 'doc', company_id: 'qa', updated_at, title }, { source: 'ws' },
        );
        const loaded = (updated_at: string) => createEvent(documentsOp.events.SUCCEEDED, {
            result: { items: [{ ...item, updated_at }] }, request: { catalog_ids: ['cat'] },
        });
        const previous = docs.reducer(docs.initial, loaded(created_at));
        const state = docs.reducer(previous, saved(later, 'Next'));
        expect(state.items).to.deep.equal([{ ...item, title: 'Next', updated_at: later }]);
        for (const stamp of [later, created_at]) {
            expect(docs.reducer(state, saved(stamp, 'Late'))).to.equal(state);
        }
        expect(docs.reducer(state, loaded(created_at)).items).to.deep.equal(state.items);
        expect(() => docs.reducer(state, loaded('2026-10-25T02:30:00+01:00'))).to.throw(RangeError);
        expect(() => docs.reducer(state, saved(undefined, 'Missing'))).to.throw(RangeError);
    });
});
