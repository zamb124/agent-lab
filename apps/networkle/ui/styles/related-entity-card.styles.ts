/**
 * Стили карточки связанной сущности: сайдбар заметки и списки «связанные».
 */

import { cardFrame } from '@platform/lib/styles/shared/glass.styles.js';
import { iconTile } from '@platform/lib/styles/shared/icon-tile.styles.js';
import { semanticIndexIconStyles } from '../components/semantic-index-indicator.js';
import { css } from 'lit';

export const relatedEntityCardSharedStyles = css`
    .related-list {
        display: flex;
        flex-direction: column;
        gap: var(--space-3);
    }
    .related-card {
        ${cardFrame}
        display: flex;
        align-items: flex-start;
        gap: var(--space-3);
        padding: 12px;
        background: var(--networkle-note-related-violet-bg);
        cursor: pointer;
        border: none;
        width: 100%;
        max-width: 100%;
        text-align: left;
        color: var(--text-primary);
        font-family: inherit;
        transition: filter var(--motion-duration-micro);
    }
    .related-card:hover {
        filter: brightness(0.97);
    }
    .related-card.tone-violet {
        background: var(--networkle-note-related-violet-bg);
    }
    .related-card.tone-yellow {
        background: var(--networkle-note-related-yellow-bg);
    }
    .related-card.tone-orange {
        background: var(--networkle-note-related-orange-bg);
    }

    .related-icon {
        ${iconTile(64)}
        background: var(--networkle-note-related-icon-gradient);
        color: var(--text-primary);
    }

    .related-body {
        display: flex;
        flex-direction: column;
        gap: 4px;
        min-width: 0;
        flex: 1;
    }
    .related-name {
        margin: 0;
        font-size: 16px;
        line-height: 20px;
        font-weight: 600;
        color: var(--text-primary);
        font-family: var(--font-sans);
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }
    .related-position {
        margin: 0;
        font-size: 12px;
        line-height: 15px;
        color: var(--networkle-note-text-muted);
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }
    .related-empty {
        font-size: 16px;
        line-height: 20px;
        color: var(--networkle-note-text-muted);
    }

    .neighbor-rows {
        display: flex;
        flex-direction: column;
        gap: var(--space-3);
        width: 100%;
        max-width: 100%;
        min-width: 0;
        box-sizing: border-box;
    }
    .neighbor-line {
        position: relative;
        display: flex;
        flex-direction: row;
        align-items: flex-start;
        gap: var(--space-2);
        width: 100%;
        max-width: 100%;
        min-width: 0;
        box-sizing: border-box;
    }
    .neighbor-line .related-card {
        flex: 1 1 0;
        min-width: 0;
    }
    .neighbor-line:has(.neighbor-remove) {
        --remove-space: calc(var(--control-height-compact) + var(--space-1));
    }
    .neighbor-line:has(.semantic-index-icon) {
        --index-space: calc(var(--control-height-dense) + var(--space-1));
    }
    .neighbor-line :is(.related-name, .related-position, .related-name + .relationship-meta) {
        margin-inline-end: calc(var(--remove-space, 0px) + var(--index-space, 0px));
    }
    ${semanticIndexIconStyles}
    .semantic-index-icon {
        position: absolute;
        top: var(--space-2);
        inset-inline-end: var(--space-2);
        z-index: 1;
        cursor: default;
        pointer-events: auto;
    }
    .neighbor-line:has(.neighbor-remove) .semantic-index-icon {
        inset-inline-end: calc(var(--space-2) + var(--remove-space));
        top: calc(var(--space-2) + (var(--control-height-compact) - var(--control-height-dense)) / 2);
    }
    .neighbor-remove {
        position: absolute;
        top: var(--space-2);
        inset-inline-end: var(--space-2);
        z-index: 1;
        flex-shrink: 0;
        margin-top: 0;
        width: var(--control-height-compact);
        height: var(--control-height-compact);
        display: inline-flex;
        align-items: center;
        justify-content: center;
        border: none;
        border-radius: var(--radius-full);
        background: transparent;
        color: var(--text-tertiary);
        cursor: pointer;
    }
    .neighbor-remove:hover:not(:disabled) {
        color: var(--text-primary);
        background: color-mix(in srgb, var(--text-primary) 6%, transparent);
    }
    .neighbor-remove:disabled {
        opacity: var(--opacity-disabled);
        cursor: default;
    }
    .relationship-meta {
        margin: 0;
        display: flex;
        align-items: center;
        gap: 8px;
        flex-wrap: wrap;
        min-width: 0;
        max-width: 100%;
        font-size: 12px;
        line-height: 16px;
        color: var(--networkle-note-text-muted);
    }
    .relationship-type {
        display: inline-flex;
        align-items: center;
        padding: 2px 8px;
        border-radius: var(--radius-full);
        background: var(--networkle-note-action-bg);
        color: var(--text-primary);
        font-size: 11px;
        font-weight: 600;
    }
    @media (max-width: 767px) {
        .related-card {
            gap: var(--space-2);
            padding: 10px;
        }
        .related-icon {
            ${iconTile(48)}
        }
    }
`;
