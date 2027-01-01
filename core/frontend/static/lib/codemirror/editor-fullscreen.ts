import { css, html } from 'lit';
import type { PlatformElement } from '../platform-element/index.js';
import '../components/platform-button.js';
import '../components/platform-icon.js';

export const editorFullscreenStyles = css`
    :host([fullscreen]) {
        position: fixed;
        inset: 0;
        border: 0;
        border-radius: 0;
        color: var(--text-primary);
        width: 100%;
        height: 100dvh;
        min-height: 0;
        margin: 0;
        box-sizing: border-box;
        padding: var(--platform-safe-top) var(--platform-safe-right)
            var(--platform-safe-bottom) var(--platform-safe-left);
        overflow: hidden;
        overscroll-behavior: contain;
        background: var(--bg-primary);
    }
    :host([fullscreen]) :is(.editor-root, .editor-wrapper) {
        height: 100%;
        border-radius: 0;
        min-height: 0;
    }
`;

type EditorHost = PlatformElement & { fullscreen: boolean };

/** Top layer выводит редактор за границы contain:paint без переноса DOM
 * и потери выделения, истории изменений или подсказок CodeMirror. */
export class EditorFullscreenController {
    private readonly host: EditorHost;
    private readonly tooltipMount: (() => HTMLElement) | undefined;
    private closeLayer: (() => void) | undefined;

    constructor(host: EditorHost, tooltipMount?: () => HTMLElement, private readonly dismissOverlay?: () => boolean) {
        this.host = host;
        this.tooltipMount = tooltipMount;
        host.addController(this);
    }

    hostConnected() {
        // A hover may be opened with focus still on a step button. Give the
        // overlay first refusal before the workbench handles Escape.
        this.host.useDomEvent<KeyboardEvent>(window, 'keydown', event => {
            if (event.key !== 'Escape' || event.defaultPrevented) return;
            if (!this.dismissOverlay?.()) {
                if (!this.host.fullscreen) return;
                this.host.fullscreen = false;
            }
            event.preventDefault();
            event.stopPropagation();
        }, true);
    }

    hostUpdated() {
        const host = this.host;
        if (!host.isConnected || host.fullscreen === Boolean(this.closeLayer)) return;
        if (!host.fullscreen) {
            this.closeLayer?.();
            return;
        }
        const layers: HTMLElement[] = [host];
        if (this.tooltipMount) layers.push(this.tooltipMount());
        for (const layer of layers) {
            layer.popover = 'manual';
            layer.showPopover();
        }
        const overflow = document.body.style.overflow;
        document.body.style.overflow = 'hidden';
        this.closeLayer = () => {
            document.body.style.overflow = overflow;
            for (const layer of layers) layer.popover = null;
            this.closeLayer = undefined;
        };
    }

    hostDisconnected() {
        this.closeLayer?.();
        this.host.fullscreen = false;
    }

    renderButton(toolbar = false) {
        const label = this.host.t(this.host.fullscreen ? 'modal.fullscreen_exit' : 'modal.fullscreen_enter', undefined, 'platform');
        return html`
            <platform-button class="editor-header-trailing" variant="ghost" icon-only
                ?toolbar=${toolbar} density=${toolbar ? 'compact' : 'default'}
                title=${label} aria-label=${label} @click=${() => { this.host.fullscreen = !this.host.fullscreen; }}>
                <platform-icon name=${this.host.fullscreen ? 'collapse' : 'fullscreen'} size="20"></platform-icon>
            </platform-button>
        `;
    }
}
