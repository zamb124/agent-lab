/** Delivery references only. The server owns the messages, files and effects. */
import { isPlainRecord } from '../events/payload.js';
import { storageGetJson, storageGroupKeys, storageRemove, storageSetJson } from '../utils/platform-storage.js';
import { platformStorageKey } from '../utils/storage-keys.js';
import type { A2aUserMessage } from './a2a-codec.js';

const group = platformStorageKey('core', 'flow_ui.delivery');
let session = 0;

export interface DeliveryReference {
    contextId: string;
    taskId: string;
    messageId: string;
}

export function clearDeliveries(): void {
    session++;
    for (const key of storageGroupKeys(group)) storageRemove(key);
}

/** One outstanding turn per conversation. Explicit conversation links always take precedence. */
export class A2aDeliveries {
    private readonly session = session;
    private readonly prefix: string;

    constructor(profile: string) {
        if (!profile) throw new Error('flow-ui: delivery requires an authenticated profile');
        this.prefix = group + ':' + profile;
    }

    private read(key: string) {
        if (session !== this.session) return null;
        const value = storageGetJson(key);
        if (value === null) return null;
        if (!isPlainRecord(value) || typeof value.contextId !== 'string' || !value.contextId
            || key !== this.prefix + ':' + value.contextId
            || typeof value.taskId !== 'string' || !value.taskId
            || typeof value.messageId !== 'string' || !value.messageId
            || typeof value.started !== 'number' || !Number.isFinite(value.started)) {
            throw new Error('flow-ui: invalid delivery reference');
        }
        const { contextId, taskId, messageId, started } = value;
        return { contextId, taskId, messageId, started };
    }

    pending(contextId: string | null): DeliveryReference | null {
        if (contextId) return this.read(this.prefix + ':' + contextId);
        let latest = null;
        for (const key of storageGroupKeys(this.prefix)) {
            const ref = this.read(key);
            if (ref && (!latest || ref.started > latest.started)) latest = ref;
        }
        return latest;
    }

    begin({ contextId, taskId, messageId }: A2aUserMessage): DeliveryReference {
        if (session !== this.session || !contextId || !taskId || !messageId) throw new Error('flow-ui: inactive delivery');
        if (this.pending(contextId)) throw new Error('flow-ui: delivery already pending');
        const ref = { contextId, taskId, messageId };
        storageSetJson(this.prefix + ':' + contextId, { ...ref, started: Date.now() });
        return ref;
    }

    finish(ref: DeliveryReference): void {
        const current = this.pending(ref.contextId);
        if (current?.taskId === ref.taskId && current.messageId === ref.messageId) {
            storageRemove(this.prefix + ':' + ref.contextId);
        }
    }
}
