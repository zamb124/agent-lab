/**
 * Office Document Editor Config — JWT и URL для DocsAPI.DocEditor.
 *
 * Backend (`GET /documents/api/v1/documents/{file_id}/editor-config`):
 *   → DocumentOpenConfigResponse (handler + typed payload + capabilities).
 *
 * Используется `<office-document-editor-page>` → `<platform-document-viewer-host>`.
 */

import { createAsyncOp } from '@platform/lib/events/index.js';
import { HttpError, httpRequest } from '@platform/lib/events/http.js';
import { platformNamespaceHeader } from '@platform/lib/utils/platform-namespace-header.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

export const documentEditorConfigOp = createAsyncOp({
    name: 'office/document_editor_config',
    latestResultOnly: true,
    silent: true,
    restMirror: { method: 'GET', path: '/documents/api/v1/documents/:file_id/editor-config' },
    request: async ({ payload, ctx }) => {
        if (!isPlainRecord(payload) || typeof payload.fileId !== 'string' || payload.fileId.length === 0) {
            throw new Error('office/document_editor_config: payload.fileId required');
        }
        const fileId = payload.fileId;
        const namespace = payload.namespace;
        try {
            return await httpRequest({
                method: 'GET',
                url: `/documents/api/v1/documents/${encodeURIComponent(fileId)}/editor-config`,
                headers: platformNamespaceHeader(ctx, typeof namespace === 'string' ? namespace : ''),
            });
        } catch (error) {
            if (error instanceof TypeError || error instanceof SyntaxError) throw new HttpError(error.message, 0, null);
            throw error;
        }
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'office/document_editor_config': typeof documentEditorConfigOp;
    }
}
