/**
 * graph-legend — легенда графа: список цветов entity_type, hint текущего режима,
 * выбранный node/edge.
 *
 * Чисто-презентационный компонент: только props и render, без emit/dispatch.
 */

import { compactGraphPanel } from '../styles/networkle-shared.styles.js';
import { html, css } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import type {
    CSSResultGroup,
    PropertyDeclarations,
    TemplateResult,
} from 'lit';

export class NetworkleGraphLegend extends PlatformElement {
    static i18nNamespace = 'networkle';

    static override properties: PropertyDeclarations = {
        nodes: { type: Array },
        entityTypeColors: { type: Object, attribute: 'entity-type-colors' },
        entityTypeNames: { type: Object, attribute: 'entity-type-names' },
        canvasHint: { type: String, attribute: 'canvas-hint' },
        selectedNodeId: { type: String, attribute: 'selected-node-id' },
        selectedEdgeId: { type: String, attribute: 'selected-edge-id' },
    };
    declare nodes: Record<string, unknown>[];
    declare entityTypeColors: Record<string, string> | Map<string, string>;
    declare entityTypeNames: Record<string, string> | Map<string, string>;
    declare canvasHint: string;
    declare selectedNodeId: string;
    declare selectedEdgeId: string;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                gap: 8px;
                padding: 10px;
                background: var(--glass-solid-subtle);
                border: 1px solid var(--glass-border-subtle);
                border-radius: 14px;
                backdrop-filter: blur(6px);
                pointer-events: none;
                color: var(--text-secondary);
            }

            .row {
                display: flex;
                align-items: center;
                gap: 8px;
                flex-wrap: wrap;
            }

            .legend-item {
                display: inline-flex;
                align-items: center;
                gap: var(--space-2);
                font-size: var(--text-xs);
                color: var(--text-secondary);
            }

            .dot {
                width: 10px;
                height: 10px;
                border-radius: 50%;
                flex-shrink: 0;
            }

            .hint-pill,
            .node-pill {
                display: inline-flex;
                align-items: center;
                gap: var(--space-1);
                padding: var(--space-1) var(--space-2);
                border-radius: var(--radius-full);
                background: var(--glass-solid-medium);
                border: 1px solid var(--glass-border-subtle);
                font-size: var(--text-xs);
                color: var(--text-secondary);
            }

            @media (max-width: 1199px) {
                :host { max-width: 320px; }
            }

            ${compactGraphPanel(css`
                :host { padding: 6px 8px; }
                .row { gap: 6px; }
            `)}
        `,
    ];

    constructor() {
        super();
        this.nodes = [];
        this.entityTypeColors = {};
        this.entityTypeNames = {};
        this.canvasHint = '';
        this.selectedNodeId = '';
        this.selectedEdgeId = '';
    }

    _getVisibleTypes() {
        const palette = this.entityTypeColors instanceof Map
            ? this.entityTypeColors
            : new Map(Object.entries(this.entityTypeColors));

        const seen = new Set<string>();
        const result: { typeId: string; color: string }[] = [];
        for (const node of this.nodes) {
            const typeId = typeof node.entity_type === 'string' ? node.entity_type.trim() : '';
            if (!typeId || typeId === 'hidden' || seen.has(typeId)) continue;
            seen.add(typeId);
            const names = this.entityTypeNames instanceof Map
                ? this.entityTypeNames.get(typeId)
                : this.entityTypeNames[typeId];
            const label = typeof names === 'string' && names.trim().length > 0 ? names.trim() : typeId;
            result.push({ typeId: label, color: palette.get(typeId) || 'var(--text-tertiary)' });
        }
        return result;
    }

    _selectedNodeTitle() {
        if (typeof this.selectedNodeId !== 'string' || this.selectedNodeId.length === 0) {
            return '';
        }
        const list = Array.isArray(this.nodes) ? this.nodes : [];
        for (const node of list) {
            const nodeId = node.entity_id || node.id;
            if (typeof nodeId !== 'string' || nodeId !== this.selectedNodeId) {
                continue;
            }
            if (typeof node.name === 'string' && node.name.trim().length > 0) {
                return node.name.trim();
            }
            if (typeof node.label === 'string' && node.label.trim().length > 0) {
                return node.label.trim();
            }
            return this.selectedNodeId;
        }
        return this.selectedNodeId;
    }

    override render(): TemplateResult {
        const visibleTypes = this._getVisibleTypes();
        const dash = '\u2014';
        const nodeLine = this._selectedNodeTitle();

        return html`
            <div class="row">
                ${visibleTypes.map(({ typeId, color }) => html`
                    <div class="legend-item">
                        <span class="dot" style="background:${color}"></span>${typeId}
                    </div>
                `)}
                <div class="legend-item"><span class="dot" style="background:var(--text-tertiary)"></span>${this.t('graph.legend_hidden')}</div>
                <div class="legend-item"><span class="dot" style="background:var(--success)"></span>${this.t('graph.legend_path_directed')}</div>
                <div class="legend-item"><span class="dot" style="background:var(--warning)"></span>${this.t('graph.legend_path_undirected')}</div>
            </div>
            <div class="row">
                <span class="hint-pill">${this.canvasHint}</span>
                <span class="node-pill">${this.t('graph.legend_node_label')}: ${nodeLine.length > 0 ? nodeLine : dash}</span>
                <span class="node-pill">${this.t('graph.legend_edge_label')}: ${this.selectedEdgeId || dash}</span>
            </div>
        `;
    }
}

customElements.define('networkle-graph-legend', NetworkleGraphLegend);
