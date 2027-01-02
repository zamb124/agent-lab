import { ChangedEntries } from '@platform/lib/platform-element/change-highlight.js';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import type { FlowResponse } from '@platform/lib/events/wire/flows.gen.js';

type Catalog = ControllerFor<'flows/flows'>;
export type CatalogStatus = 'loading' | 'denied' | 'failed' | 'stale' | 'refreshing' | 'empty' | 'ready';

export function visibleFlows(catalog: Catalog): FlowResponse[] {
    if (catalog.state.listErrorCode === 'forbidden') return [];
    return catalog.items.filter(flow => flow.hidden !== true);
}

/** A single-item fetch for a deep link does not establish a complete catalog. */
export function catalogStatus(catalog: Catalog, visibleCount: number): CatalogStatus {
    if (catalog.state.listErrorCode === 'forbidden') return 'denied';
    if (catalog.error !== null) {
        return visibleCount === 0 ? 'failed' : 'stale';
    }
    if (catalog.loading || catalog.refreshing || catalog.listTotal === null) {
        return visibleCount === 0 ? 'loading' : 'refreshing';
    }
    return visibleCount === 0 ? 'empty' : 'ready';
}

/** Compare the whole catalog before a local search or responsive layout hides cards. */
export class FlowChanges extends ChangedEntries {
    constructor(private readonly view: import('lit').LitElement) {
        super(view);
    }

    track(company: string | null | undefined, flows: readonly FlowResponse[], status: CatalogStatus) {
        if (!company || status === 'denied') this.clear();
        else if (status === 'ready' || status === 'empty') {
            this.observe(company, flows, f => f.flow_id,
                f => JSON.stringify([f.version, f.name, f.description, f.store_card_image_url]));
        }
    }

    hostUpdated() {
        this.revealOnce(id => this.view.renderRoot.querySelector<HTMLElement>(
            `[data-catalog-id="${CSS.escape(id)}"]`,
        ));
    }
}
