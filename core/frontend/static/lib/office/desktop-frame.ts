/** OnlyOffice runs on the authenticated platform's web origin, outside the native shell. */
import { PlatformOnlyOfficeHost } from '../components/platform-onlyoffice-host.js';
import { isPlainRecord } from '../events/payload.js';

function validServer(value: unknown): boolean {
    if (typeof value !== 'string' || !URL.canParse(value)) return false;
    const url = new URL(value);
    if (url.href !== url.origin + '/') return false;
    if (url.origin === location.origin) return true;
    if (url.protocol !== 'https:' || url.port || !url.hostname.startsWith('onlyoffice.')) return false;
    const apex = url.hostname.slice('onlyoffice.'.length);
    return apex.includes('.') && (location.hostname === apex || location.hostname.endsWith('.' + apex));
}

function openEditor(event: MessageEvent<unknown>): void {
    if (window.parent === window || event.source !== window.parent
        || !['tauri://localhost', 'http://tauri.localhost'].includes(event.origin)) return;
    const [port] = event.ports;
    const message = event.data;
    if (!port || !isPlainRecord(message) || message.type !== 'open-office') return;
    window.removeEventListener('message', openEditor);
    const { config, fileId } = message;
    if (!isPlainRecord(config) || !validServer(config.document_server_url)
        || typeof config.token !== 'string' || !config.token || typeof fileId !== 'string' || !fileId) {
        port.postMessage({ type: 'error' });
        return;
    }
    const editor = new PlatformOnlyOfficeHost();
    editor.fileId = fileId;
    editor.config = config;
    editor.addEventListener('editor-ready', () => port.postMessage({ type: 'ready' }));
    editor.addEventListener('editor-error', () => port.postMessage({ type: 'error' }));
    editor.addEventListener('document-state', event => {
        if (event instanceof CustomEvent && isPlainRecord(event.detail)
            && event.detail.fileId === fileId && typeof event.detail.dirty === 'boolean') {
            port.postMessage({ type: 'state', dirty: event.detail.dirty });
        }
    });
    document.body.replaceChildren(editor);
    port.postMessage({ type: 'mounted' });
}

window.addEventListener('message', openEditor);
