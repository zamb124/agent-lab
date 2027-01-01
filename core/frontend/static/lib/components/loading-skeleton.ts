import { html, nothing } from 'lit';

/** One pulse per group. Geometry is shared with standalone Flow UI via skeletonStyles. */
export function renderSkeletonRows(count: number, label?: string) {
    return html`
        <div class="motion-skeleton-group skeleton-rows" aria-busy="true"
             role=${label ? 'status' : nothing} aria-label=${label ?? nothing}>
            ${Array.from({ length: count }, () => html`<div class="motion-skeleton" aria-hidden="true"></div>`)}
        </div>
    `;
}

export function renderConversationSkeleton(label?: string) {
    return html`
        <div class="motion-skeleton-group skeleton-conversation" role="status"
             aria-hidden=${label ? nothing : 'true'} aria-label=${label ?? nothing} aria-busy="true">
            <div class="motion-skeleton" data-shape="outgoing"></div>
            <div class="motion-skeleton" data-shape="incoming"></div>
            <div class="motion-skeleton" data-shape="incoming"></div>
        </div>
    `;
}
