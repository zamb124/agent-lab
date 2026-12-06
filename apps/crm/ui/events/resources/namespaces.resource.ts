/**
 * Namespaces — пространства CRM компании.
 *
 * Backend (`/crm/api/v1/namespaces`):
 *   GET    /                    → OffsetPage[NamespaceResponse]
 *   POST   /                    → NamespaceResponse
 *   PUT    /{name}              → NamespaceResponse
 *   GET    /{name}/editability  → NamespaceEditabilityResponse
 *
 * `update` не входит в operations: createResourceCollection шлёт PATCH, а CRM
 * принимает PUT — поэтому редактирование собирается отдельным
 * `namespaceUpdateOp` (createAsyncOp с явным PUT).
 *
 * idField — `name` (namespace.name уникален в пределах company_id).
 */

import {
    createResourceCollection,
    createAsyncOp,
    createForm,
    rerunLastRequest,
    upsertItem,
} from '@platform/lib/events/index.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

const NAMESPACE_UPDATE_SUCCEEDED = 'crm/namespace_update/succeeded';

const NAMESPACE_NAME_PATTERN = /^[a-z][a-z0-9_]*$/;

export const namespacesResource = createResourceCollection({
    name: 'crm/namespaces',
    baseUrl: '/crm/api/v1/namespaces',
    idField: 'name',
    operations: ['list', 'create'],
    transport: 'ws',
    wsTimeoutMs: 8_000,
    listQuery: () => ({ limit: 200, offset: 0 }),
    toastKeys: {
        create: 'crm:toast.namespace.created',
        create_error: 'crm:toast.namespace.create_failed',
    },
    extraReducer: (state, event) => {
        if (event.type !== NAMESPACE_UPDATE_SUCCEEDED) {
            return state;
        }
        const payload = event.payload;
        if (!isPlainRecord(payload)) {
            throw new Error('crm/namespaces: update payload must be an object');
        }
        const namespace = payload.result;
        if (!isPlainRecord(namespace) || typeof namespace.name !== 'string') {
            return state;
        }
        return upsertItem(state, namespace, 'name');
    },
});

export const namespaceUpdateOp = createAsyncOp({
    name: 'crm/namespace_update',
    successToastKey: 'crm:toast.namespace.updated',
    errorToastKey: 'crm:toast.namespace.update_failed',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'crm/namespaces/update_requested',
    restMirror: { method: 'PUT', path: '/crm/api/v1/namespaces/:namespace_name' },
    // allowed_type_ids меняют редактируемость: открытая editability перечитывается фабрикой.
    onSuccess: (ctx, result) => {
        rerunLastRequest(ctx, namespaceEditabilityOp, {
            when: (request) => {
                if (!isPlainRecord(request) || !isPlainRecord(result)) return false;
                const requestName = request.name;
                const resultName = result.name;
                return typeof requestName === 'string' && requestName === resultName;
            },
        });
    },
});

export const namespaceEditabilityOp = createAsyncOp({
    name: 'crm/namespace_editability',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'crm/namespaces/editability_requested',
    restMirror: { method: 'GET', path: '/crm/api/v1/namespaces/:namespace_name/editability' },
});

export const namespaceEnsureOp = createAsyncOp({
    name: 'crm/namespace_ensure',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'crm/namespaces/ensure_requested',
    restMirror: { method: 'POST', path: '/crm/api/v1/namespaces/ensure' },
});

export const namespaceCreateForm = createForm({
    name: 'crm/namespace_create_form',
    schema: {
        template_id: {
            required: true,
            errorKey: 'namespace_modal.err_template_required',
        },
        name: {
            required: true,
            maxLength: 64,
            pattern: NAMESPACE_NAME_PATTERN,
            errorKey: 'namespace_modal.err_name_invalid',
        },
        description: {
            maxLength: 1024,
        },
    },
    initial: { template_id: '', name: '', description: '' },
    submitEvent: namespacesResource.events.CREATE_REQUESTED,
    buildPayload: (draft) => {
        const trimmed_description = typeof draft.description === 'string'
            ? draft.description.trim()
            : '';
        return {
            template_id: draft.template_id,
            name: (draft.name as string).trim(),
            description: trimmed_description.length === 0 ? null : trimmed_description,
        };
    },
});

export const namespaceEditForm = createForm({
    name: 'crm/namespace_edit_form',
    schema: {
        name: {
            required: true,
            errorKey: 'namespace_modal.err_name_required',
        },
        description: {
            maxLength: 1024,
        },
    },
    initial: { name: '', description: '' },
    submitEvent: namespaceUpdateOp.events.REQUESTED,
    buildPayload: (draft) => {
        const trimmed_description = typeof draft.description === 'string'
            ? draft.description.trim()
            : '';
        return {
            name: draft.name,
            description: trimmed_description.length === 0 ? null : trimmed_description,
        };
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'crm/namespaces': typeof namespacesResource;
        'crm/namespace_update': typeof namespaceUpdateOp;
        'crm/namespace_editability': typeof namespaceEditabilityOp;
        'crm/namespace_ensure': typeof namespaceEnsureOp;
        'crm/namespace_create_form': typeof namespaceCreateForm;
        'crm/namespace_edit_form': typeof namespaceEditForm;
    }
}
