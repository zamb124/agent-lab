/** Загрузка файлов сессии flow: refs через platform file upload со spec каноничной формы. */

import { buildFlowSessionFileCreateSpecJson } from '../../utils/file-create-spec.js';
import { resolvePlatformFileRefs } from '../../utils/platform-file-upload.js';
import { flowRecord } from '../components/platform-flow-ui-helpers.js';
import type { FlowUiRecord } from './flow-ui-store.js';

export interface SessionFileUploadOptions {
    baseUrl: string;
    credentials: RequestCredentials;
    flowId: string;
    contextId: string;
    getHeaders?: (() => Promise<Record<string, string>> | Record<string, string>) | undefined;
    onProgress?: ((progress: FlowUiRecord) => void) | undefined;
}

/** Грузит список файлов в Files API и возвращает platform file refs. */
export async function uploadSessionFiles(files: unknown, options: SessionFileUploadOptions): Promise<FlowUiRecord[]> {
    const list = Array.isArray(files) ? files : [];
    if (list.length === 0) return [];
    const headers = typeof options.getHeaders === 'function' ? await options.getHeaders() : {};
    return resolvePlatformFileRefs(list, {
        credentials: options.credentials,
        headers,
        filesApiBase: `${options.baseUrl.replace(/\/+$/, '')}/api/v1/files`,
        buildSpec: () => buildFlowSessionFileCreateSpecJson({ flowId: options.flowId, sessionId: `${options.flowId}:${options.contextId}` }),
        onProgress: (progress) => {
            if (options.onProgress === undefined) return;
            const record = flowRecord(progress);
            if (record === undefined) {
                throw new Error('platform-flow-ui: file progress required');
            }
            options.onProgress(record);
        },
    });
}
