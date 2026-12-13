import { isPlainRecord } from '../events/payload.js';

// OnlyOffice clears its local queue before the platform receives the edited bytes.
export function pendingDocumentChanges(handler: unknown, pending: boolean, dirty: boolean): boolean {
    return handler === 'onlyoffice' ? pending || dirty : dirty;
}

export function needsDocumentSync(config: Record<string, unknown> | null, pending: boolean): boolean {
    // A forcesave followed by drop affects everyone using the same OnlyOffice document.
    // Leaving an untouched preview must only unmount this client's editor.
    if (config?.handler === 'onlyoffice' && !pending) return false;
    const capabilities = config?.capabilities;
    return isPlainRecord(capabilities) && capabilities.sync_on_close === true;
}
