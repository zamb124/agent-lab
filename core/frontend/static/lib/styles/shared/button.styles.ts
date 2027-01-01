/** Единые состояния действий в кнопке, ссылке и нативной форме. */
import { css } from 'lit';

/** A labelled platform-button becomes an icon-only command in a constrained toolbar. */
export const iconCommandStyles = css`
    --platform-button-icon-size: var(--control-height);
    --button-height: var(--control-height);
    --platform-command-label: none;
    --platform-command-padding: 0;
    --platform-command-width: 100%;
    --btn-radius: var(--radius-full);
`;

export const surfacePressStyles = css`
    background-image: linear-gradient(var(--glass-tint-strong), var(--glass-tint-strong));
    box-shadow: var(--platform-btn-edge-pressed);
    transition: none;
`;

/** Отдельная цель строки, профиля или карточки. Размеры задаёт владелец раскладки. */
export const surfaceActionStyles = css`
    .surface-action { -webkit-tap-highlight-color: transparent; }
    summary.surface-action {
        box-sizing: border-box;
        min-height: var(--control-height);
        padding: var(--space-3) var(--space-2);
        border-radius: var(--radius-md);
        cursor: pointer;
        font-weight: var(--font-semibold);
        overflow-wrap: anywhere;
        transition: var(--motion-transition-colors);
        --_surface-hover: var(--glass-tint-subtle);
    }
    /* The row's main action and independent controls are siblings in the tab order. */
    .surface-action.row-action {
        position: absolute;
        inset: 0;
        padding: 0;
        border: 1px solid transparent;
        border-radius: inherit;
        cursor: pointer;
        background: transparent;
        --_surface-hover: var(--glass-tint-subtle);
        transition: var(--motion-transition-colors);
    }
    @media (hover: hover) and (pointer: fine) {
        .surface-action:is(:enabled, a[href], summary):hover {
            background-color: var(--_surface-hover, var(--glass-solid-medium));
            border-color: var(--_surface-hover-border, var(--glass-border-medium));
        }
    }
    .surface-action:is(:enabled, a[href], summary):active {
        ${surfacePressStyles}
    }
    .surface-action:focus-visible {
        outline: var(--focus-outline);
        outline-offset: -2px;
    }
    @media (pointer: coarse), (hover: none) {
        .surface-action:is(:enabled, a[href], summary), .surface-action:disabled {
            min-width: var(--control-min-tap-target);
            min-height: var(--control-min-tap-target);
        }
    }
    @media (forced-colors: active) {
        .surface-action[aria-pressed="true"] { border: 1px solid Highlight; text-decoration: underline; }
        .surface-action:is(:enabled, a[href], summary):active { outline: 2px solid Highlight; }
    }
`;

export const filterGroupStyles = [surfaceActionStyles, css`
    .filter-group {
        display: flex;
        flex-wrap: wrap;
        gap: var(--space-2);
        margin-bottom: var(--space-3);
    }
    .filter-tag {
        font: inherit;
        font-size: var(--text-sm);
        font-weight: var(--font-medium);
        padding: var(--space-2) var(--space-3);
        min-height: var(--control-height-compact);
        border: 1px solid var(--glass-border-subtle);
        border-radius: var(--radius-full);
        background: var(--glass-solid-subtle);
        color: var(--text-secondary);
        overflow-wrap: anywhere;
        cursor: pointer;
        transition: var(--motion-transition-colors);
    }
    .filter-tag[aria-pressed="true"] {
        background: var(--accent-subtle);
        border-color: var(--accent);
        color: var(--accent);
    }
`];

