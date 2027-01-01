import { css, html, nothing } from 'lit';
import { iconTile } from '@platform/lib/styles/shared/icon-tile.styles.js';

export const semanticIndexIconStyles = css`
    .semantic-index-icon {
        ${iconTile(32)}
        color: var(--text-tertiary);
    }
    .semantic-index-icon--pending_embedding {
        color: color-mix(in srgb, var(--warning) 90%, var(--text-primary));
    }
    .semantic-index-icon--absent { opacity: 0.85; }
`;

function stopRowClick(event: Event) {
    event.stopPropagation();
}

export function renderSemanticIndex(
    status: unknown,
    t: (key: string) => string,
    placement: 'list' | 'neighbor' | 'badge',
) {
    if (status !== 'pending_embedding' && status !== 'absent') return nothing;
    const badge = placement === 'badge';
    const name = badge ? 'semantic-index-badge' : 'semantic-index-icon';
    const tip = status === 'pending_embedding'
        ? t(badge ? 'entity_card.semantic_text_index_pending_tooltip' : 'entity_card.semantic_text_index_pending_short_tooltip')
        : t(badge ? 'entity_card.semantic_text_index_absent_tooltip' : 'entity_card.semantic_text_index_absent_short_tooltip');
    return html`
        <span class="${name} ${name}--${status}" role=${badge ? 'status' : 'img'} title=${tip} aria-label=${tip}
              @click=${placement === 'neighbor' ? stopRowClick : nothing}>
            <platform-icon name="zap" size=${badge ? 14 : 18} filled></platform-icon>
        </span>
    `;
}
