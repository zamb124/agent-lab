import type { PlatformElement } from '../platform-element/index.js';
import type { OpController } from './use-resource.js';
import { before } from '../utils/instant.js';
import type { PlatformBusState } from '../events/bus-state.js';
import { workItemsResource } from '../events/resources/work-items.resource.js';
import { isLoadedWorkItem, type LoadedWorkItem } from '../utils/work-item-display.js';

export function workItemScope(state: Readonly<PlatformBusState>): string {
    return JSON.stringify([state.auth.user?.user_id, state.auth.activeCompanyId]);
}

export function workItemAccessScope(state: Readonly<PlatformBusState>): string {
    return JSON.stringify([workItemScope(state), workItemsResource.selectors.slice(state).accessVersion]);
}

// Share transport only. A later open must check access again, including after a failure.
const pending = new WeakMap<object, Map<string, Promise<unknown>>>();

/** The operation slice is shared. Bind only this consumer's own reply to its current ID. */
export class WorkItemLookup {
    private op?: OpController;
    private readonly scope;
    private readonly current;
    private key = '';
    private revision = 0;
    private item: LoadedWorkItem | null = null;
    busy = false;

    constructor(private readonly host: PlatformElement, private readonly requestedId: () => string) {
        this.scope = host.select(workItemAccessScope);
        this.current = host.select(state => {
            const id = this.requestedId();
            return id ? workItemsResource.selectors.byId(state)[id] : undefined;
        });
        host.addController(this);
    }

    private requestKey(id: string): string {
        return id ? this.scope.value + ':' + id : '';
    }

    get value(): LoadedWorkItem | null {
        if (!this.item || this.key !== this.requestKey(this.requestedId())) return null;
        // An existing list snapshot is never proof of access. Accept only newer updates after GET.
        const current = this.current.value;
        if (isLoadedWorkItem(current) && current.work_item_id === this.item.work_item_id && current.company_id === this.item.company_id
            && this.item.updated_at && before(this.item.updated_at, current.updated_at)) return current;
        return this.item;
    }

    hostDisconnected(): void {
        this.clear();
    }

    private clear(): void {
        this.revision++;
        this.item = null;
        this.key = '';
        this.busy = false;
    }

    hostConnected(): void {
        this.host.requestUpdate();
    }

    hostUpdate(): void {
        const id = this.requestedId();
        const key = this.requestKey(id);
        if (key === this.key) return;
        this.clear();
        if (!id) return;
        this.key = key;
        this.busy = true;
        void this.load(id, this.revision);
    }

    private async load(id: string, revision: number): Promise<void> {
        const bus = this.host.bus;
        let reads = pending.get(bus);
        if (!reads) {
            reads = new Map();
            pending.set(bus, reads);
        }
        const key = this.key;
        let read = reads.get(key);
        if (!read) {
            this.op ??= this.host.useOp('worktracker/work_item_get');
            read = this.op.run({ work_item_id: id }).finally(() => reads.delete(key));
            reads.set(key, read);
        }
        try {
            const result = await read;
            if (revision === this.revision && isLoadedWorkItem(result) && result.work_item_id === id) {
                this.item = result;
            }
        } finally {
            if (revision === this.revision) {
                this.busy = false;
                this.host.requestUpdate();
            }
        }
    }
}
