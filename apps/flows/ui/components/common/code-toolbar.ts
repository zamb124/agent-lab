import { css, html } from 'lit';
import type { TemplateResult } from 'lit';
import { PlatformMenu } from '@platform/lib/components/platform-menu.js';
import { PlatformPopover } from '@platform/lib/components/platform-popover.js';
import type { PlatformElement } from '@platform/lib/platform-element/index.js';

// Each group observes only the space left by the fixed controls. Lit detaches
// the ref when the editor switches modes or leaves the document.
export function toolbarWidth<T>(host: PlatformElement, layout: (width: number) => T) {
    let value = layout(Infinity);
    let pending = 0;
    const observer = new ResizeObserver(([entry]) => {
        if (!entry || !entry.contentRect.width) return;
        const next = layout(entry.contentRect.width);
        if (pending) cancelAnimationFrame(pending);
        pending = 0;
        if (next === value) return;
        // Move the Lit update outside ResizeObserver's layout pass.
        pending = requestAnimationFrame(() => {
            pending = 0;
            value = next;
            host.requestUpdate();
        });
    });
    return {
        get value() { return value; },
        observe(element?: Element) {
            observer.disconnect();
            if (pending) cancelAnimationFrame(pending);
            pending = 0;
            if (element) observer.observe(element);
        },
    };
}

export const toolbarStyles = css`
    /* The button reserves its full hit area outside the visible circle. */
    @media (max-width: 767px) {
        .editor-header.debug-tools {
            --toolbar-action-height: var(--control-height-compact);
            --toolbar-icon-limit: var(--icon-size-xs);
            --toolbar-hit-extension: calc((var(--control-min-tap-target) - var(--toolbar-action-height)) / 2);
            padding-block: var(--toolbar-hit-extension);
        }
        .toolbar-options {
            --toolbar-action-height: var(--control-min-tap-target);
            --toolbar-hit-extension: 0px;
        }
        .entrypoint platform-icon[slot="prefix"] {
            max-width: var(--toolbar-icon-limit);
            max-height: var(--toolbar-icon-limit);
        }
    }
    .toolbar-more platform-icon { rotate: 90deg; }
    .toolbar-options {
        display: grid;
        gap: var(--space-2);
        padding: var(--space-2);
        max-width: calc(100vw - var(--space-8));
        white-space: nowrap;
    }
`;

function toggle(event: MouseEvent) {
    const button = event.currentTarget;
    if (!(button instanceof HTMLElement)) return;
    const popup = button.nextElementSibling;
    if (popup instanceof PlatformPopover) popup.toggle(button);
}

function syncTrigger(event: Event) {
    const popup = event.currentTarget;
    if (!(popup instanceof PlatformPopover) || event.target !== popup || !(popup.anchor instanceof HTMLElement)) return;
    popup.anchor.setAttribute('aria-expanded', String(popup.open));
    if (!popup.open) return;
    const menu = popup.querySelector('platform-menu');
    if (menu instanceof PlatformMenu) menu.focusFirstItem();
    else popup.querySelector<HTMLElement>('platform-button:not([disabled])')?.focus();
}

function closeOnAction(event: Event) {
    const popup = event.currentTarget;
    if (!(popup instanceof PlatformPopover)) return;
    if (event.type === 'menu-select' || event.composedPath().some(node =>
        node instanceof HTMLElement && node.matches('platform-button:not([disabled]), platform-segmented-control'))) {
        popup.hide();
    }
}

export function toolbarPopup(host: PlatformElement, content: TemplateResult,
    picker?: {label: string; trigger: TemplateResult}) {
    const label = picker?.label ?? host.t('menu.more_actions', {}, 'platform');
    const role = picker ? 'menu' : 'dialog';
    return html`
        <platform-button toolbar class=${picker ? 'language-picker' : 'toolbar-more'}
            variant="ghost" ?icon-only=${!picker} density="compact"
            aria-label=${label} aria-expanded="false" aria-haspopup=${role} @click=${toggle}>
            ${picker?.trigger ?? html`<platform-icon name="more-vert" size="18"></platform-icon>`}
        </platform-button>
        <platform-popover role=${role} placement=${picker ? 'bottom-start' : 'bottom-end'}
            aria-label=${label} @popover-open=${syncTrigger} @popover-close=${syncTrigger}
            @click=${closeOnAction} @menu-select=${closeOnAction}>
            ${picker ? content : html`<div class="toolbar-options">${content}</div>`}
        </platform-popover>
    `;
}
