/**
 * Общие типы и wire-гарды Documents explorer — wire-модель и slice
 * `office/documents`. Leaf: resources и pages/components импортируют отсюда,
 * чтобы pages/modals не зависели от `events/resources/*` напрямую.
 */

import type { PlatformEvent } from '@platform/lib/events/contract.js';
import { isPlatformEventType } from '@platform/lib/events/payload.js';
import { getActivePlatformNamespaceName } from '@platform/lib/utils/platform-namespace.js';
import { isJsonObject } from '@platform/lib/utils/json-object.js';
import type { AsyncOpSlice } from '@platform/lib/events/factories/async-op.js';
import type { OfficeDocumentItem } from '@platform/lib/events/wire/office.gen.js';

export type { OfficeDocumentItem };

export function changedOfficeEntry(event: PlatformEvent, company: unknown) {
    if (!isPlatformEventType(event, 'office/entry/changed')) return null;
    const {company_id, namespace, kind, entry_id} = event.payload;
    if (!company_id || company_id !== company || namespace !== getActivePlatformNamespaceName(company_id)
        || typeof entry_id !== 'string' || !entry_id || (kind !== 'document' && kind !== 'catalog')) return null;
    return event.payload;
}

export function isOfficeDocumentItem(value: unknown): value is OfficeDocumentItem {
    return isJsonObject(value)
        && typeof value.file_id === 'string'
        && typeof value.catalog_id === 'string'
        && typeof value.title === 'string';
}

/** Transient view state. Never persist it with the recent file IDs. */
export interface EditorOrigin {
    fileId: string;
    companyId: string;
    namespace: string;
    catalogId: string | null;
    routeKey: 'documents_list' | 'documents_recent';
    offset: number;
}

export interface DocumentsSlice extends AsyncOpSlice {
    items?: OfficeDocumentItem[] | undefined;
    loadedCatalogIds?: string[] | undefined;
    activeCatalogId?: string | null | undefined;
    filterCatalogIds?: string[] | undefined;
    selectedFileId?: string | null | undefined;
    selectedCatalogId?: string | null | undefined;
    selectedFileIds: string[];
    editorOrigin: EditorOrigin | null;
    expandedCatalogIds?: string[] | undefined;
    recentFileIds?: string[] | undefined;
    starredFileIds?: string[] | undefined;
    searchQuery?: string | undefined;
    searchMode?: string | undefined;
    sortKey?: string | undefined;
    sortDir?: string | undefined;
    [key: string]: unknown;
}

export function normalizeCatalogIds(raw: unknown): string[] {
    if (!Array.isArray(raw)) {
        throw new Error('documents: payload.catalog_ids (array) required');
    }
    const ids: string[] = [];
    const seen = new Set<string>();
    for (const id of raw) {
        const v = typeof id === 'string' ? id.trim() : '';
        if (v.length === 0) continue;
        if (seen.has(v)) continue;
        seen.add(v);
        ids.push(v);
    }
    if (ids.length === 0) {
        throw new Error('documents: payload.catalog_ids must contain at least one non-empty id');
    }
    return ids;
}

export function buildDocumentsListPayload(docState: DocumentsSlice, catalogIds: unknown) {
    const ids = normalizeCatalogIds(catalogIds);
    const query = typeof docState.searchQuery === 'string' ? docState.searchQuery.trim() : '';
    return {
        catalog_ids: ids,
        q: query.length > 0 ? query : null,
        sort: docState.sortKey,
        order: docState.sortDir,
    };
}
