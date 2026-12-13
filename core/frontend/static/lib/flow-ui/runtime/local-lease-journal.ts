import { isPlainRecord } from '../../events/payload.js';
import type { ClientToolLeasePayload } from '../../events/wire/flows.gen.js';
import { storageGetJson, storageRemove, storageSetJson } from '../../utils/platform-storage.js';
import { platformStorageKey } from '../../utils/storage-keys.js';

const key = platformStorageKey('frontend', 'companion.local_leases');
const active = new Set<string>();

interface Entry {
    scope: string;
    lease: ClientToolLeasePayload;
}

function entries(): Entry[] {
    const raw = storageGetJson(key);
    if (!Array.isArray(raw)) return [];
    const result: Entry[] = [];
    for (const item of raw) {
        if (!isPlainRecord(item) || typeof item.scope !== 'string' || !isPlainRecord(item.lease)) continue;
        const { task_id, device_name, lease_id } = item.lease;
        if (typeof task_id === 'string' && typeof device_name === 'string' && typeof lease_id === 'string') {
            result.push({ scope: item.scope, lease: { task_id, device_name, lease_id } });
        }
    }
    return result;
}

// Only the single-instance desktop shell opts in. Never persist credentials, tool arguments or results.
export function rememberLease(scope: string, lease: ClientToolLeasePayload): void {
    storageSetJson(key, [...entries(), { scope, lease }]);
    active.add(lease.lease_id);
}

export function finishLease(lease: ClientToolLeasePayload, settled: boolean): void {
    active.delete(lease.lease_id);
    if (!settled) return;
    const remaining = entries().filter(entry => entry.lease.lease_id !== lease.lease_id);
    if (remaining.length) storageSetJson(key, remaining);
    else storageRemove(key);
}

export async function recoverLeases(
    scope: string, device: string, release: (lease: ClientToolLeasePayload) => Promise<void>,
): Promise<void> {
    for (const entry of entries()) {
        const { lease } = entry;
        if (entry.scope !== scope || lease.device_name !== device || active.has(lease.lease_id)) continue;
        active.add(lease.lease_id);
        try {
            await release(lease);
            finishLease(lease, true);
        } catch {
            // Keep the exact lease for the next reconnect. Server-side expiry remains the fallback.
            finishLease(lease, false);
        }
    }
}
