import { storageGetJson, storageRemove, storageSetJson } from '@platform/lib/utils/platform-storage.js';
import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

export const consentKey = platformStorageKey('frontend', 'cookie_consent');
export const attributionKey = platformStorageKey('frontend', 'lead_attribution');

let activeGrant: ReturnType<typeof storedGrant> = null;
let blocked = false;

export function storedGrant() {
    try {
        const record = storageGetJson(consentKey);
        if (!isPlainRecord(record) || record.analyticsOffered !== true || record.analyticsAllowed !== true
            || (record.decision !== 'accept_all' && record.decision !== 'custom')
            || typeof record.cookieConsentId !== 'string' || !record.cookieConsentId
            || typeof record.consentTextVersion !== 'string' || !record.consentTextVersion) return null;
        return { version: record.consentTextVersion, id: record.cookieConsentId };
    } catch {
        return null;
    }
}

/** Activate only after comparing against the version in the current site's bundle. */
export function beginAnalytics(version: string): boolean {
    const consent = storedGrant();
    if (blocked || !consent || version !== consent.version) return false;
    activeGrant = consent;
    return true;
}

export function analyticsAllowed(): boolean {
    if (blocked || !activeGrant) return false;
    const grant = storedGrant();
    return grant?.id === activeGrant.id && grant.version === activeGrant.version;
}

export function denyAnalytics(previousId: string): void {
    blocked = true;
    activeGrant = null;
    // Keep only the reference needed to retry a withdrawal after a reload.
    // Even on the first visit, a delayed grant must see that storage changed.
    try {
        storageSetJson(consentKey, previousId ? { pendingWithdrawal: previousId } : null);
    } catch {
        try { storageRemove(consentKey); } catch { /* Storage is disabled. Local denial still applies. */ }
    }
    try { storageRemove(attributionKey); } catch { /* Attribution reads also require a live grant. */ }
}

export function allowNewGrant(): void {
    blocked = false;
}
