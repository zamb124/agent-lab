/**
 * graph-context-menu — контекстное меню для нод/рёбер графа.
 *
 * Композиционный child-компонент: шлёт DOM-событие `ctx-action`
 * с detail = { action, nodeId, edgeId } через `this.emit(...)`.
 * Родитель (graph-page) сам диспатчит bus-события по этим действиям.
 */

import { graphControls } from '../styles/graph-controls.styles.js';
import { html, css } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-icon.js';
import type {
    CSSResultGroup,
    PropertyDeclarations,
    TemplateResult,
} from 'lit';

export class NetworkleGraphContextMenu extends PlatformElement {
    static i18nNamespace = 'networkle';

    static override properties: PropertyDeclarations = {
        nodeId: { type: String, attribute: 'node-id' },
        edgeId: { type: String, attribute: 'edge-id' },
    };
    declare nodeId: string;
    declare edgeId: string;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        graphControls,
        css`
            :host {
                display: block;
                width: max-content;
                min-width: 11rem;
                max-width: 90vw;
                padding: var(--space-1);
            }

            .btn.ctx-item {
                display: flex;
                width: 100%;
                justify-content: flex-start;
                padding-inline: var(--space-3);
                font-size: var(--text-sm);
                text-align: start;
                white-space: normal;
            }

            .separator {
                height: 1px;
                background: var(--glass-border-subtle);
                margin: 3px 8px;
            }
        `,
    ];

    constructor() {
        super();
        this.nodeId = '';
        this.edgeId = '';
    }

    _onAction(action: string) {
        this.emit('ctx-action', {
            action,
            nodeId: this.nodeId,
            edgeId: this.edgeId,
        });
    }

    override render(): TemplateResult {
        if (!this.nodeId && !this.edgeId) {
            return html``;
        }

        if (this.nodeId) {
            return html`
                <button class="btn ghost graph-action ctx-item" type="button" @click=${() => this._onAction('open-entity')}>
                    <platform-icon name="share" size="16"></platform-icon>
                    ${this.t('graph.context_open_entity')}
                </button>
                <button class="btn ghost graph-action ctx-item" type="button" @click=${() => this._onAction('focus')}>
                    <platform-icon name="search" size="16"></platform-icon>
                    ${this.t('graph.zoom_in')}
                </button>
                <div class="separator"></div>
                <button class="btn ghost graph-action ctx-item" type="button" @click=${() => this._onAction('path-from')}>
                    <platform-icon name="workflow" size="16"></platform-icon>
                    ${this.t('graph.context_path_from')}
                </button>
                <button class="btn ghost graph-action ctx-item" type="button" @click=${() => this._onAction('graph-from')}>
                    <platform-icon name="expand" size="16"></platform-icon>
                    ${this.t('graph.context_graph_from')}
                </button>
            `;
        }

        return html`
            <button class="btn ghost graph-action ctx-item" type="button" @click=${() => this._onAction('edge-info')}>
                <platform-icon name="info" size="16"></platform-icon>
                ${this.t('graph.context_edge_info')}
            </button>
        `;
    }
}

customElements.define('networkle-graph-context-menu', NetworkleGraphContextMenu);