export const buttonFeedbackStyles = css`
    .btn {
        -webkit-tap-highlight-color: transparent;
        --_edge: none;
        --_pressed-edge: none;
        --_hover: var(--glass-tint-medium);
        --_press: var(--glass-tint-strong);
        transition: var(--motion-transition-colors);
        -webkit-text-fill-color: currentColor;
        box-shadow: var(--_edge);
    }

    .btn:is(.primary, .btn-primary) {
        color: var(--platform-btn-primary-text);
        background: var(--platform-btn-primary-bg);
        --_hover: var(--platform-btn-primary-bg-hover);
        --_press: var(--platform-btn-primary-bg-pressed);
    }

    .btn:is(.secondary, .btn-secondary) {
        color: var(--platform-btn-secondary-text);
        background: var(--platform-btn-secondary-bg);
        --_hover: var(--platform-btn-secondary-bg-hover);
        --_press: var(--platform-btn-secondary-bg-pressed);
    }

    .btn:is(.accent, .btn-accent) {
        color: var(--platform-btn-accent-text);
        background: var(--platform-btn-accent-bg);
        --_hover: var(--platform-btn-accent-bg-hover);
        --_press: var(--platform-btn-accent-bg-pressed);
    }

    .btn:is(.danger, .btn-danger) {
        color: var(--platform-btn-danger-text);
        background: var(--platform-btn-danger-bg);
        --_hover: var(--platform-btn-danger-bg-hover);
        --_press: var(--platform-btn-danger-bg-pressed);
    }

    .btn:is(.primary, .btn-primary, .secondary, .btn-secondary, .accent, .btn-accent, .danger, .btn-danger) {
        --_edge: var(--platform-btn-edge);
        --_pressed-edge: var(--platform-btn-edge-pressed);
    }

    .btn:is(.accent-secondary, .btn-accent-secondary) {
        color: var(--platform-btn-accent-secondary-text);
        background: var(--platform-btn-accent-secondary-bg);
        --_hover: var(--platform-btn-accent-secondary-bg-hover);
        --_press: var(--platform-btn-accent-secondary-bg-pressed);
    }

    .btn:is(.ghost, .btn-ghost) {
        color: var(--text-secondary);
        background: transparent;
    }

    .btn.ghost-danger, .btn:where(.btn-ghost).btn-danger {
        color: var(--error);
        background: transparent;
        --_edge: none;
        --_pressed-edge: none;
        --_hover: var(--error-bg);
        --_press: color-mix(in srgb, var(--error) 20%, transparent);
    }

    @media (hover: hover) and (pointer: fine) {
        .btn:hover:not(:disabled, [aria-disabled="true"], [aria-busy="true"]) {
            background: var(--_hover);
        }

        .btn:is(.ghost, .btn-ghost):not(.btn-danger):hover:not(:disabled, [aria-disabled="true"], [aria-busy="true"]) {
            color: var(--text-primary);
        }
    }

    .btn:active:not(:disabled, [aria-disabled="true"], [aria-busy="true"]) {
        background: var(--_press);
        box-shadow: var(--_pressed-edge);
        transition: none;
    }

    :where(.btn):is(:disabled, [aria-disabled="true"], [aria-busy="true"]) {
        box-shadow: none;
        transition: none;
        opacity: var(--opacity-disabled);
        cursor: not-allowed;
    }

    .btn:focus-visible {
        outline: var(--focus-outline);
        outline-offset: var(--space-1);
    }

    @media (pointer: coarse), (hover: none) {
        .btn {
            min-height: var(--control-min-tap-target);
            min-width: var(--control-min-tap-target);
        }
    }

    @media (forced-colors: active) {
        .btn {
            border: 1px solid ButtonText;
        }
        .btn:active:not(:disabled, [aria-disabled="true"], [aria-busy="true"]) {
            border-color: Highlight;
            border-style: dashed;
        }
    }
`;

export const iconOnlyShape = css`
    flex: none;
    align-self: center;
    width: var(--button-height);
    height: var(--button-height);
    padding: 0;
    border-radius: var(--radius-full);
`;

