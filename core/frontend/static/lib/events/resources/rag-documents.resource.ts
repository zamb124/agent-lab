/**
 * Documents — документы внутри RAG namespace.
 *
 * Upload байтов остаётся HTTP (chunked Files + index-file). Остальные
 * команды — WS RPC с тем же `op_*`, что и REST.
 */

import { createAsyncOp } from '@platform/lib/events/index.js';
import { httpRequest } from '@platform/lib/events/http.js';
import { buildRagDocumentFileCreateSpecJson } from '@platform/lib/utils/file-create-spec.js';
import { uploadPlatformFile } from '@platform/lib/utils/platform-file-upload.js';
import { documentStatusResource } from './rag-document-status.resource.js';
import type { EffectCtx } from '../contract.js';
import type { AsyncOpSlice } from '../factories/async-op.js';
import { isPlatformEventType, isPlainRecord } from '../payload.js';
import type {
    IndexFileResponse,
    OffsetPage_RAGDocument_,
    RagDocumentDeleteResult,
} from '../wire/rag.gen.js';

type JsonObject = Record<string, unknown>;

export interface IndexedDocument {
    document_id: string;
    name: string;
    status?: string;
    created_at?: string | null;
    chunks_count?: number | null;
    metadata?: JsonObject;
}

type Page = Pick<OffsetPage_RAGDocument_, 'limit' | 'offset' | 'total'>;

interface Listing {
    page: Page | null;
    query: Partial<Pick<Page, 'limit' | 'offset'>>;
    readers: number;
    requestId: string | null;
    failed: boolean;
    items: readonly IndexedDocument[];
}

interface DocumentSlice extends AsyncOpSlice<OffsetPage_RAGDocument_> {
    lists: Record<string, Listing>;
}

function documentRows(value: unknown): IndexedDocument[] {
    if (!Array.isArray(value)) throw new Error('rag/documents: SUCCEEDED result.items required (array)');
    return value.map(item => {
        if (!isPlainRecord(item) || typeof item.document_id !== 'string' || !item.document_id) {
            throw new Error('rag/documents: document_id required');
        }
        if (typeof item.name !== 'string') throw new Error('rag/documents: document name required');
        return {
            document_id: item.document_id,
            name: item.name,
            status: typeof item.status === 'string' ? item.status : 'processing',
            created_at: typeof item.created_at === 'string' ? item.created_at : null,
            chunks_count: typeof item.chunks_count === 'number' ? item.chunks_count : null,
            metadata: isPlainRecord(item.metadata) ? item.metadata : {},
        };
    });
}

function pageOf(value: unknown): Page {
    if (!isPlainRecord(value) || typeof value.total !== 'number' || value.total < 0
        || typeof value.offset !== 'number' || value.offset < 0 || typeof value.limit !== 'number' || value.limit <= 0) {
        throw new Error('rag/documents: offset page required');
    }
    return { total: value.total, limit: value.limit, offset: value.offset };
}

function refreshActive(ctx: EffectCtx, namespace: string, cause: string, source: 'ws' | 'local') {
    const state = ctx.getState();
    if (!isPlainRecord(state) || !isPlainRecord(state.ragDocuments) || !isPlainRecord(state.ragDocuments.lists)) {
        throw new Error('rag/documents: slice ragDocuments missing');
    }
    const list = documentsResource.selectors.slice(state).lists[namespace];
    if (!list?.readers) return;
    ctx.dispatch(documentsResource.events.REQUESTED, { namespace_id: namespace, ...list.query }, { causation_id: cause, source });
}

function uploadFields(payload: unknown): { namespaceId: string; file: File | Blob; metadata: JsonObject } {
    if (!isPlainRecord(payload) || typeof payload.namespace_id !== 'string' || payload.namespace_id.length === 0) {
        throw new Error('rag/document_upload: payload.namespace_id required');
    }
    const file = payload.file;
    if (!(file instanceof File) && !(file instanceof Blob)) {
        throw new Error('rag/document_upload: payload.file (File|Blob) required');
    }
    if (payload.metadata === undefined) {
        return { namespaceId: payload.namespace_id, file, metadata: {} };
    }
    if (!isPlainRecord(payload.metadata)) {
        throw new Error('rag/document_upload: payload.metadata must be an object');
    }
    return { namespaceId: payload.namespace_id, file, metadata: payload.metadata };
}

function removeNamespaceId(payload: unknown): string {
    if (!isPlainRecord(payload) || typeof payload.namespace_id !== 'string' || payload.namespace_id.length === 0) {
        throw new Error('rag/document_remove: payload.namespace_id required');
    }
    return payload.namespace_id;
}

function requireEventName(name: string | undefined, label: string): string {
    if (name === undefined) {
        throw new Error(`${label} missing`);
    }
    return name;
}

function isIndexFileResponse(value: unknown): value is IndexFileResponse {
    return (
        isPlainRecord(value)
        && typeof value.document_id === 'string'
        && typeof value.task_id === 'string'
        && typeof value.status === 'string'
        && typeof value.file_id === 'string'
    );
}

const listActions = { watch: 'watch', unwatch: 'unwatch' };

