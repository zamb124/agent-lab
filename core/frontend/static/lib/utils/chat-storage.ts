/** Native WebViews can lose batched localStorage writes on process exit. Keep the same
 * per-origin keys, with a synchronous view over strict IndexedDB transactions. */
import { platformStorageKey } from './storage-keys.js';

const database = platformStorageKey('core', 'flow_ui.recovery');
export const mobileChatKey = platformStorageKey('core', 'flow_ui.mobile_chat');
export const mobileDraftsKey = platformStorageKey('core', 'flow_ui.mobile_drafts');
export const llmSelectionKey = platformStorageKey('core', 'flow_ui.llm_selection');
export const deliveryGroup = platformStorageKey('core', 'flow_ui.delivery');
const store = 'records';

function managed(key: string): boolean {
    return key === mobileChatKey || key === mobileDraftsKey || key === llmSelectionKey || key.startsWith(deliveryGroup + ':');
}

export class ChatStorage {
    private readonly records = new Map<string, string>();
    private failure: Error | null = null;

    private constructor(private readonly db: IDBDatabase) {}

    static open(previous: Storage): Promise<ChatStorage> {
        return new Promise((resolve, reject) => {
            const request = indexedDB.open(database, 2);
            request.onupgradeneeded = () => {
                // v1 already owns drafts, routes and deliveries. Never re-import stale copies.
                const firstInstall = !request.result.objectStoreNames.contains(store);
                const rows = firstInstall
                    ? request.result.createObjectStore(store, { keyPath: 'key' })
                    : request.transaction!.objectStore(store);
                const keys = firstInstall ? Object.keys(previous).filter(managed) : [llmSelectionKey];
                for (const key of keys) {
                    const value = previous.getItem(key);
                    if (value !== null) rows.put({ key, value });
                }
            };
            request.onerror = () => reject(request.error);
            request.onsuccess = () => {
                const db = request.result;
                db.onversionchange = () => db.close();
                const storage = new ChatStorage(db);
                const rows = db.transaction(store).objectStore(store).getAll();
                rows.onerror = () => reject(rows.error);
                rows.onsuccess = () => {
                    for (const row of rows.result) {
                        if (typeof row.key === 'string' && managed(row.key) && typeof row.value === 'string') storage.records.set(row.key, row.value);
                    }
                    // The upgrade committed. Never read a second copy on a subsequent launch.
                    for (const key of Object.keys(previous).filter(managed)) previous.removeItem(key);
                    resolve(storage);
                };
            };
        });
    }

    owns(key: string): boolean { return managed(key); }
    get(key: string): string | null { return this.records.get(key) ?? null; }
    keys(group: string): string[] | null {
        if (group !== deliveryGroup && !group.startsWith(deliveryGroup + ':')) return null;
        return [...this.records.keys()].filter(key => key.startsWith(group + ':'));
    }

    set(key: string, value: string | null): void {
        if (!managed(key)) throw new Error('Unsupported chat storage key');
        if (this.failure) throw this.failure;
        if (this.get(key) === value) return;
        const tx = this.db.transaction(store, 'readwrite', { durability: 'strict' });
        const rows = tx.objectStore(store);
        if (value === null) rows.delete(key);
        else rows.put({ key, value });
        tx.onabort = () => { this.failure = tx.error ?? new Error('Chat state write aborted'); };
        tx.commit();
        if (value === null) this.records.delete(key);
        else this.records.set(key, value);
    }

    /** A read transaction starts after every preceding write to the same store. */
    flush(): Promise<void> {
        return new Promise((resolve, reject) => {
            const tx = this.db.transaction(store);
            tx.onabort = () => reject(tx.error);
            tx.oncomplete = () => this.failure ? reject(this.failure) : resolve();
            tx.objectStore(store).count();
        });
    }
}
