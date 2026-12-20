/**
 * @vitest-environment node
 *
 * Reducers RAG-фабрик канвы: owner rag/* + slice flows/rag_node_test.
 * События те же, что шина/push.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CoreEvents } from '@platform/lib/events/contract.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { resetFactories } from '../../helpers/factory-fixtures.js';
import * as files from '@platform/lib/utils/platform-file-upload.js';
import * as http from '@platform/lib/events/http.js';
import { documentsResource, documentUploadOp } from '../../../../core/frontend/static/lib/events/resources/rag-documents.resource.js';
import { documentStatusResource } from '../../../../core/frontend/static/lib/events/resources/rag-document-status.resource.js';
import { searchOp } from '../../../../core/frontend/static/lib/events/resources/rag-search.resource.js';
import { flowsRagNodeTestSlice } from '../../../../apps/flows/ui/events/resources/rag-node-test.resource.js';
import { buildCtx, type DispatchedRecord } from '../../helpers/bus-fixtures.js';
import { prop } from '../../helpers/prop.js';
import type { PlatformEvent } from '@platform/lib/events/contract.js';

beforeEach(() => {
    resetFactories();
});
afterEach(() => {
    vi.restoreAllMocks();
});

const ev = (type: string | undefined, payload: unknown, id = 't1'): PlatformEvent => {
    if (type === undefined) throw new Error('ev: event type required');
    return {
        id,
        type,
        payload,
        meta: { ts: 0, source: 'local', causation_id: null, correlation_id: null, trace_id: null },
    };
};

function listedDocument(overrides: Record<string, unknown> = {}) {
    return {
        document_id: 'doc_1',
        name: 'policy.pdf',
        status: 'processing',
        chunks_count: null,
        created_at: '2026-08-01T12:00:00Z',
        metadata: {},
        ...overrides,
    };
}

function watch(key: string, state = documentsResource.slice.initial) {
    return documentsResource.reducer(state, ev(documentsResource.events.WATCH, { namespace_id: key }));
}

function request(key: string, id: string, state = watch(key)) {
    return documentsResource.reducer(state, ev(documentsResource.events.REQUESTED, { namespace_id: key }, id));
}

function reply(id: string, items: unknown[]) {
    const result = ev(documentsResource.events.SUCCEEDED, { result: { items, total: items.length, limit: 100, offset: 0 } });
    return { ...result, meta: { ...result.meta, causation_id: id } };
}

describe('rag/document_upload', () => {
    it('queues indexing once, passes metadata to RAG and refreshes the pending list before a push', async () => {
        const upload = vi.spyOn(files, 'uploadPlatformFile').mockResolvedValue({ file_id: 'doc_1' });
        const index = vi.spyOn(http, 'httpRequest').mockResolvedValue({
            file_id: 'doc_1', document_id: 'doc_1', status: 'pending', task_id: 't1',
        });
        const dispatched: DispatchedRecord[] = [];
        const metadata = { topic: 'returns' };
        const file = new File(['policy'], 'policy.txt');
        await documentUploadOp.effect(
            ev(documentUploadOp.events.REQUESTED, { namespace_id: 'sales', file, metadata }),
            buildCtx(() => ({ ragDocuments: watch('support', watch('sales')) }), dispatched),
        );
        expect(upload).toHaveBeenCalledTimes(1);
        expect(JSON.parse(upload.mock.calls[0]![0].spec)).toEqual({
            source_kind: 'rag_document', source_ref: { namespace_id: 'sales' }, retention: { kind: 'rag_document' },
            post_create: { is_public: false },
        });
        expect(index).toHaveBeenCalledTimes(1);
        expect(index).toHaveBeenCalledWith({
            method: 'POST', url: '/rag/api/v1/namespaces/sales/documents/index-file',
            body: { file_id: 'doc_1', document_name: file.name, metadata },
        });
        expect(dispatched.filter(e => e.type === documentsResource.events.REQUESTED).map(e => e.payload))
            .toEqual([{ namespace_id: 'sales' }]);
        expect(dispatched.find(e => e.type === documentStatusResource.events.REQUESTED)?.payload)
            .toEqual({ namespace_id: 'sales', document_id: 'doc_1' });
    });
});

describe('rag/documents extraReducer', () => {
    it('keeps parallel namespaces separate, including out-of-order completions and errors', () => {
        const a = request('support', 'a');
        const both = request('sales', 'b', watch('sales', a));
        const refreshed = request('support', 'next', both);
        const done = documentsResource.reducer(refreshed, reply('next', [listedDocument()]));
        expect(done.busy).toBe(true);
        expect(done.lists.support?.items[0]?.name).toBe('policy.pdf');
        const stale = documentsResource.reducer(done, reply('a', [listedDocument({ name: 'old' })]));
        expect(stale.lists).toBe(done.lists);
        const failed = ev(documentsResource.events.FAILED, { message: 'denied' });
        const next = documentsResource.reducer(stale, { ...failed, meta: { ...failed.meta, causation_id: 'b' } });
        expect(next.lists.sales).toMatchObject({ failed: true, items: [], requestId: null });
        expect(next.lists.support).toBe(done.lists.support);
        expect(next.busy).toBe(false);
    });

    it('ignores a late reply after the last reader leaves and a new reader opens the same name', () => {
        const opened = watch('sales', request('sales', 'old'));
        const leave = ev(documentsResource.events.UNWATCH, { namespace_id: 'sales' });
        const single = documentsResource.reducer(opened, leave);
        expect(single.lists.sales?.readers).toBe(1);
        const closed = documentsResource.reducer(single, leave);
        expect(closed.lists).toEqual({});
        const reopened = request('sales', 'fresh', watch('sales', closed));
        expect(documentsResource.reducer(reopened, reply('old', [listedDocument()])).lists).toBe(reopened.lists);
    });

    it('rejects invalid requests and malformed responses', () => {
        expect(() => documentsResource.reducer(documentsResource.slice.initial, ev(documentsResource.events.REQUESTED, {}))).toThrow(/namespace_id required/);
        const pending = request('sales', 'r');
        expect(() => documentsResource.reducer(pending, { ...reply('r', []), payload: { result: {} } })).toThrow(/result.items required/);
        expect(() => documentsResource.reducer(pending, reply('r', [{ document_id: 'doc' }]))).toThrow(/document name required/);
    });

    it('patches the matching row and retains it throughout a terminal refresh', () => {
        const listed = documentsResource.reducer(request('support', 'req'), reply('req', [
            listedDocument({ chunks_count: 2 }), listedDocument({ document_id: 'doc_2' }),
        ]));
        const next = documentsResource.reducer(listed, ev('rag/document/status_updated', {
            document_id: 'doc_1', namespace_id: 'support', status: 'completed', document_name: 'policy-v2.pdf', chunks_count: 7,
        }));
        expect(next.lists.support?.items[0]).toMatchObject({ name: 'policy-v2.pdf', status: 'completed', chunks_count: 7 });
        expect(next.lists.support?.items[1]).toBe(listed.lists.support?.items[1]);
        expect(request('support', 'refresh', next).lists.support?.items).toBe(next.lists.support?.items);
    });

    it('ignores unknown documents, absent namespace and pushes for other namespaces', () => {
        const listed = documentsResource.reducer(request('support', 'req'), reply('req', [listedDocument()]));
        for (const [namespace_id, document_id] of [['another', 'doc_1'], ['support', 'missing'], ['', 'doc_1']]) {
            expect(documentsResource.reducer(listed, ev('rag/document/status_updated', {
                namespace_id, document_id, status: 'failed', error_message: 'split failed',
            }))).toBe(listed);
        }
    });
});

describe('rag/documents extraEffect', () => {
    it('reloads the list on terminal push for the loaded namespace', async () => {
        const dispatched: DispatchedRecord[] = [];
        const ctx = buildCtx(() => ({ ragDocuments: watch('kb-support') }), dispatched);
        await documentsResource.effect(
            ev('rag/document/status_updated', { document_id: 'doc_1', namespace_id: 'kb-support', status: 'completed' }, 'push_1'),
            ctx,
        );
        expect(dispatched).toEqual([
            {
                type: documentsResource.events.REQUESTED,
                payload: { namespace_id: 'kb-support' },
                meta: { causation_id: 'push_1', source: 'ws' },
            },
        ]);
    });

    it('preserves a later page on terminal push', async () => {
        const dispatched: DispatchedRecord[] = [];
        const pending = documentsResource.reducer(watch('docs'), ev(documentsResource.events.REQUESTED, {
            namespace_id: 'docs', offset: 100, limit: 100,
        }));
        await documentsResource.effect(ev('rag/document/status_updated', {
            document_id: 'doc_1', namespace_id: 'docs', status: 'completed',
        }), buildCtx(() => ({ ragDocuments: pending }), dispatched));
        expect(dispatched[0]?.payload).toEqual({ namespace_id: 'docs', limit: 100, offset: 100 });
    });

    it('reloads on failed terminal status', async () => {
        const dispatched: DispatchedRecord[] = [];
        const ctx = buildCtx(() => ({ ragDocuments: watch('kb-support') }), dispatched);
        await documentsResource.effect(
            ev('rag/document/status_updated', { document_id: 'doc_1', namespace_id: 'kb-support', status: 'failed' }, 'push_2'),
            ctx,
        );
        expect(dispatched).toHaveLength(1);
        expect(prop(dispatched[0]?.payload, 'namespace_id')).toBe('kb-support');
    });

    it('does not reload processing push', async () => {
        const dispatched: DispatchedRecord[] = [];
        const ctx = buildCtx(() => ({ ragDocuments: watch('kb-support') }), dispatched);
        await documentsResource.effect(
            ev('rag/document/status_updated', { document_id: 'doc_1', namespace_id: 'kb-support', status: 'processing' }, 'push_3'),
            ctx,
        );
        expect(dispatched).toEqual([]);
    });

    it('does not reload a different loaded namespace', async () => {
        const dispatched: DispatchedRecord[] = [];
        const ctx = buildCtx(() => ({ ragDocuments: watch('kb-other') }), dispatched);
        await documentsResource.effect(
            ev('rag/document/status_updated', { document_id: 'doc_1', namespace_id: 'kb-support', status: 'completed' }, 'push_4'),
            ctx,
        );
        expect(dispatched).toEqual([]);
    });

    it('throws when the documents slice is missing', async () => {
        const ctx = buildCtx(() => ({}));
        await expect(documentsResource.effect(
            ev('rag/document/status_updated', { document_id: 'doc_1', namespace_id: 'kb-support', status: 'completed' }, 'push_5'),
            ctx,
        )).rejects.toThrow(/slice ragDocuments missing/);
    });
});

describe('rag/document_status extraReducer', () => {
    it('ignores non-push events and invalid payload', () => {
        const initial = documentStatusResource.slice.initial;
        expect(documentStatusResource.reducer(initial, ev(documentStatusResource.events.REQUESTED, { namespace_id: 'kb-support', document_id: 'doc_1' }))).toMatchObject({ busy: true });
        expect(documentStatusResource.reducer(initial, ev('rag/document/status_updated', null))).toBe(initial);
        expect(documentStatusResource.reducer(initial, ev('rag/document/status_updated', { document_id: '', status: 'completed' }))).toBe(initial);
    });

    it('writes lastResult from push', () => {
        const next = documentStatusResource.reducer(documentStatusResource.slice.initial, ev('rag/document/status_updated', {
                document_id: 'doc_1',
                namespace_id: 'kb-support',
                status: 'failed',
                document_name: 'broken.pdf',
                error_message: 'embed failed',
                chunks_count: 0,
            }, 'push_1'));
        expect(next.busy).toBe(false);
        expect(next.error).toBeNull();
        expect(next.lastResult).toEqual({
            document_id: 'doc_1',
            status: 'failed',
            document_name: 'broken.pdf',
            error_message: 'embed failed',
            chunks_count: 0,
            namespace_id: 'kb-support',
        });
    });

    it('onSuccess toast for completed and failed status RPC', async () => {
        const spy = vi.spyOn(platformWs, 'request').mockResolvedValueOnce({
            status: 'completed',
            document_name: 'ok.pdf',
        });
        const dispatched: DispatchedRecord[] = [];
        await documentStatusResource.effect(
            ev(documentStatusResource.events.REQUESTED, { namespace_id: 'kb-support', document_id: 'doc_1' }, 'st1'),
            buildCtx(() => ({}), dispatched),
        );
        expect(dispatched.some((event) => (
            event.type === CoreEvents.UI_TOAST_SHOW
            && prop(event.payload, 'i18n_key') === 'rag:toast.document_processed'
        ))).toBe(true);

        spy.mockResolvedValueOnce({ status: 'failed', document_name: 'bad.pdf' });
        const failedDispatch: DispatchedRecord[] = [];
        await documentStatusResource.effect(
            ev(documentStatusResource.events.REQUESTED, { namespace_id: 'kb-support', document_id: 'doc_2' }, 'st2'),
            buildCtx(() => ({}), failedDispatch),
        );
        expect(failedDispatch.some((event) => (
            event.type === CoreEvents.UI_TOAST_SHOW
            && prop(event.payload, 'i18n_key') === 'rag:toast.document_process_failed'
        ))).toBe(true);
    });
});

describe('flows/rag_node_test slice', () => {
    it('rejects a missing nodeId', () => {
        expect(() => flowsRagNodeTestSlice.reducer(flowsRagNodeTestSlice.slice.initial, ev('flows/rag_node_test/query_set', { query: 'hello' }))).toThrow(/payload.nodeId required/);
    });

    it('rejects a non-string query', () => {
        expect(() => flowsRagNodeTestSlice.reducer(flowsRagNodeTestSlice.slice.initial, ev('flows/rag_node_test/query_set', { nodeId: 'n1', query: 12 }))).toThrow(/payload.query string required/);
    });

    it('overwrites query for the same node and isolates other nodes', () => {
        const first = flowsRagNodeTestSlice.reducer(flowsRagNodeTestSlice.slice.initial, ev('flows/rag_node_test/query_set', { nodeId: 'n1', query: 'alpha' }));
        const second = flowsRagNodeTestSlice.reducer(first, ev('flows/rag_node_test/query_set', { nodeId: 'n2', query: 'beta' }));
        const third = flowsRagNodeTestSlice.reducer(second, ev('flows/rag_node_test/query_set', { nodeId: 'n1', query: 'gamma' }));
        expect(third.queryByNodeId).toEqual({ n1: 'gamma', n2: 'beta' });
    });

    it('keys search result and error by bindSearch nodeId', () => {
        const bound = flowsRagNodeTestSlice.reducer(flowsRagNodeTestSlice.slice.initial, ev('flows/rag_node_test/search_bind', { nodeId: 'rag_node' }));
        expect(bound.lastNodeId).toBe('rag_node');
        expect(bound.errorByNodeId.rag_node).toBeNull();

        const hits = {
            results: [
                {
                    document_name: 'policy.pdf',
                    content: 'return window is 14 days',
                    score: 0.91,
                    page_label: '3',
                },
            ],
        };
        const succeeded = flowsRagNodeTestSlice.reducer(bound, ev(searchOp.events.SUCCEEDED, { result: hits }, 'ok_1'));
        expect(succeeded.resultByNodeId.rag_node).toEqual(hits);
        expect(succeeded.errorByNodeId.rag_node).toBeNull();
    });

    it('FAILED stores the message for lastNodeId and keeps the previous hit list', () => {
        const withHits = {
            ...flowsRagNodeTestSlice.slice.initial,
            lastNodeId: 'rag_node',
            resultByNodeId: { rag_node: { results: [{ document_name: 'a', content: 'x', score: 1 }] } },
            errorByNodeId: { rag_node: null },
        };
        const failed = flowsRagNodeTestSlice.reducer(withHits, ev(searchOp.events.FAILED, { message: 'namespace missing' }, 'fail_1'));
        expect(prop(prop(failed, 'errorByNodeId'), 'rag_node')).toBe('namespace missing');
        expect(prop(prop(prop(failed, 'resultByNodeId'), 'rag_node'), 'results')).toHaveLength(1);
    });

    it('ignores search events before bindSearch', () => {
        const next = flowsRagNodeTestSlice.reducer(flowsRagNodeTestSlice.slice.initial, ev(searchOp.events.SUCCEEDED, { result: { results: [] } }, 'ok_1'));
        expect(next.resultByNodeId).toEqual({});
        expect(next.lastNodeId).toBeNull();
    });
});
