import { html, nothing } from 'lit';
import { randomUuid } from '../utils/uuid.js';
import type { PlatformElement } from './index.js';
import { ChangedEntries } from './change-highlight.js';
import { isPlatformEventType } from '../events/payload.js';

type LinkKind = 'document_catalog' | 'document_file' | 'wiki_page';

/** Only the originating panel keeps the URL from its own one-time response. */
export function watchPublicLink(
    host: PlatformElement, service: 'office' | 'wiki', kind: () => LinkKind, id: () => string,
    invalidate: () => void,
) {
    const source_panel = randomUuid();
    const changes = new ChangedEntries(host);
    const type = `${service}/public_link/changed` as const;
    host.useEvent(type, event => {
        if (!isPlatformEventType(event, type)) return;
        const link = event.payload;
        if (link.source_panel === source_panel || link.resource_kind !== kind() || link.resource_id !== id()) return;
        invalidate();
        changes.mark(id());
    });
    host.addController({
        hostUpdated() {
            changes.revealOnce(() => host.renderRoot.querySelector<HTMLElement>('[data-public-link] platform-switch'));
        },
    });
    return {
        source_panel,
        get changed() { return changes.has(id()); },
        get notice() {
            return this.changed ? html`<div role="status" class="link-change-status">
                ${host.t('file_sharing.link_updated', null, 'platform')}
            </div>` : nothing;
        },
    };
}
