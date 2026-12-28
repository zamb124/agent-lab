import { html, nothing } from 'lit';
import type { FlowUiActivityItem } from '../runtime/conversation.js';
import type { MemoryActivityEvent } from '../runtime/memory-activity.js';
import { flowUIGlyph } from '../utils/glyph.js';
import { flowUIText } from '../utils/text.js';

type Entity = MemoryActivityEvent['entities'][number];

export function memoryEntity(entity: Entity, showHost = false) {
    return entity.sourceUrl
        ? html`<a class="entity-name" href=${entity.sourceUrl} target="_blank" rel="noopener noreferrer"
            >${entity.name}${showHost ? html`<small dir="ltr">${new URL(entity.sourceUrl).host}</small>` : nothing}</a>`
        : html`<span class="entity-name">${entity.name}</span>`;
}

/** Only links returned by visible recall operations for this reply. A write is not a source. */
export function memorySources(activity: readonly FlowUiActivityItem[], locale: string, origin: string) {
    const links = new Map<string, Entity>();
    const ids = new Set<string>();
    for (const { memory } of activity) {
        if (memory?.kind !== 'recall') continue;
        for (const entity of memory.entities) {
            if (!entity.sourceUrl || links.has(entity.sourceUrl) || (entity.id && ids.has(entity.id))) continue;
            if (entity.id) ids.add(entity.id);
            links.set(entity.sourceUrl, entity);
        }
    }
    if (!links.size) return nothing;
    return html`<details class="fu-activity memory-sources">
        <summary>${flowUIGlyph('book-open', 16, origin)}${flowUIText(locale, 'memory_sources')}
            <span class="step-count">${links.size}</span></summary>
        <div class="fu-chips">${[...links.values()].map(entity => memoryEntity(entity, true))}</div>
    </details>`;
}
