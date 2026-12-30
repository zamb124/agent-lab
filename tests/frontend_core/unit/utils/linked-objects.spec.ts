import { describe, it, expect, vi, afterEach } from 'vitest';
import { serviceObjectUrl, workItemDestinations } from '@platform/lib/utils/linked-objects.js';

describe('Linked services', () => {
    afterEach(() => vi.unstubAllGlobals());

    it('uses the owner route and encodes each identifier as a single segment', () => {
        vi.stubGlobal('window', { location: { hostname: 'company.example.org' } });
        expect(serviceObjectUrl({ kind: 'networkle_entity', id: 'a/b?#' })).toBe('/networkle/entities/a%2Fb%3F%23');
        expect(serviceObjectUrl({ kind: 'flow_session', flowId: 'flow', id: 's1' })).toBe('/flows/flow/session/s1');
        expect(serviceObjectUrl({ kind: 'flow_session', flowId: 'f', branchId: 'a/b', id: 's' }))
            .toBe('/flows/f/branch/a%2Fb/session/s');
        expect(serviceObjectUrl({ kind: 'sync_channel', id: 'sales' })).toBe('/sync/c/sales');
        expect(serviceObjectUrl({kind: 'sync_channel', id: 'sales', messageId: 'a/b?#'})).toBe('/sync/c/sales?message=a%2Fb%3F%23');
        expect(serviceObjectUrl({kind: 'work_queue', id: 'a/b'})).toBe('/worktracker/queues/a%2Fb');
        expect(serviceObjectUrl({ kind: 'stock_location', id: 'west' })).toBe('/stock/locations/west');
        expect(serviceObjectUrl({ kind: 'stock_transfer', id: '1' })).toBe('/stock/transfers/1');
        expect(() => serviceObjectUrl({ kind: 'stock_location', id: '..' })).toThrow(TypeError);
    });

    it('keeps new objects in wire order and suppresses duplicate, self and attached references', () => {
        expect(workItemDestinations('me', [
            { link_kind: 'file', file_id: 'attached' },
            { link_kind: 'work_item', work_item_id: 'me' },
            { link_kind: 'work_item', work_item_id: 'other' },
            { link_kind: 'file', file_id: 'other' },
            { link_kind: 'networkle_entity', entity_id: 'a' },
            { link_kind: 'networkle_entity', entity_id: 'b' },
            { link_kind: 'networkle_entity', entity_id: 'a' },
            { link_kind: 'sync_message', channel_id: 'sales', message_id: 'm1' },
            { link_kind: 'sync_message', channel_id: 'sales', message_id: 'm2' },
        ], [{ file_id: 'attached' }])).toEqual([
            { kind: 'work_item', id: 'other' }, { kind: 'file', id: 'other' },
            { kind: 'networkle_entity', id: 'a' }, { kind: 'networkle_entity', id: 'b' },
            { kind: 'sync_channel', id: 'sales', messageId: 'm1' },
            { kind: 'sync_channel', id: 'sales', messageId: 'm2' },
        ]);
    });

    it('omits unsupported and incomplete destinations instead of guessing links', () => {
        expect(workItemDestinations('task', [
            null, { link_kind: 'networkle_entity', entity_id: ' ' }, { link_kind: 'stock_transfer', transfer_id: '.' },
            { link_kind: 'flow_session', session_id: 'x' }, { link_kind: 'sync_message', message_id: 'x' },
            { link_kind: 'unknown', url: 'https://example.org' }, { link_kind: 'file', file_id: '\ud800' },
        ], [])).toEqual([]);
    });
});