export const documentsResource = createAsyncOp<OffsetPage_RAGDocument_, DocumentSlice, typeof listActions>({
    name: 'rag/documents',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'rag/documents/list_requested',
    restMirror: { method: 'GET', path: '/rag/api/v1/namespaces/:namespace_id/documents' },
    actions: listActions,
    extraInitial: { lists: {} },
    extraReducer: (state, event, events) => {
        const { lists } = state;
        const payload = isPlainRecord(event.payload) ? event.payload : {};
        if (event.type === events.SUCCEEDED || event.type === events.FAILED) {
            // The transport returns a causation id for both outcomes, including failures without a namespace.
            const id = event.meta.causation_id;
            const match = id && Object.entries(lists).find(([, list]) => list.requestId === id);
            if (!match) return { ...state, lastResult: null, error: null, busy: Object.values(lists).some(list => !!list.requestId) };
            const [key, current] = match;
            const failed = event.type === events.FAILED;
            const items = failed ? [] : documentRows(isPlainRecord(payload.result) ? payload.result.items : undefined);
            const page = failed ? null : pageOf(payload.result);
            const next = { ...lists, [key]: { ...current, requestId: null, page, items, failed } };
            return { ...state, lists: next, lastResult: null, busy: Object.values(next).some(list => !!list.requestId) };
        }
        const key = payload.namespace_id;
        if (typeof key !== 'string' || !key) {
            if (event.type === events.REQUESTED) throw new Error('rag/documents: REQUESTED payload.namespace_id required');
            return state;
        }
        const current = Object.hasOwn(lists, key) ? lists[key] : undefined;
        if (event.type === events.WATCH) {
            const list = current ? { ...current, readers: current.readers + 1 }
                : { readers: 1, requestId: null, failed: false, page: null, query: {}, items: [] };
            return { ...state, lists: { ...lists, [key]: list } };
        }
        if (!current) return state;
        if (event.type === events.UNWATCH) {
            const next = { ...lists };
            if (current.readers === 1) delete next[key];
            else next[key] = { ...current, readers: current.readers - 1 };
            return { ...state, lists: next, busy: Object.values(next).some(list => !!list.requestId) };
        }
        if (event.type === events.REQUESTED) {
            const query = typeof payload.offset === 'number' && typeof payload.limit === 'number'
                ? { offset: payload.offset, limit: payload.limit } : {};
            return { ...state, lists: { ...lists, [key]: { ...current, query, requestId: event.id, failed: false } } };
        }
        if (!isPlatformEventType(event, 'rag/document/status_updated')) return state;
        const { status, document_id, document_name, chunks_count, error_message } = event.payload;
        const index = current.items.findIndex(item => item.document_id === document_id);
        const previous = current.items[index];
        if (!previous || !status) return state;
        const items = current.items.slice();
        items[index] = {
            ...previous,
            status,
            name: document_name || previous.name,
            chunks_count: chunks_count ?? previous.chunks_count ?? null,
            metadata: { ...previous.metadata, error_message: error_message ?? null },
        };
        return { ...state, lists: { ...lists, [key]: { ...current, items } } };
    },
    extraEffect: (event, ctx) => {
        if (!isPlatformEventType(event, 'rag/document/status_updated')) return false;
        const { status, namespace_id } = event.payload;
        if (namespace_id && (status === 'completed' || status === 'failed')) {
            refreshActive(ctx, namespace_id, event.id, 'ws');
        }
        return true;
    },
});

export const documentUploadOp = createAsyncOp<IndexFileResponse>({
    name: 'rag/document_upload',
    successToastKey: 'rag:toast.document_uploaded',
    errorToastKey: 'rag:toast.document_upload_failed',
    restMirror: {
        method: 'POST',
        path: '/rag/api/v1/namespaces/:namespace_id/documents/index-file',
    },
    request: async ({ payload }) => {
        const fields = uploadFields(payload);
        const spec = buildRagDocumentFileCreateSpecJson({ namespaceId: fields.namespaceId });
        const file =
            fields.file instanceof File
                ? fields.file
                : new File([fields.file], 'document.bin', {
                    type: fields.file.type.length > 0 ? fields.file.type : 'application/octet-stream',
                });
        const fileRecord = await uploadPlatformFile({ file, spec });
        if (!fileRecord || typeof fileRecord.file_id !== 'string') {
            throw new Error('rag/document_upload: file create response.file_id required');
        }
        const result = await httpRequest({
            method: 'POST',
            url: `/rag/api/v1/namespaces/${encodeURIComponent(fields.namespaceId)}/documents/index-file`,
            body: {
                file_id: fileRecord.file_id,
                document_name: file.name,
                metadata: fields.metadata,
            },
        });
        if (!isIndexFileResponse(result)) {
            throw new Error('rag/document_upload: index-file response invalid');
        }
        return result;
    },
    onSuccess: (ctx, result, event) => {
        const { namespaceId } = uploadFields(event.payload);
        refreshActive(ctx, namespaceId, event.id, 'local');
        ctx.dispatch(
            requireEventName(documentStatusResource.events.REQUESTED, 'rag/document_status REQUESTED'),
            { namespace_id: namespaceId, document_id: result.document_id },
            { causation_id: event.id, source: 'local' },
        );
    },
});

export const documentRemoveOp = createAsyncOp<RagDocumentDeleteResult>({
    name: 'rag/document_remove',
    successToastKey: 'rag:toast.document_deleted',
    errorToastKey: 'rag:toast.document_delete_failed',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'rag/documents/remove_requested',
    restMirror: { method: 'DELETE', path: '/rag/api/v1/namespaces/:namespace_id/documents/:document_id' },
    onSuccess: (ctx, _result, event) => {
        refreshActive(ctx, removeNamespaceId(event.payload), event.id, 'local');
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'rag/documents': typeof documentsResource;
        'rag/document_upload': typeof documentUploadOp;
        'rag/document_remove': typeof documentRemoveOp;
    }
}
