/**
 * Open a session FileRef via platform.file_viewer (documents editor-config).
 * SPA/host with PlatformApp bus → FILES_EVENTS.OPEN_REQUESTED.
 * Standalone embed without bus → download URL in a new tab.
 *
 * FileRef канонично существует в двух формах (core/files/file_ref.py):
 * платформенный файл с file_id открывается во viewer; внешний url-only ref —
 * прямым открытием url. Если file_id потерян в транзите, но url — платформенный
 * download, file_id восстанавливается из пути (зеркало file_id_from_download_url).
 */

import { hasPlatformBus, getPlatformBus } from '../../events/bus-singleton.js';
import { FILES_EVENTS } from '../../events/reducers/files.js';
import { buildPlatformFileDownloadUrl, platformFileIdFromDownloadUrl } from '../../utils/platform-files-url.js';

function openExternal(url: string): void {
    if (typeof window === 'undefined' || typeof window.open !== 'function') {
        throw new Error('openFlowUISessionFile: window.open unavailable');
    }
    window.open(url, '_blank', 'noopener');
}

/**
 * @param {object} fileRef
 * @param {string} [source]
 */
export function openFlowUISessionFile(fileRef: Record<string, unknown> | null | undefined, source = 'flow_ui_session'): void {
    if (!fileRef || typeof fileRef !== 'object') {
        throw new Error('openFlowUISessionFile: FileRef object required');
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
        throw new Error(`openFlowUISessionFile: file_id or url required (${name})`);
    }
    const file: Record<string, unknown> = { ...fileRef, file_id: fileId };
    if (hasPlatformBus()) {
        getPlatformBus().dispatch(FILES_EVENTS.OPEN_REQUESTED, {
            file,
            source: typeof source === 'string' && source !== '' ? source : 'flow_ui_session',
        });
        return;
    }
    openExternal(url !== '' ? url : buildPlatformFileDownloadUrl(fileId, { routeSegment: 'flows' }));
}
