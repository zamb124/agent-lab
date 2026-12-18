import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type { InterfaceEditorUiSlice } from '../../events/editor.types.js';
import type { AuthState } from '@platform/lib/events/reducers/auth.js';
import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';
import { storageGetJson, storageSetJson } from '@platform/lib/utils/platform-storage.js';

const DRAFTS_STORAGE_KEY = platformStorageKey('flows', 'interface_drafts');

export function interfaceDocumentKey(auth: Pick<AuthState, 'user' | 'activeCompanyId'>, flowId: string, branchId: string): string {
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

export function resolvedInterfaceConfig(flow: unknown, branchId: string) {
    if (!isPlainRecord(flow) || !isPlainRecord(flow.interface)) return null;
    if (!branchId || branchId === 'base') return flow.interface;
    const branch = isPlainRecord(flow.branches) ? flow.branches[branchId] : null;
    return isPlainRecord(branch) && isPlainRecord(branch.interface) ? branch.interface : flow.interface;
}

export function interfaceDraftDirty(ui: InterfaceEditorUiSlice, key: string, published: unknown): boolean {
    return ui.documentKey === key && ui.history != null
        && stableStringify(ui.history.present) !== stableStringify(published);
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

export function commitInterfaceDraft(
    ui: ControllerFor<'flows/interface_editor'>, key: string, document: unknown, coalesceKey: string | null = null,
): void {
    if (!key || ui.value.documentKey !== key) throw new Error('flows: interface draft changed');
    ui.commitDocument({ document, coalesceKey });
    writeDraft(key, document);
}

/** A later edit, including one from a second tab, must survive this acknowledgement. */
export function acknowledgeDraft(key: string, submitted: unknown): void {
    const drafts = readDrafts();
    if (!Object.hasOwn(drafts, key) || stableStringify(drafts[key]) !== stableStringify(submitted)) return;
    delete drafts[key];
    storageSetJson(DRAFTS_STORAGE_KEY, drafts);
}
