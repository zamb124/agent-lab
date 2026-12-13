/** Opening a platform file is scoped to the nearest document workspace. */
import { hasPlatformBus, getPlatformBus } from '../events/bus-singleton.js';
import { FILES_EVENTS } from '../events/reducers/files.js';
import { buildPlatformFileDownloadUrl, platformFileIdFromDownloadUrl } from './platform-files-url.js';

export function requestDocumentPanel(origin: EventTarget, fileId: string, name: unknown): boolean {
    return !origin.dispatchEvent(new CustomEvent('platform-document-request', {
        bubbles: true, composed: true, cancelable: true, detail: { fileId, name },
    }));
}

function openExternal(url: string): void {
    if (typeof window === 'undefined' || typeof window.open !== 'function') {
        throw new Error('openSessionFile: window.open unavailable');
    }
    const destination = new URL(url, window.location.href);
    if (destination.protocol !== 'https:' && destination.protocol !== 'http:') {
        throw new Error('flow-ui: unsupported file URL');
    }
    window.open(destination.href, '_blank', 'noopener,noreferrer');
}

export function openSessionFile(origin: EventTarget, fileRef: Record<string, unknown> | null | undefined, source = 'flow_ui_session'): void {
    if (!fileRef || typeof fileRef !== 'object') {
        throw new Error('openSessionFile: FileRef object required');
    }
    const url = typeof fileRef.url === 'string' ? fileRef.url.trim() : '';
    let fileId = typeof fileRef.file_id === 'string' ? fileRef.file_id.trim() : '';
    if (fileId === '' && url !== '') {
        fileId = platformFileIdFromDownloadUrl(url);
    }
    if (fileId === '') {
        if (url !== '') {
            openExternal(url);
            return;
        }
        const name = typeof fileRef.original_name === 'string' ? fileRef.original_name : '?';
        throw new Error(`openSessionFile: file_id or url required (${name})`);
    }
    const file: Record<string, unknown> = { ...fileRef, file_id: fileId };
    if (requestDocumentPanel(origin, fileId, fileRef.original_name)) return;
    if (hasPlatformBus()) {
        getPlatformBus().dispatch(FILES_EVENTS.OPEN_REQUESTED, {
            file,
            source: typeof source === 'string' && source !== '' ? source : 'flow_ui_session',
        });
        return;
    }
    openExternal(url !== '' ? url : buildPlatformFileDownloadUrl(fileId, { routeSegment: 'flows' }));
}
