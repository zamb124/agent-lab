/**
 * Список интеграций namespace (манифест с бэкенда).
 */

import { createAsyncOp } from '@platform/lib/events/index.js';

export const namespaceIntegrationsListOp = createAsyncOp({
    name: 'networkle/namespace_integrations_list',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/namespace_integrations/list_requested',
    restMirror: {
        method: 'GET',
        path: '/networkle/api/v1/namespaces/:namespace_name/integrations',
    },
});

export const namespaceIntegrationAuthorizeOp = createAsyncOp({
    name: 'networkle/namespace_integration_authorize',
    readOnly: false, // Starts OAuth authorization.
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/namespace_integrations/authorize_requested',
    restMirror: {
        method: 'GET',
        path: '/networkle/api/v1/namespaces/:namespace_name/integrations/:provider/authorize',
    },
});

export const namespaceIntegrationEntitiesSyncOp = createAsyncOp({
    name: 'networkle/namespace_integration_entities_sync',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/namespace_integrations/sync_requested',
    restMirror: {
        method: 'POST',
        path: '/networkle/api/v1/namespaces/:namespace_name/integrations/:provider/sync',
    },
});

export const namespaceIntegrationAutoSyncOp = createAsyncOp({
    name: 'networkle/namespace_integration_auto_sync',
    successToastKey: 'networkle:toast.integration_auto_sync.saved',
    errorToastKey: 'networkle:toast.integration_auto_sync.failed',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/namespace_integrations/auto_sync_requested',
    restMirror: {
        method: 'PATCH',
        path: '/networkle/api/v1/namespaces/:namespace_name/integrations/:provider/auto-sync',
    },
});

export const namespaceIntegrationAutoNoteAiOp = createAsyncOp({
    name: 'networkle/namespace_integration_auto_note_ai',
    successToastKey: 'networkle:toast.integration_auto_note_ai.saved',
    errorToastKey: 'networkle:toast.integration_auto_note_ai.failed',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/namespace_integrations/auto_note_ai_requested',
    restMirror: {
        method: 'PATCH',
        path: '/networkle/api/v1/namespaces/:namespace_name/integrations/:provider/auto-note-ai-analyze',
    },
});

export const namespaceIntegrationCustomFieldsSyncOp = createAsyncOp({
    name: 'networkle/namespace_integration_custom_fields_sync',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/namespace_integrations/custom_fields_sync_requested',
    restMirror: {
        method: 'POST',
        path: '/networkle/api/v1/namespaces/:namespace_name/integrations/:provider/custom_fields/sync',
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'networkle/namespace_integrations_list': typeof namespaceIntegrationsListOp;
        'networkle/namespace_integration_authorize': typeof namespaceIntegrationAuthorizeOp;
        'networkle/namespace_integration_entities_sync': typeof namespaceIntegrationEntitiesSyncOp;
        'networkle/namespace_integration_auto_sync': typeof namespaceIntegrationAutoSyncOp;
        'networkle/namespace_integration_auto_note_ai': typeof namespaceIntegrationAutoNoteAiOp;
        'networkle/namespace_integration_custom_fields_sync': typeof namespaceIntegrationCustomFieldsSyncOp;
    }
}
