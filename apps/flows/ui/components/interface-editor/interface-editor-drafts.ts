import { isPlainRecord } from '@platform/lib/events/payload.js';
import type { AuthState } from '@platform/lib/events/reducers/auth.js';
import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';
import { storageGetJson, storageSetJson } from '@platform/lib/utils/platform-storage.js';

const DRAFTS_STORAGE_KEY = platformStorageKey('flows', 'interface_drafts');

export function interfaceDocumentKey(auth: AuthState, flowId: string, branchId: string): string {
    const userId = auth.user?.user_id;
    const companyId = auth.activeCompanyId;
    if (!companyId || typeof userId !== 'string' || !userId || !flowId || !branchId) {
        throw new Error('interface draft requires a company, author, flow and branch');
    }
    return JSON.stringify([companyId, userId, flowId, branchId]);
}

export function stableStringify(value: unknown): string {
    if (value === null || typeof value !== 'object') return JSON.stringify(value);
    if (Array.isArray(value)) return `[${value.map(stableStringify).join(',')}]`;
    return `{${Object.keys(value).sort().map(key => `${JSON.stringify(key)}:${stableStringify(Reflect.get(value, key))}`).join(',')}}`;
}

function readDrafts(): Record<string, unknown> {
    const drafts = storageGetJson(DRAFTS_STORAGE_KEY);
    if (drafts === null) return {};
    if (!isPlainRecord(drafts)) throw new Error('flows: invalid interface drafts');
    return drafts;
}

export function readDraft(key: string): unknown {
    const drafts = readDrafts();
    return Object.hasOwn(drafts, key) ? drafts[key] : null;
}

export function writeDraft(key: string, document: unknown): void {
    if (!isPlainRecord(document)) throw new Error('flows: interface document required');
    storageSetJson(DRAFTS_STORAGE_KEY, { ...readDrafts(), [key]: document });
}

/** A later edit, including one from a second tab, must survive this acknowledgement. */
export function acknowledgeDraft(key: string, submitted: unknown): void {
    const drafts = readDrafts();
    if (!Object.hasOwn(drafts, key) || stableStringify(drafts[key]) !== stableStringify(submitted)) return;
    delete drafts[key];
    storageSetJson(DRAFTS_STORAGE_KEY, drafts);
}
