/**
 * Единая upload factory платформы → chunked `/{segment}/api/v1/files/uploads`.
 */

import { HttpError } from '../http.js';
import { isPlainRecord } from '../payload.js';
import { createAsyncOp } from './async-op.js';
import { platformNamespaceHeader } from '../../utils/platform-namespace-header.js';
import { uploadPlatformFile } from '../../utils/platform-file-upload.js';

type UploadProgress = (progress: { loaded: number; total: number }) => void;

function isUploadProgress(value: unknown): value is UploadProgress {
    return typeof value === 'function';
}

function uploadProgress(value: unknown, opName: string): UploadProgress | undefined {
    if (value === undefined) return undefined;
    if (!isUploadProgress(value)) {
        throw new Error(`${opName}: payload.onProgress must be a function`);
    }
    return value;
}

export function createPlatformFileCreateOp(config: { name?: string } = {}) {
    const name = typeof config.name === 'string' && config.name.length > 0
        ? config.name
        : 'platform/file_create';

    return createAsyncOp({
        name,
        transport: 'http',
        silent: true,
        // Consumers such as Shop match the operation by spec. File and UI callbacks belong to the request only.
        extraReducer: (state, event, events) => {
            if (event.type !== events.REQUESTED || !isPlainRecord(event.payload)) return state;
            return { ...state, lastRequest: { payload: { spec: event.payload.spec } } };
        },
        request: async ({ payload, ctx }) => {
            if (!isPlainRecord(payload) || !(payload.file instanceof File)) {
                throw new Error(`${name}: payload.file (File) required`);
            }
            const spec = payload.spec;
            if (typeof spec !== 'string' || spec.length === 0) {
                throw new Error(`${name}: payload.spec (JSON FileCreateSpec) required`);
            }
            const signal = payload.signal;
            if (signal !== undefined && !(signal instanceof AbortSignal)) {
                throw new Error('platform/file_create: expected AbortSignal');
            }
            const onProgress = uploadProgress(payload.onProgress, name);
            const namespace = payload.namespace;
            if (namespace !== undefined && (typeof namespace !== 'string' || !namespace.trim())) {
                throw new Error(`${name}: namespace must be a non-empty string`);
            }
            const headers = namespace === undefined ? undefined : platformNamespaceHeader(ctx, namespace);
            try {
                return await uploadPlatformFile({ signal, file: payload.file, spec, onProgress, headers });
            } catch (error) {
                if (error instanceof HttpError) throw error;
                if (signal?.aborted && error === signal.reason) {
                    throw new HttpError('Upload cancelled', 0, { error_code: 'upload_cancelled' });
                }
                if (!(error instanceof Error)) throw error;
                throw new HttpError(error.message, 0, null);
            }
        },
    });
}

export const platformFileCreateOp = createPlatformFileCreateOp();

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'platform/file_create': typeof platformFileCreateOp;
    }
}
