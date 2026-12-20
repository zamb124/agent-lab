import type { PlatformElement } from '../platform-element/index.js';
import type { OpController } from './use-resource.js';
import { isLoadedWorkItem, type WorkItemLite } from '../utils/work-item-display.js';

/** The operation slice is shared. Bind only this consumer's own reply to its current ID. */
export class WorkItemLookup {
    private op?: OpController;
    private revision = 0;
    private id = '';
    private item: WorkItemLite | null = null;
    busy = false;

    constructor(private readonly host: PlatformElement, private readonly requestedId: () => string) {
        host.addController(this);
    }

    get value(): WorkItemLite | null {
        return this.id === this.requestedId() ? this.item : null;
    }

    hostDisconnected(): void {
        this.clear();
    }

    private clear(): void {
        this.revision++;
        this.item = null;
        this.id = '';
        this.busy = false;
    }

    hostConnected(): void {
        this.host.requestUpdate();
    }

    hostUpdate(): void {
        const id = this.requestedId();
        if (id === this.id) return;
        this.clear();
        if (!id) return;
        this.id = id;
        this.busy = true;
        void this.load(id, this.revision);
    }

    private async load(id: string, revision: number): Promise<void> {
        this.op ??= this.host.useOp('worktracker/work_item_get');
        try {
            const result = await this.op.run({ work_item_id: id });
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
