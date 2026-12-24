/**
 * Вложения — файлы, прикреплённые к сущностям NETWORKLE.
 *
 * Байты: uploadPlatformFile (chunked Files API) — HTTP.
 * Привязка / список / удаление — `networkle/attachments/*_requested`.
 */

import { createAsyncOp } from '@platform/lib/events/index.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { httpRequest } from '@platform/lib/events/http.js';
import { uploadPlatformFile } from '@platform/lib/utils/platform-file-upload.js';
import { buildNetworkleEntityFileCreateSpecJson } from '@platform/lib/utils/file-create-spec.js';

function uploadFields(payload: unknown): { entityId: string; entityType: string; entityTitle: string | undefined; file: File } {
    if (!isPlainRecord(payload)) {
        throw new Error('attachmentUploadOp: { entity_id, file: File } required');
    }
    const entityId = payload.entity_id;
    const file = payload.file;
    if (typeof entityId !== 'string' || !(file instanceof File)) {
        throw new Error('attachmentUploadOp: { entity_id, file: File } required');
    }
    const entityType = payload.entity_type;
    if (typeof entityType !== 'string' || entityType.length === 0) {
        throw new Error('attachmentUploadOp: payload.entity_type required');
    }
    const entityTitle = payload.entity_title;
    return {
        entityId,
        entityType,
        entityTitle: typeof entityTitle === 'string' ? entityTitle : undefined,
        file,
    };
}

export const attachmentsListOp = createAsyncOp({
    name: 'networkle/attachments_list',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/attachments/list_requested',
    restMirror: { method: 'GET', path: '/networkle/api/v1/entities/:entity_id/attachments' },
});

export const attachmentUploadOp = createAsyncOp({
    name: 'networkle/attachment_upload',
    successToastKey: 'networkle:toast.attachment.uploaded',
    errorToastKey: 'networkle:toast.attachment.upload_failed',
    restMirror: { method: 'POST', path: '/networkle/api/v1/entities/:entity_id/attachments' },
    request: async ({ payload }) => {
        const fields = uploadFields(payload);
        const uploaded = await uploadPlatformFile({
            file: fields.file,
            spec: buildNetworkleEntityFileCreateSpecJson({
                entityId: fields.entityId,
                entityType: fields.entityType,
                entityTitle: fields.entityTitle,
            }),
        });
        if (typeof uploaded.file_id !== 'string' || uploaded.file_id.length === 0) {
            throw new Error('attachmentUploadOp: upload result.file_id required');
        }
        return await httpRequest({
            method: 'POST',
            url: `/networkle/api/v1/entities/${encodeURIComponent(fields.entityId)}/attachments`,
            body: { file_id: uploaded.file_id },
        });
    },
});

export const attachmentDeleteOp = createAsyncOp({
    name: 'networkle/attachment_delete',
    successToastKey: 'networkle:toast.attachment.removed',
    errorToastKey: 'networkle:toast.attachment.remove_failed',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/attachments/remove_requested',
    restMirror: { method: 'DELETE', path: '/networkle/api/v1/entities/:entity_id/attachments/:attachment_id' },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'networkle/attachments_list': typeof attachmentsListOp;
        'networkle/attachment_upload': typeof attachmentUploadOp;
        'networkle/attachment_delete': typeof attachmentDeleteOp;
    }
}
