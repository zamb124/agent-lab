/**
 * Office Catalogs — каталоги документов внутри namespace.
 *
 * Backend (`/documents/api/v1/catalogs`):
 *   GET    /                       → OfficeCatalogListResponse { items }
 *   GET    /{catalog_id}           → OfficeCatalogDetailResponse
 *   POST   /                       → OfficeCatalogDetailResponse
 *   PATCH  /{catalog_id}           → OfficeCatalogDetailResponse (title? / company_visible?)
 *   DELETE /{catalog_id}           → 204
 *
 * idField — `catalog_id`. Namespace — `PlatformEvent.meta.namespace`.
 *
 * `catalogCreateForm` / `catalogEditForm` — формы для модалок
 * `office.catalog_create` и `office.catalog_edit`.
 */

import {
    createResourceCollection,
    createForm,
} from '@platform/lib/events/index.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { changedOfficeEntry } from '@platform/lib/events/office-entry.js';

export const catalogsResource = createResourceCollection({
    name: 'office/catalogs',
    baseUrl: '/documents/api/v1/catalogs',
    idField: 'catalog_id',
    operations: ['list', 'get', 'create', 'update', 'remove'],
    transport: 'ws',
    wsTimeoutMs: 8_000,
    listQuery: () => ({}),
    latestListOnly: true,
    extraEffect(event, ctx, events) {
        if (event.type !== 'office/entry/changed' || !events.LIST_REQUESTED) return false;
        const state = ctx.getState();
        if (!isPlainRecord(state) || !isPlainRecord(state.auth) || !isPlainRecord(state.auth.user)) return false;
        const entry = changedOfficeEntry(event, state.auth.user.company_id);
        // Notifications contain no catalog names or permissions. Re-read only an active collection.
        if (!entry || (entry.kind === 'document' && !entry.counts_changed)) return false;
        if (!isPlainRecord(state.officeCatalogs) || !state.officeCatalogs.lastListQuery) return false;
        ctx.dispatch(events.LIST_REQUESTED, null, {causation_id: event.id, source: 'local'});
        return true;
    },
    restMirror: {
        list:   { method: 'GET',    path: '/documents/api/v1/catalogs' },
        get:    { method: 'GET',    path: '/documents/api/v1/catalogs/:catalog_id' },
        create: { method: 'POST',   path: '/documents/api/v1/catalogs' },
        update: { method: 'PATCH',  path: '/documents/api/v1/catalogs/:catalog_id' },
        remove: { method: 'DELETE', path: '/documents/api/v1/catalogs/:catalog_id' },
    },
    toastKeys: {
        create: 'documents:toast.catalog_created',
        create_error: 'documents:toast.catalog_create_failed',
        update: 'documents:toast.catalog_updated',
        update_error: 'documents:toast.catalog_update_failed',
        remove: 'documents:toast.catalog_deleted',
        remove_error: 'documents:toast.catalog_delete_failed',
    },
});

export const catalogCreateForm = createForm({
    name: 'office/catalog_create_form',
    schema: {
        parent_catalog_id: {},
        title: {
            required: true,
            minLength: 1,
            maxLength: 128,
            errorKey: 'form.catalog_title_required',
        },
        company_visible: {},
    },
    initial: { title: '', company_visible: true, parent_catalog_id: '' },
    submitEvent: catalogsResource.events.CREATE_REQUESTED,
    buildPayload: (draft) => ({
        title: typeof draft.title === 'string' ? draft.title.trim() : '',
        company_visible: Boolean(draft.company_visible),
        parent_catalog_id: typeof draft.parent_catalog_id === 'string' && draft.parent_catalog_id.length > 0
            ? draft.parent_catalog_id
            : null,
    }),
});

export const catalogEditForm = createForm({
    name: 'office/catalog_edit_form',
    schema: {
        catalog_id: { required: true },
        title: {
            required: true,
            minLength: 1,
            maxLength: 128,
            errorKey: 'form.catalog_title_required',
        },
        company_visible: {},
    },
    initial: { catalog_id: '', title: '', company_visible: false },
    submitEvent: catalogsResource.events.UPDATE_REQUESTED,
    buildPayload: (draft) => ({
        catalog_id: draft.catalog_id,
        title: typeof draft.title === 'string' ? draft.title.trim() : '',
        company_visible: Boolean(draft.company_visible),
    }),
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'office/catalogs': typeof catalogsResource;
        'office/catalog_create_form': typeof catalogCreateForm;
        'office/catalog_edit_form': typeof catalogEditForm;
    }
}
