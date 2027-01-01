/**
 * flows-property-panel — слот для активного редактора ноды.
 *
 * Читает selectedNodeId, skillsData, variables, previewExecutionState из
 * useOp('flows/editor'). Маршрутизирует по `node.node_type` (NodeType enum).
 *
 * Действия от base-node-editor:
 *   - 'change' { nodeId, patch } → updateBranchData(смёржить node)
 *   - 'delete-node' { nodeId } → удаление из черновика с отменой до публикации
 *   - 'duplicate-node' { nodeId } → клонирует node под новым id
 */

import { inlineNotice } from '@platform/lib/styles/shared/records.styles.js';
import '@platform/lib/components/platform-empty-state.js';
import type { OpController, ControllerFor } from '@platform/lib/base/use-resource.js';
import '@platform/lib/components/platform-draft-review.js';
import { draftFeedbackStyles, renderDraftFeedback } from './draft-feedback.js';
import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { nodeFeedback, updateDraftNode } from './flows-node-draft.js';
import { renderFlowsNodeEditorSurface } from './flows-node-editor-surface.js';
import { asNumber, asString, isPlainObject } from '../../_helpers/flows-resolvers.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';

function nodeMap(skillsData: unknown): Record<string, unknown> {
    if (!isPlainObject(skillsData)) {
        return {};
    }
    return isPlainObject(skillsData.nodes) ? skillsData.nodes : {};
}

function nodeLabel(id: string, node: unknown): { id: string; name: string; type: string } {
    if (!isPlainObject(node)) {
        return { id, name: id, type: asString(undefined) };
    }
    const nameValue = node.name;
    const name = typeof nameValue === 'string' && nameValue.length > 0 ? nameValue : id;
    return { id, name, type: asString(node.node_type) };
}

