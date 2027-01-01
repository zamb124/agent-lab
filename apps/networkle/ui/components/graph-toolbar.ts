/**
 * graph-toolbar — вертикальная панель действий и тогглов панелей графа.
 *
 * Композиционный child-компонент: эмитит DOM-события `toolbar-action`
 * (detail = { actionId }) и `panel-toggle` (detail = { panelId }).
 */

import { graphControls, graphSurface } from '../styles/graph-controls.styles.js';
import { compactGraphPanel } from '../styles/networkle-shared.styles.js';
import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-icon.js';
import type {
    CSSResultGroup,
    PropertyDeclarations,
    TemplateResult,
} from 'lit';

const TOOLBAR_ICONS = {
    fit: 'fullscreen',
    path_mode: 'workflow',
    swap_path: 'swap-horiz',
    reset_path: 'trash',
    depth_plus: 'plus',
    depth_minus: 'minus',
    filter_rel_type: 'filter',
    labels_mode: 'text-fields',
    reset_view: 'refresh',
    toggle_search: 'search',
    toggle_timeline: 'calendar',
    toggle_legend: 'list',
    toggle_meta: 'info',
    merge_entities: 'circular-connection',
    view_3d: 'share',
    view_mindmap: 'git-branch',
};

interface GraphCommand {
    id: string;
    label: string;
    active?: boolean;
}

export class NetworkleGraphToolbar extends PlatformElement {
    static i18nNamespace = 'networkle';

    static override properties: PropertyDeclarations = {
        actions: { type: Array },
        toggles: { type: Array },
        canvasView: { type: String, attribute: 'canvas-view' },
    };
    declare actions: GraphCommand[];
    declare toggles: GraphCommand[];
    declare canvasView: string;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        graphControls,
        css`
            :host {
                position: relative;
                z-index: 14;
                display: flex;
                flex-direction: column;
                ${graphSurface}
                gap: var(--toolbar-action-gap);
                padding: var(--space-1);
                pointer-events: auto;
                max-height: calc(100% - var(--graph-toolbar-max-height-slop, 88px));
                overflow-y: auto;
                scrollbar-width: thin;
                overscroll-behavior: contain;
            }

            .view-switch {
                display: flex;
                flex-direction: column;
                align-items: center;
                gap: inherit;
            }

            .separator {
                flex: none;
                height: 1px;
                background: var(--glass-border-medium);
                margin: var(--space-1);
            }

            ${compactGraphPanel(css`
                :host {
                    display: grid;
                    grid-template-columns: repeat(2, minmax(0, 1fr));
                    padding: var(--space-2);
                    gap: var(--space-2);
                    overflow: visible;
                }
                .view-switch {
                    grid-column: 1 / -1;
                    flex-direction: row;
                    gap: var(--space-2);
                }
                .separator { display: none; }
                .btn.icon-btn {
                    flex: 1;
                    width: auto;
                    min-width: 0;
                    height: auto;
                    min-height: var(--platform-bottom-nav-tap-target);
                    gap: var(--space-2);
                    padding: var(--space-2);
                    justify-content: flex-start;
                    text-align: start;
                    white-space: normal;
                    font-size: var(--text-sm);
                }
                .view-switch .icon-btn { justify-content: center; }
                .icon-btn::after { content: attr(aria-label); overflow-wrap: anywhere; }
                .icon-btn > * { flex-shrink: 0; }
            `)}
        `,
    ];

    constructor() {
        super();
        this.actions = [];
        this.toggles = [];
        this.canvasView = 'mindmap';
    }

    private command(iconKey: string, label: string, activate: () => void, active?: boolean): TemplateResult {
        const icon = TOOLBAR_ICONS[iconKey as keyof typeof TOOLBAR_ICONS];
        if (!icon) throw new Error(`graph-toolbar: unknown icon "${iconKey}"`);
        return html`
            <button type="button" class="btn ghost graph-action icon-btn"
                aria-pressed=${active === undefined ? nothing : String(active)}
                title=${label} aria-label=${label} @click=${activate}>
                <platform-icon name=${icon} size="18"></platform-icon>
            </button>
        `;
    }

    override render(): TemplateResult {
        return html`
            <div class="view-switch" role="group" aria-label=${this.t('graph.canvas_view_group_label')}>
                ${['3d', 'mindmap'].map(canvasView => this.command(
                    `view_${canvasView}`, this.t(`graph.view_mode_${canvasView}`),
                    () => this.emit('view-mode-change', { canvasView }), this.canvasView === canvasView,
                ))}
            </div>
            <div class="separator"></div>
            ${this.actions.map(({ id, label, active }) => this.command(
                id, label, () => this.emit('toolbar-action', { actionId: id }), active,
            ))}
            ${this.toggles.length ? html`<div class="separator"></div>` : nothing}
            ${this.toggles.map(({ id, label, active }) => this.command(
                `toggle_${id}`, label, () => this.emit('panel-toggle', { panelId: id }), active,
            ))}
        `;
    }
}

customElements.define('networkle-graph-toolbar', NetworkleGraphToolbar);
