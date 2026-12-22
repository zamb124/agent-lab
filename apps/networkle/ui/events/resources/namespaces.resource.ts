/**
 * Namespaces — пространства NETWORKLE компании.
 *
 * Backend (`/networkle/api/v1/namespaces`):
 *   GET    /                    → OffsetPage[NamespaceResponse]
 *   POST   /                    → NamespaceResponse
 *   PUT    /{name}              → NamespaceResponse
 *   GET    /{name}/editability  → NamespaceEditabilityResponse
 *
 * `update` не входит в operations: createResourceCollection шлёт PATCH, а NETWORKLE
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
import { namespaceNamePattern } from '../../_helpers/namespace-name.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

const NAMESPACE_UPDATE_SUCCEEDED = 'networkle/namespace_update/succeeded';


export const namespacesResource = createResourceCollection({
    name: 'networkle/namespaces',
    baseUrl: '/networkle/api/v1/namespaces',
    idField: 'name',
    operations: ['list', 'create'],
    transport: 'ws',
    wsTimeoutMs: 8_000,
    listFetchAllPages: true,
    toastKeys: {
        create: 'networkle:toast.namespace.created',
        create_error: 'networkle:toast.namespace.create_failed',
    },
    extraReducer: (state, event) => {
        if (event.type !== NAMESPACE_UPDATE_SUCCEEDED) {
            return state;
        }
        const payload = event.payload;
        if (!isPlainRecord(payload)) {
            throw new Error('networkle/namespaces: update payload must be an object');
        }
        const namespace = payload.result;
        if (!isPlainRecord(namespace) || typeof namespace.name !== 'string') {
            return state;
        }
        return upsertItem(state, namespace, 'name');
    },
});

export const namespaceUpdateOp = createAsyncOp({
    name: 'networkle/namespace_update',
    successToastKey: 'networkle:toast.namespace.updated',
    errorToastKey: 'networkle:toast.namespace.update_failed',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/namespaces/update_requested',
    restMirror: { method: 'PUT', path: '/networkle/api/v1/namespaces/:namespace_name' },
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
    name: 'networkle/namespace_editability',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/namespaces/editability_requested',
    restMirror: { method: 'GET', path: '/networkle/api/v1/namespaces/:namespace_name/editability' },
});

export const namespaceEnsureOp = createAsyncOp({
    name: 'networkle/namespace_ensure',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/namespaces/ensure_requested',
    restMirror: { method: 'POST', path: '/networkle/api/v1/namespaces/ensure' },
});

export const namespaceCreateForm = createForm({
    name: 'networkle/namespace_create_form',
    schema: {
        template_id: {
            required: true,
            errorKey: 'namespace_modal.err_template_required',
        },
        name: {
            required: true,
            maxLength: 64,
            pattern: namespaceNamePattern,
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
    name: 'networkle/namespace_edit_form',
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
        'networkle/namespaces': typeof namespacesResource;
        'networkle/namespace_update': typeof namespaceUpdateOp;
        'networkle/namespace_editability': typeof namespaceEditabilityOp;
        'networkle/namespace_ensure': typeof namespaceEnsureOp;
        'networkle/namespace_create_form': typeof namespaceCreateForm;
        'networkle/namespace_edit_form': typeof namespaceEditForm;
    }
}