export class FlowsPropertyPanel extends PlatformElement {
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        flowId: { type: String },
        branchId: { type: String },
        nodeId: { type: String },
        focusMode: { type: Boolean },
        focusSection: { type: String },
    }
    declare flowId: string;
    declare branchId: string;
    declare nodeId: string;
    declare focusMode: boolean;
    declare focusSection: string;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        draftFeedbackStyles,
        css`
            :host { display: block; height: 100%; min-height: 0; }
            :host(:has(.draft-feedback, platform-draft-review[active])) {
                display: flex;
                flex-direction: column;
            }
            .draft-feedback { flex: 0 0 auto; }
            .node-body { display: contents; }
            platform-draft-review[active] ~ .node-body, .draft-feedback ~ .node-body, .node-body[data-lara-change] {
                display: block;
                flex: 1;
                min-height: 0;
                overflow: auto;
            }
            .inherited-banner {
                ${inlineNotice}
                align-items: flex-start;
                margin: var(--space-3);
            }
            .inherited-banner .badge {
                color: var(--accent);
                font-weight: var(--font-semibold);
            }
        `,
    ];
    private _editor: ControllerFor<'flows/editor'>;
    private _codeAgentCopyTree: OpController;

    constructor() {
        super();
        this.flowId = '';
        this.branchId = 'base';
        this.nodeId = '';
        this.focusMode = false;
        this.focusSection = 'prompt';
        this._editor = this.useOp('flows/editor');
        this._codeAgentCopyTree = this.useOp('flows/code_agent_copy_tree');
    }

    _onChange(e: CustomEvent) {
        const detail = isPlainObject(e.detail) ? e.detail : null;
        if (detail === null) return;
        const nodeId = detail.nodeId;
        const patch = isPlainObject(detail.patch) ? detail.patch : null;
        if (typeof nodeId !== 'string' || nodeId.length === 0 || patch === null) return;
        updateDraftNode(this._editor, nodeId, patch);
    }

    _onDeleteNode(e: CustomEvent) {
        const { nodeId } = isPlainObject(e.detail) ? e.detail : {};
        if (typeof nodeId !== 'string' || !nodeId) return;
        if (!this.flowId) return;
        this._editor.removeNodes({ nodeIds: [nodeId] });
    }

    _onDuplicateNode(e: CustomEvent) {
        const { nodeId } = isPlainObject(e.detail) ? e.detail : {};
        if (typeof nodeId !== 'string' || !nodeId) return;
        const branchData = isPlainObject(this._editor.state.branchData) ? this._editor.state.branchData : null;
        if (branchData === null) return;
        const nodes = nodeMap(branchData);
        if (!nodes[nodeId]) return;
        const baseId = `${nodeId}_copy`;
        let copyId = baseId;
        let suffix = 1;
        while (copyId in nodes) {
            suffix += 1;
            copyId = `${baseId}_${suffix}`;
        }
        const source = nodes[nodeId];
        if (!isPlainObject(source)) return;
        const parsed: unknown = JSON.parse(JSON.stringify(source));
        if (!isPlainObject(parsed)) {
            throw new Error('flows-property-panel: node copy required');
        }
        const copy = parsed;
        copy.node_id = copyId;
        if (typeof copy.name === 'string') copy.name = `${copy.name} copy`;
        if (isPlainObject(copy.position)) {
            copy.position = {
                x: asNumber(copy.position.x) + 40,
                y: asNumber(copy.position.y) + 40,
            };
        }
        if (copy.node_type === 'code_agent') {
            const fromCatalogId = typeof copy.catalog_id === 'string' ? copy.catalog_id : '';
            delete copy.catalog_id;
            if (fromCatalogId.length > 0 && this.flowId) {
                void this._codeAgentCopyTree.run({
                    flow_id: this.flowId,
                    node_id: copyId,
                    branch_id: this.branchId,
                    from_catalog_id: fromCatalogId,
                }).then((ensured) => {
                    if (!isPlainObject(ensured) || typeof ensured.catalog_id !== 'string' || ensured.catalog_id.length === 0) {
                        throw new Error('flows-property-panel: copy-tree must return catalog_id');
                    }
                    const latestData = isPlainObject(this._editor.state.branchData) ? this._editor.state.branchData : null;
                    if (latestData === null) {
                        throw new Error(`flows-property-panel: code_agent copy missing after copy-tree: ${copyId}`);
                    }
                    const latestNodes = nodeMap(latestData);
                    const current = latestNodes[copyId];
                    if (!isPlainObject(current)) {
                        throw new Error(`flows-property-panel: code_agent copy missing after copy-tree: ${copyId}`);
                    }
                    const nextNodes = { ...latestNodes, [copyId]: { ...current, catalog_id: ensured.catalog_id } };
                    const nextLatest = { ...latestData, nodes: nextNodes };
                    this._editor.updateBranchData({ data: nextLatest });
                });
            }
        }
        const nextNodes = { ...nodes, [copyId]: copy };
        const nextData = { ...branchData, nodes: nextNodes };
        this._editor.updateBranchData({ data: nextData });
        this._editor.selectNode({ nodeId: copyId });
    }

    _renderEditor(node: Record<string, unknown>, nodeId: string) {
        const branchData = isPlainObject(this._editor.state.branchData) ? this._editor.state.branchData : null;
        const skillsData: Record<string, unknown> = branchData === null ? {} : branchData;
        const variables = isPlainObject(skillsData.variables) ? skillsData.variables : null;
        const flowVariables = variables === null ? {} : variables;
        const nodes = isPlainObject(skillsData.nodes) ? skillsData.nodes : null;
        const graphNodes = nodes === null ? [] : Object.entries(nodes).map(([id, nodeRecord]) => nodeLabel(id, nodeRecord));
        const previewExecutionState = this._editor.state.previewExecutionState;
        const dataflow = this._editor.state.dataflow;
        const dataflowNodes = isPlainObject(dataflow) && isPlainObject(dataflow.nodes) ? dataflow.nodes : null;
        const dataflowNode = dataflowNodes !== null && isPlainObject(dataflowNodes[nodeId])
            ? dataflowNodes[nodeId]
            : null;
        return renderFlowsNodeEditorSurface({
            node,
            nodeId,
            flowId: this.flowId,
            branchId: this.branchId,
            flowVariables,
            graphNodes,
            previewExecutionState,
            dataflowNode,
            embedded: false,
            focusMode: this.focusMode === true,
            focusSection: typeof this.focusSection === 'string' && this.focusSection.length > 0
                ? this.focusSection
                : 'prompt',
            onChange: (e: CustomEvent) => this._onChange(e),
            onDelete: (e: CustomEvent) => this._onDeleteNode(e),
            onDuplicate: (e: CustomEvent) => this._onDuplicateNode(e),
        });
    }

    override render(): TemplateResult {
        const selectedNodeId = this._editor.state.selectedNodeId;
        const nodeId = typeof this.nodeId === 'string' && this.nodeId.length > 0
            ? this.nodeId
            : (typeof selectedNodeId === 'string' ? selectedNodeId : '');
        if (nodeId.length === 0) {
            return html`
                <platform-empty-state compact title=${this.t('property_panel.select_node')}></platform-empty-state>
            `;
        }
        const branchData = this._editor.state.branchData;
        const skillsData = isPlainObject(branchData) ? branchData : null;
        const nodes = skillsData !== null && isPlainObject(skillsData.nodes) ? skillsData.nodes : null;
        const node = nodes !== null ? nodes[nodeId] : undefined;
        if (!isPlainObject(node)) return html`<div></div>`;
        const feedback = nodeFeedback(this._editor, nodeId);
        const inheritedNodeIds = this._editor.state.inheritedNodeIds;
        const isInherited = Array.isArray(inheritedNodeIds) && inheritedNodeIds.includes(nodeId);
        return html`
            ${isInherited ? html`
                <div class="inherited-banner">
                    <span class="badge">↑</span>
                    <span>${this.t('property_panel.inherited_hint')}</span>
                </div>
            ` : ''}
            ${node.node_type === 'code' || node.node_type === 'map' ? nothing
                : html`<platform-draft-review .revision=${node}></platform-draft-review>`}
            ${this.focusMode && feedback ? renderDraftFeedback(feedback, key => this.t(key), feedback.undo) : nothing}
            <div class="node-body" ?data-lara-change=${!!feedback && !feedback.lines?.length}>
                ${this._renderEditor(node, nodeId)}
            </div>
        `;
    }
}

customElements.define('flows-property-panel', FlowsPropertyPanel);
