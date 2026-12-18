/** A native launch resumes a route, never a request or a serialized WebView. */
import { isPlainRecord } from '../events/payload.js';
import { storageGet, storageRemove, storageSetJson } from './platform-storage.js';
import { platformStorageKey } from './storage-keys.js';

export const mobileResumeHash = '#linnex-resume';
const key = platformStorageKey('core', 'flow_ui.mobile_chat');

interface MobileChat {
    userId: string;
    companyId: string;
    flowId: string;
    branchId: string;
    contextId: string;
}

function routePart(value: unknown): value is string {
    return typeof value === 'string' && value.length > 0 && value.length <= 512
        && value !== '.' && value !== '..' && !/[\s/?#%\\]/.test(value);
}

export function rememberMobileChat({ userId, companyId, flowId, branchId, contextId }: MobileChat): void {
    if (!userId || !companyId || ![flowId, branchId, contextId].every(routePart)) return;
    storageSetJson(key, { userId, companyId, flowId, branchId, contextId });
}

export function forgetMobileChat(): void {
    storageRemove(key);
}

export function mobileChatFor(userId: unknown, companyId: unknown): MobileChat | null {
    if (typeof userId !== 'string' || !userId || typeof companyId !== 'string' || !companyId) return null;
    const raw = storageGet(key);
    if (raw === null) return null;
    let saved: unknown;
    try {
        saved = JSON.parse(raw);
    } catch (error) {
        if (!(error instanceof SyntaxError)) throw error;
        forgetMobileChat();
        return null;
    }
    if (!isPlainRecord(saved) || saved.userId !== userId || saved.companyId !== companyId) return null;
    const { flowId, branchId, contextId } = saved;
    if (!routePart(flowId) || !routePart(branchId) || !routePart(contextId)) return null;
    return { userId, companyId, flowId, branchId, contextId };
}
