import type { ConversationDraft } from '../flow-ui/runtime/conversation.js';
import { isPlainRecord } from '../events/payload.js';
import { storageGetJson, storageRemove, storageSetJson } from './platform-storage.js';
import { platformStorageKey } from './storage-keys.js';

const key = platformStorageKey('core', 'flow_ui.mobile_drafts');
const limit = 24;

type SavedDraft = string | { text: string; count: number; selection: string };
interface LocalSelection {
    selection: string;
    files: File[];
}

// Logout revokes outstanding sends as well as removing saved text.
let attachments = new WeakMap<MobileDrafts, Map<string, LocalSelection>>();

export function clearMobileDrafts(): void {
    attachments = new WeakMap();
    storageRemove(key);
}

function readDrafts(): Map<string, SavedDraft> {
    const data = storageGetJson(key);
    const records = new Map<string, SavedDraft>();
    if (data === null) return records;
    if (!isPlainRecord(data)) throw new Error('Invalid draft store');
    for (const [id, value] of Object.entries(data)) {
        if (typeof value === 'string') {
            records.set(id, value);
            continue;
        }
        if (!isPlainRecord(value) || typeof value.text !== 'string'
            || typeof value.count !== 'number' || !Number.isSafeInteger(value.count) || value.count < 1
            || typeof value.selection !== 'string' || !value.selection) throw new Error('Invalid attachment reminder');
        records.set(id, { text: value.text, count: value.count, selection: value.selection });
    }
    return records;
}

/** Persist only the text, attachment count and an opaque identity for the in-memory selection. */
export class MobileDrafts {
    private readonly scope: string;

    constructor(scope: string) {
        this.scope = scope;
        attachments.set(this, new Map());
    }

    get(context: string): ConversationDraft | undefined {
        const local = attachments.get(this);
        if (!local) return undefined;
        const id = JSON.stringify([this.scope, context]);
        const saved = readDrafts().get(id);
        if (saved === undefined || typeof saved === 'string') {
            local.delete(id);
            return saved === undefined ? undefined : { text: saved, files: [], missingFiles: 0 };
        }
        const current = local.get(id);
        if (current?.selection !== saved.selection) local.delete(id);
        const files = local.get(id)?.files ?? [];
        return { text: saved.text, files, missingFiles: saved.count - files.length };
    }

    set(context: string, draft: ConversationDraft): void {
        this.persist(context, draft);
    }

    delete(context: string): void {
        this.persist(context, undefined);
    }

    private persist(context: string, draft: ConversationDraft | undefined): void {
        const local = attachments.get(this);
        if (!local) return;
        const id = JSON.stringify([this.scope, context]);
        const records = readDrafts();
        const previous = records.get(id);
        const current = local.get(id);
        const count = draft ? draft.files.length + draft.missingFiles : 0;
        const saved = draft && count > 0
            ? { text: draft.text, count, selection: current?.files === draft.files ? current.selection : crypto.randomUUID() }
            : draft?.text;
        if (previous === saved) return;
        records.delete(id);
        if (saved) records.set(id, saved);
        const retained = new Map(Array.from(records).slice(-limit));
        if (retained.size) storageSetJson(key, Object.fromEntries(retained));
        else storageRemove(key);
        for (const cached of local.keys()) {
            if (!retained.has(cached)) local.delete(cached);
        }
        if (saved && typeof saved !== 'string' && draft?.files.length) {
            local.set(id, { selection: saved.selection, files: draft.files });
        } else local.delete(id);
    }
}
