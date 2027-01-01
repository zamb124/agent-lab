/**
 * Glass Morphism — общие стили для glassmorphism-эффектов
 * Используются во всех компонентах платформы
 */
import { responsiveColumns } from './grid.styles.js';
import { iconTile } from './icon-tile.styles.js';
import { css } from 'lit';

export const glassStyles = css`
    .glass-subtle {
        background: var(--glass-bg-subtle);
        backdrop-filter: blur(var(--glass-blur-subtle));
        -webkit-backdrop-filter: blur(var(--glass-blur-subtle));
        border: 1px solid var(--glass-border-subtle);
        box-shadow: var(--glass-shadow-subtle), var(--glass-inner-glow-subtle);
    }
    
    .glass-medium {
        background: var(--glass-bg-medium);
        backdrop-filter: blur(var(--glass-blur-medium));
        -webkit-backdrop-filter: blur(var(--glass-blur-medium));
        border: 1px solid var(--glass-border-medium);
        box-shadow: var(--glass-shadow-medium), var(--glass-inner-glow-medium);
    }
    
    .glass-strong {
        background: var(--glass-bg-strong);
        backdrop-filter: blur(var(--glass-blur-strong));
        -webkit-backdrop-filter: blur(var(--glass-blur-strong));
        border: 1px solid var(--glass-border-strong);
        box-shadow: var(--glass-shadow-strong), var(--glass-inner-glow-strong);
    }
    
    .glass-interactive {
        transition: var(--motion-transition-colors);
    }
    @media (hover: hover) and (pointer: fine) {
        .glass-interactive:hover {
            border-color: var(--glass-border-glow);
            box-shadow: var(--glass-shadow-medium), var(--glass-inner-glow-medium);
        }
    }
    .glass-interactive:active { box-shadow: var(--platform-btn-edge-pressed); }
    .glass-interactive:focus-visible { outline: var(--focus-outline); }
`;

/** Common geometry for standalone object cards, including selectable ones. */
export const cardFrame = css`
    box-sizing: border-box;
    min-width: 0;
    border-radius: var(--radius-lg);
    overflow-wrap: anywhere;
`;

export const borderedCard = css`
    ${cardFrame}
    border: 1px solid var(--glass-border-subtle);
`;

/** Neutral object surface, independent of the content layout. */
export const cardSurface = css`
    ${borderedCard}
    background: var(--glass-solid-subtle);
`;

export const cardStack = css`
    ${borderedCard}
    display: flex;
    flex-direction: column;
    padding: var(--space-4);
    gap: var(--space-3);
    background: var(--bg-surface);
`;

export const compactCardStack = css`
    ${cardStack}
    padding: var(--space-3);
    gap: var(--space-2);
`;

/** Catalog entries with independent controls or a single link. For selection use platform-picker-card. */
export const catalogCardStyles = css`
    .catalog-grid {
        display: grid;
        ${responsiveColumns('auto-fit', 19, 'rem')}
        gap: var(--space-3);
    }
    .catalog-grid--compact {
        ${responsiveColumns('auto-fit', 13, 'rem')}
    }
    .catalog-card {
        ${cardStack}
        background: var(--glass-solid-subtle);
        border-color: var(--border-subtle);
        text-align: start;
        color: var(--text-primary);
        transition: var(--motion-transition-interactive);
    }
    .catalog-card:hover,
    .catalog-card:focus-within {
        border-color: var(--accent);
        background: var(--glass-solid-medium);
    }
    a.catalog-card { text-decoration: none; }
    a.catalog-card:focus-visible {
        outline: var(--focus-outline);
    }
    .catalog-card .card-head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: var(--space-2);
    }
    .catalog-card .card-head-end {
        display: inline-flex;
        align-items: center;
        gap: var(--space-1);
        margin-inline-start: auto;
    }
    .catalog-icon {
        ${iconTile(36)}
        color: var(--platform-btn-primary-text);
    }
    .catalog-icon.tone-accent { background: var(--accent); }
    .catalog-icon.tone-success { background: var(--success); }
    .catalog-icon.tone-info { background: var(--info); }
    .catalog-icon.tone-warning { background: var(--warning); }
    .catalog-card .card-heading {
        display: flex;
        align-items: center;
        gap: var(--space-3);
    }
    .catalog-card .card-info { min-width: 0; }
    .catalog-card .card-meta {
        color: var(--text-tertiary);
        font-size: var(--text-xs);
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
    }
    .catalog-card .card-summary {
        display: -webkit-box;
        -webkit-line-clamp: 2;
        -webkit-box-orient: vertical;
        overflow: hidden;
    }
    .catalog-card .card-actions {
        display: flex;
        flex-wrap: wrap;
        margin-block-start: auto;
        align-items: center;
        gap: var(--space-1);
    }
    .catalog-card .card-title {
        font-weight: var(--font-semibold);
        color: var(--text-primary);
        line-height: var(--leading-tight);
    }
    .catalog-card .card-desc {
        color: var(--text-secondary);
        font-size: var(--text-sm);
        line-height: var(--leading-normal);
    }
`;

/** SVG shapes need alpha-aware filters rather than a rectangular box shadow. */
export const glassSvgStyles = css`
    :host {
        --glass-svg-highlight: var(--text-primary);
        --glass-svg-shade: var(--text-inverse);
        --glass-svg-shadow-subtle: drop-shadow(0 2px 6px color-mix(in srgb, var(--glass-svg-shade) 16%, transparent));
        --glass-svg-shadow-medium: drop-shadow(0 8px 16px color-mix(in srgb, var(--glass-svg-shade) 20%, transparent));
        --glass-svg-shadow-strong: drop-shadow(0 14px 30px color-mix(in srgb, var(--glass-svg-shade) 26%, transparent));
    }
    :host-context([data-theme="light"]) {
        --glass-svg-highlight: var(--text-inverse);
        --glass-svg-shade: color-mix(in srgb, var(--text-primary) 45%, transparent);
    }
`;
