/**
 * Базовые стили для PlatformElement
 */
import { css } from 'lit';

export const baseStyles = css`
    :host {
        box-sizing: border-box;
        font-family: var(--font-sans);
        font-feature-settings: var(--font-feature-sans);
    }

    /* Shadow DOM does not inherit the document reset. Keep the specificity
       at one class so a component can set its own size, weight and line height.
       Buttons get their foreground from the variant, never from this reset. */
    :host :where(button) {
        font: inherit;
    }

    :host :where(input, textarea, select) {
        font: inherit;
        color: inherit;
    }
    
    :host *, :host *::before, :host *::after {
        box-sizing: inherit;
    }
    
    :host([hidden]) {
        display: none !important;
    }

    kbd {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        justify-self: start;
        min-block-size: var(--badge-min-height);
        min-inline-size: min(100%, var(--badge-min-height));
        max-inline-size: 100%;
        padding: 1px var(--space-1);
        border: 1px solid var(--border-subtle);
        border-radius: var(--radius-inset);
        background: var(--glass-solid-medium);
        color: var(--text-secondary);
        font: var(--font-medium) var(--text-xs)/1.25 var(--font-sans);
        white-space: normal;
        overflow-wrap: anywhere;
        text-align: center;
        vertical-align: middle;
    }

    kbd[slot="suffix"] {
        flex: none;
        white-space: nowrap;
        pointer-events: none;
    }

    /* Ссылки в Shadow DOM получают базовый цвет. Компонент задаёт свой вид
       обычным классом независимо от состояния ссылки. */
    :where(a:any-link) {
        color: var(--accent);
        text-decoration: none;
        transition: color var(--motion-duration-micro) var(--motion-ease-standard);
    }

    :where(a:any-link:hover) { color: var(--accent-hover); }
    :where(a:any-link:active) { color: var(--accent-active); }
`;

export { formStyles } from '../styles/shared/form.styles.js';
export { buttonStyles, iconButtonStyles } from '../styles/shared/button.styles.js';

