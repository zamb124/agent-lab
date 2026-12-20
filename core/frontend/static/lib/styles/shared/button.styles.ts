/** Единые состояния действий в кнопке, ссылке и нативной форме. */
import { css } from 'lit';

/** A labelled platform-button becomes a square icon in a constrained toolbar. */
export const iconCommandStyles = css`
    --platform-button-icon-size: var(--control-height);
    --platform-button-icon-radius: var(--radius-md);
    --button-height: var(--control-height);
    --platform-command-label: none;
    --platform-command-padding: 0;
    --platform-command-width: 100%;
    --btn-radius: var(--radius-md);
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
        transition: var(--motion-transition-interactive);
        text-decoration: none;
        user-select: none;
        white-space: nowrap;
    }
    
    .btn:disabled {
        opacity: var(--opacity-disabled);
        cursor: not-allowed;
    }
    
    .btn-primary,
    .btn.primary,
    a.btn-primary:any-link,
    a.btn.primary:any-link {
        color: var(--platform-btn-primary-text);
        -webkit-text-fill-color: currentColor;
        background: var(--platform-btn-primary-bg);
        box-shadow: var(--platform-btn-primary-shadow);
    }
    
    .btn-primary:hover:not(:disabled),
    .btn.primary:hover:not(:disabled),
    a.btn-primary:any-link:hover,
    a.btn.primary:any-link:hover {
        color: var(--platform-btn-primary-text);
        background: var(--platform-btn-primary-bg-hover);
        box-shadow: var(--platform-btn-primary-shadow-hover);
    }

    .btn-primary:active:not(:disabled),
    .btn.primary:active:not(:disabled) {
        background: var(--platform-btn-primary-bg-pressed);
    }

    /* Акцентное действие */
    .btn-accent,
    .btn.accent {
        color: var(--platform-btn-accent-text);
        background: var(--platform-btn-accent-bg);
        box-shadow: var(--platform-btn-accent-shadow);
    }

    .btn-accent:hover:not(:disabled),
    .btn.accent:hover:not(:disabled) {
        background: var(--platform-btn-accent-bg-hover);
        box-shadow: var(--platform-btn-accent-shadow-hover);
    }

    .btn-accent:active:not(:disabled),
    .btn.accent:active:not(:disabled) {
        transform: translateY(0);
    }
    
    .btn-secondary,
    .btn.secondary {
        color: var(--platform-btn-secondary-text);
        background: var(--platform-btn-secondary-bg);
        border: none;
    }
    
    .btn-secondary:hover:not(:disabled),
    .btn.secondary:hover:not(:disabled) {
        background: var(--platform-btn-secondary-bg-hover);
        box-shadow: var(--platform-btn-secondary-shadow-hover);
    }

    /* Accent Secondary — orange text, transparent bg */
    .btn-accent-secondary,
    .btn.accent-secondary {
        color: var(--platform-btn-accent-secondary-text);
        background: var(--platform-btn-accent-secondary-bg);
        border: none;
    }

    .btn-accent-secondary:hover:not(:disabled),
    .btn.accent-secondary:hover:not(:disabled) {
        background: var(--platform-btn-accent-secondary-bg-hover);
        box-shadow: var(--platform-btn-accent-secondary-shadow-hover);
    }
    
    .btn-danger, .btn.danger {
        color: var(--platform-btn-danger-text);
        background: var(--platform-btn-danger-bg);
    }

    .btn-danger:hover:not(:disabled), .btn.danger:hover:not(:disabled) {
        background: var(--platform-btn-danger-bg-hover);
    }

    .btn-ghost, .btn.ghost {
        color: var(--text-secondary);
        background: transparent;
    }

    .btn-ghost:hover:not(:disabled), .btn.ghost:hover:not(:disabled) {
        color: var(--text-primary);
        background: var(--glass-tint-medium);
    }

    .btn.ghost-danger, .btn.btn-ghost.btn-danger {
        color: var(--error);
        background: transparent;
    }

    .btn.ghost-danger:hover:not(:disabled), .btn.btn-ghost.btn-danger:hover:not(:disabled) {
        color: var(--error);
        background: var(--error-bg);
    }

    .btn:focus-visible, .btn-icon:focus-visible {
        outline: var(--focus-outline);
    }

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
        padding: var(--space-3);
        aspect-ratio: 1;
    }
    
    .btn-group {
        display: flex;
        gap: var(--space-3);
    }
    
    .btn-group.vertical {
        flex-direction: column;
    }
    
    @media (pointer: coarse) {
        .btn, .btn-icon {
            min-height: var(--control-height);
            min-width: var(--control-height);
        }
    }
`;

export const iconButtonStyles = css`
    .btn-icon {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        width: 36px;
        height: 36px;
        padding: 0;
        border: 1px solid var(--border-default);
        border-radius: var(--radius-sm);
        color: var(--text-secondary);
        background: var(--glass-tint-subtle);
        cursor: pointer;
        transition: var(--motion-transition-interactive);
    }
    
    .btn-icon:hover:not(:disabled) {
        color: var(--text-primary);
        background: var(--glass-tint-medium);
        border-color: var(--border-strong);
    }
    
    .btn-icon:disabled {
        opacity: var(--opacity-disabled);
        cursor: not-allowed;
    }
    
    .btn-icon.sm {
        width: 28px;
        height: 28px;
        border-radius: var(--radius-sm);
    }
    
    .btn-icon.lg {
        width: 44px;
        height: 44px;
        border-radius: var(--radius-md);
    }
    
    .btn-icon.primary {
        color: var(--accent);
        border-color: rgba(153, 166, 249, 0.2);
    }
    
    .btn-icon.primary:hover:not(:disabled) {
        color: var(--accent-hover);
        background: var(--accent-subtle);
        border-color: rgba(153, 166, 249, 0.3);
    }

    .btn-icon.accent {
        color: var(--accent-secondary);
        border-color: rgba(255, 136, 92, 0.2);
    }

    .btn-icon.accent:hover:not(:disabled) {
        color: var(--accent-secondary-hover);
        background: var(--accent-secondary-subtle);
        border-color: rgba(255, 136, 92, 0.3);
    }
    
    .btn-icon.danger {
        color: var(--error);
        border-color: rgba(244, 63, 94, 0.2);
    }
    
    .btn-icon.danger:hover:not(:disabled) {
        color: var(--error);
        background: rgba(244, 63, 94, 0.1);
        border-color: rgba(244, 63, 94, 0.3);
    }

`;