/** Independent row command, for native buttons and links alike. */
export const compactIconAction = css`
    ${iconOnlyShape}
    --button-height: var(--dense-action-size);
    box-sizing: border-box;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    border: 0;
    background: transparent;
    color: var(--text-tertiary);
    text-decoration: none;
    cursor: pointer;
    transition: var(--motion-transition-colors);

    &:focus-visible {
        outline: var(--focus-outline);
        outline-offset: var(--space-1);
    }
    @media (hover: hover) and (pointer: fine) {
        &:is(:enabled, a[href]):hover {
            background: var(--glass-solid-medium);
            color: var(--text-primary);
        }
        &.danger:enabled:hover { color: var(--error); }
    }
    &:is(:enabled, a[href]):active { ${surfacePressStyles} }
    &:disabled { cursor: not-allowed; opacity: var(--opacity-disabled); }
`;

export const buttonStyles = css`
    .btn {
        box-sizing: border-box;
        min-height: var(--button-height);
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: var(--space-2);
        padding: var(--btn-padding);
        font-size: var(--btn-font-size);
        font-weight: var(--btn-font-weight);
        font-family: inherit;
        line-height: var(--btn-line-height);
        border-radius: var(--btn-radius);
        border: none;
        cursor: pointer;
        text-decoration: none;
        user-select: none;
        white-space: nowrap;
    }

    ${buttonFeedbackStyles}

    /* Sizes */
    .btn.sm {
        --button-height: var(--control-height-compact);
        --btn-radius: var(--control-radius-compact);
        padding: 6px 16px;
        font-size: var(--text-sm);
    }

    .btn.md {
        padding: var(--btn-padding);
        font-size: var(--btn-font-size);
    }

    .btn.lg {
        padding: 10px 32px;
        font-size: var(--text-lg);
    }

    .btn.icon-only {
        ${iconOnlyShape}
    }

    .btn-group {
        display: flex;
        gap: var(--space-3);
    }

    .btn-group.vertical {
        flex-direction: column;
    }

`;

export const iconButtonStyles = css`
    .btn-icon {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        ${iconOnlyShape}
        --button-height: var(--control-height-compact);
        box-sizing: border-box;
        border: 1px solid var(--border-default);
        color: var(--text-secondary);
        background: var(--glass-tint-subtle);
        cursor: pointer;
        transition: var(--motion-transition-colors);
    }

    .btn-icon:focus-visible {
        outline: var(--focus-outline);
        outline-offset: var(--space-1);
    }

    @media (hover: hover) and (pointer: fine) {
        .btn-icon:hover:not(:disabled, [aria-disabled="true"], [aria-busy="true"]) {
            color: var(--_icon-hover, var(--text-primary));
            background: var(--_icon-tint, var(--glass-tint-medium));
            border-color: var(--border-strong);
        }
    }

    .btn-icon:active:not(:disabled, [aria-disabled="true"], [aria-busy="true"]) {
        background: color-mix(in srgb, currentColor 16%, transparent);
        border-color: currentColor;
        transition: none;
    }

    @media (pointer: coarse), (hover: none) {
        .btn-icon {
            min-height: var(--control-min-tap-target);
            min-width: var(--control-min-tap-target);
        }
    }

    .btn-icon:disabled {
        opacity: var(--opacity-disabled);
        cursor: not-allowed;
    }

    .btn-icon.sm {
        --button-height: var(--control-height-micro);
    }

    .btn-icon.lg {
        --button-height: var(--control-height);
    }

    .btn-icon.primary {
        color: var(--accent);
        --_icon-hover: var(--accent-hover);
        --_icon-tint: var(--accent-subtle);
    }

    .btn-icon.accent {
        color: var(--accent-secondary);
        --_icon-hover: var(--accent-secondary-hover);
        --_icon-tint: var(--accent-secondary-subtle);
    }

    .btn-icon.danger {
        color: var(--error);
        --_icon-hover: var(--error);
        --_icon-tint: var(--error-bg);
    }
`;
