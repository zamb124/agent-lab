/**
 * flows-canvas-help-modal — справка по горячим клавишам и UX-фишкам канваса.
 *
 * Показывает таблицу keyboard shortcuts (canvas.hotkeys.*) и пояснения
 * фишек: drag, multi-select, pan, sticky notes, smart guides.
 */

import { html, css } from 'lit';
import { PlatformModal } from '@platform/lib/components/glass-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import '@platform/lib/components/platform-button.js';
import type {CSSResultGroup} from 'lit';

const SHORTCUTS = Object.freeze([
    { keys: 'Space + Drag',   labelKey: 'canvas.hotkeys.space_drag' },
    { keys: 'Ctrl/Cmd + A',   labelKey: 'canvas.hotkeys.select_all' },
    { keys: 'Ctrl/Cmd + D',   labelKey: 'canvas.hotkeys.duplicate' },
    { keys: 'Del / Backspace', labelKey: 'canvas.hotkeys.delete' },
    { keys: 'F2 / Enter',     labelKey: 'canvas.hotkeys.rename' },
    { keys: 'Esc',            labelKey: 'canvas.hotkeys.clear_selection' },
    { keys: '↑ ↓ ← →',        labelKey: 'canvas.hotkeys.arrows' },
    { keys: 'Shift + S',      labelKey: 'canvas.hotkeys.sticky_note' },
    { keys: 'Shift + Drag',   labelKey: 'canvas.hotkeys.box_select' },
    { keys: 'Ctrl + Wheel',   labelKey: 'canvas.hotkeys.zoom' },
]);

export class FlowsCanvasHelpModal extends PlatformModal {
    static modalKind = 'flows.canvas_help';
    static i18nNamespace = 'flows';

    static override styles: CSSResultGroup = [
        PlatformModal.styles,
        css`
            .help-section { display: flex; flex-direction: column; gap: var(--space-2); padding: var(--space-3); }
            .section-title {
                font-size: var(--text-xs);
                font-weight: var(--font-semibold);
                color: var(--text-tertiary);
                text-transform: uppercase;
                letter-spacing: var(--tracking-wide);
            }
            .row {
                display: grid;
                grid-template-columns: minmax(0, 11rem) minmax(0, 1fr);
                gap: var(--space-3);
                align-items: center;
                font-size: var(--text-sm);
            }
            kbd {
                display: inline-block;
                max-width: 100%;
                box-sizing: border-box;
                padding: var(--space-1) var(--space-2);
                border-radius: var(--radius-sm);
                background: var(--glass-solid-medium);
                border: 1px solid var(--border-subtle);
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                color: var(--text-primary);
                white-space: normal;
            }
            .feature {
                display: flex; flex-direction: column; gap: var(--space-1);
                padding: var(--space-2) var(--space-3);
                border-radius: var(--radius-md);
                background: var(--glass-tint-subtle);
            }
            .feature-title { font-weight: var(--font-semibold); color: var(--text-primary); font-size: var(--text-sm); }
            .feature-hint { font-size: var(--text-xs); color: var(--text-secondary); }
        `,
    ];

    constructor() {
        super();
        this.size = 'lg';
    }

    override renderHeader() {
        return this.t('canvas.help.title');
    }

    override renderBody() {
        return html`
            <div class="help-section">
                <div class="section-title">${this.t('canvas.help.section_shortcuts')}</div>
                ${SHORTCUTS.map((s) => html`
                    <div class="row">
                        <kbd>${s.keys}</kbd>
                        <span>${this.t(s.labelKey)}</span>
                    </div>
                `)}
            </div>
            <div class="help-section">
                <div class="section-title">${this.t('canvas.help.section_features')}</div>
                <div class="feature">
                    <span class="feature-title">${this.t('canvas.help.feature_smart_guides_title')}</span>
                    <span class="feature-hint">${this.t('canvas.help.feature_smart_guides_hint')}</span>
                </div>
                <div class="feature">
                    <span class="feature-title">${this.t('canvas.help.feature_minimap_title')}</span>
                    <span class="feature-hint">${this.t('canvas.help.feature_minimap_hint')}</span>
                </div>
                <div class="feature">
                    <span class="feature-title">${this.t('canvas.help.feature_sticky_title')}</span>
                    <span class="feature-hint">${this.t('canvas.help.feature_sticky_hint')}</span>
                </div>
                <div class="feature">
                    <span class="feature-title">${this.t('canvas.help.feature_drop_resource_title')}</span>
                    <span class="feature-hint">${this.t('canvas.help.feature_drop_resource_hint')}</span>
                </div>
            </div>
        `;
    }

    override renderFooter() {
        return html`
            <platform-button variant="primary" @click=${() => this.close()}>
                ${this.t('canvas.help.action_close')}
            </platform-button>
        `;
    }
}

customElements.define('flows-canvas-help-modal', FlowsCanvasHelpModal);
registerModalKind(FlowsCanvasHelpModal.modalKind, 'flows-canvas-help-modal');
