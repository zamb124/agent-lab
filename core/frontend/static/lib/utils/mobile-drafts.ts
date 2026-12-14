import { isPlainRecord } from '../events/payload.js';
import { storageGetJson, storageRemove, storageSetJson } from './platform-storage.js';
import { platformStorageKey } from './storage-keys.js';

const key = platformStorageKey('core', 'flow_ui.mobile_drafts');
type Draft = { text: string; files: File[] };

export function clearMobileDrafts(): void {
    storageRemove(key);
}

function readDrafts(): Map<string, string> {
    const data = storageGetJson(key);
    const records = new Map<string, string>();
    if (data === null) return records;
    if (!isPlainRecord(data)) throw new Error('Invalid draft store');
    for (const [id, text] of Object.entries(data)) {
        if (typeof text !== 'string') throw new Error('Invalid draft text');
        records.set(id, text);
    }
    return records;
}

/** File handles belong to this WebView. Persist only text, scoped to owner and branch. */
export class MobileDrafts extends Map<string, Draft> {
    private readonly scope: string;

    constructor(scope: string) {
        super();
        this.scope = scope;
    }

    override get(context: string): Draft | undefined {
        const active = super.get(context);
        if (active) return active;
        const text = readDrafts().get(JSON.stringify([this.scope, context]));
        if (text === undefined) return undefined;
        const saved = { text, files: [] };
        super.set(context, saved);
        return saved;
    }

    override set(context: string, draft: Draft): this {
        this.persist(context, draft.text);
        return super.set(context, draft);
    }

    override delete(context: string): boolean {
        this.persist(context, '');
        return super.delete(context);
    }

    private persist(context: string, text: string): void {
        const id = JSON.stringify([this.scope, context]);
        const records = readDrafts();
        const removed = records.delete(id);
        if (!removed && !text) return;
        if (text) records.set(id, text);
        if (!records.size) clearMobileDrafts();
        else storageSetJson(key, Object.fromEntries(Array.from(records).slice(-24)));
    }
}
