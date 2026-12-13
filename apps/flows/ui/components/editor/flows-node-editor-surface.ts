/**
 * Тот же выбор type-specific редактора, что в flows-property-panel.
 */

import { html } from 'lit';
import { asString, isPlainObject } from '../../_helpers/flows-resolvers.js';

import '../nodes/flows-llm-node-editor.js';
import '../nodes/flows-code-node-editor.js';
import '../nodes/flows-map-node-editor.js';
import '../nodes/flows-builtin-tool-editor.js';
import '../nodes/flows-channel-node-editor.js';
import '../nodes/flows-flow-node-editor.js';
import '../nodes/flows-mcp-node-editor.js';
import '../nodes/flows-datasource-node-editor.js';
import '../nodes/flows-hitl-node-editor.js';
import '../nodes/flows-reflection-node-editor.js';
import '../nodes/flows-external-api-editor.js';
import '../nodes/flows-remote-flow-editor.js';
import '../nodes/flows-code-agent-editor.js';
import '../nodes/flows-resource-node-editor.js';
import '../nodes/flows-base-node-editor.js';

/**
 * @param {object} ctx
 * @param {object} ctx.node
 * @param {string} ctx.nodeId
 * @param {string} ctx.flowId
 * @param {string} ctx.branchId
 * @param {object} ctx.flowVariables
 * @param {Array<{id:string,name:string,type:string}>} ctx.graphNodes
 * @param {object} ctx.previewExecutionState
 * @param {object|null} [ctx.dataflowNode]
 * @param {boolean} [ctx.embedded]
 * @param {boolean} [ctx.focusMode]
 * @param {string} [ctx.focusSection]
 * @param {(e: CustomEvent) => void} ctx.onChange
 * @param {(e: CustomEvent) => void} ctx.onDelete
 * @param {(e: CustomEvent) => void} ctx.onDuplicate
 */
interface NodeEditorContext {
    node: unknown;
    nodeId: string;
    flowId: string;
    branchId: string;
    flowVariables: unknown;
    graphNodes: readonly { id: string; name: string; type: string }[];
    previewExecutionState: unknown;
    dataflowNode?: unknown;
    embedded?: boolean;
    focusMode?: boolean;
    focusSection?: string;
    onChange: (event: CustomEvent) => void;
    onDelete: (event: CustomEvent) => void;
    onDuplicate: (event: CustomEvent) => void;
}

export function renderFlowsNodeEditorSurface(ctx: NodeEditorContext) {
    const node = isPlainObject(ctx.node) ? ctx.node : null;
    if (node === null) {
        throw new Error('flows-node-editor-surface: node is required');
    }
    const nodeId = asString(ctx.nodeId);
    if (nodeId.length === 0) {
        throw new Error('flows-node-editor-surface: nodeId is required');
    }
    const flowId = asString(ctx.flowId);
    const branchId = asString(ctx.branchId);
    const flowVariables = isPlainObject(ctx.flowVariables) ? ctx.flowVariables : {};
    const graphNodes = Array.isArray(ctx.graphNodes) ? ctx.graphNodes : [];
    const preview = ctx.previewExecutionState;
    const dataflowNode = isPlainObject(ctx.dataflowNode) ? ctx.dataflowNode : null;
    const embedded = ctx.embedded === true;
    const focusMode = ctx.focusMode === true;
    const focusSection = typeof ctx.focusSection === 'string' && ctx.focusSection.length > 0
        ? ctx.focusSection
        : 'prompt';
    const onChange = ctx.onChange;
    const onDelete = ctx.onDelete;
    const onDuplicate = ctx.onDuplicate;
    if (typeof onChange !== 'function') {
        throw new Error('flows-node-editor-surface: onChange is required');
    }
    if (typeof onDelete !== 'function') {
        throw new Error('flows-node-editor-surface: onDelete is required');
    }
    if (typeof onDuplicate !== 'function') {
        throw new Error('flows-node-editor-surface: onDuplicate is required');
    }

    switch (node.node_type) {
        case 'llm_node':
            return html`<flows-llm-node-editor
                .nodeId=${nodeId} .flowId=${flowId} .branchId=${branchId}
                .nodeConfig=${node} .flowNodeType=${node.node_type}
                .flowVariables=${flowVariables} .graphNodes=${graphNodes}
                .previewExecutionState=${preview}
                .dataflowNode=${dataflowNode}
                ?embedded=${embedded}
                ?focusMode=${focusMode}
                .focusSection=${focusSection}
                @change=${onChange}
                @delete-node=${onDelete} @duplicate-node=${onDuplicate}
            ></flows-llm-node-editor>`;
        case 'code':
            return html`<flows-code-node-editor
                .nodeId=${nodeId} .flowId=${flowId} .branchId=${branchId}
                .nodeConfig=${node} .flowNodeType=${node.node_type}
                .flowVariables=${flowVariables} .graphNodes=${graphNodes}
                .previewExecutionState=${preview}
                .dataflowNode=${dataflowNode}
                ?embedded=${embedded}
                @change=${onChange}
                @delete-node=${onDelete} @duplicate-node=${onDuplicate}
            ></flows-code-node-editor>`;
        case 'map':
            return html`<flows-map-node-editor
                .nodeId=${nodeId} .flowId=${flowId} .branchId=${branchId}
                .nodeConfig=${node} .flowNodeType=${node.node_type}
                .flowVariables=${flowVariables} .graphNodes=${graphNodes}
                .previewExecutionState=${preview}
                .dataflowNode=${dataflowNode}
                ?embedded=${embedded}
                @change=${onChange}
                @delete-node=${onDelete} @duplicate-node=${onDuplicate}
            ></flows-map-node-editor>`;
        case 'builtin':
            return html`<flows-builtin-tool-editor
                .nodeId=${nodeId} .flowId=${flowId} .branchId=${branchId}
                .nodeConfig=${node} .flowNodeType=${node.node_type}
                .flowVariables=${flowVariables} .graphNodes=${graphNodes}
                .previewExecutionState=${preview}
                .dataflowNode=${dataflowNode}
                ?embedded=${embedded}
                @change=${onChange}
                @delete-node=${onDelete} @duplicate-node=${onDuplicate}
            ></flows-builtin-tool-editor>`;
        case 'resource':
            return html`<flows-resource-node-editor
                .nodeId=${nodeId} .flowId=${flowId} .branchId=${branchId}
                .nodeConfig=${node} .flowNodeType=${node.node_type}
                .flowVariables=${flowVariables} .graphNodes=${graphNodes}
                .previewExecutionState=${preview}
                .dataflowNode=${dataflowNode}
                ?embedded=${embedded}
                @change=${onChange}
                @delete-node=${onDelete} @duplicate-node=${onDuplicate}
            ></flows-resource-node-editor>`;
        case 'channel':
            return html`<flows-channel-node-editor
                .nodeId=${nodeId} .flowId=${flowId} .branchId=${branchId}
                .nodeConfig=${node} .flowNodeType=${node.node_type}
                .flowVariables=${flowVariables} .graphNodes=${graphNodes}
                .previewExecutionState=${preview}
                .dataflowNode=${dataflowNode}
                ?embedded=${embedded}
                @change=${onChange}
                @delete-node=${onDelete} @duplicate-node=${onDuplicate}
            ></flows-channel-node-editor>`;
        case 'flow':
            return html`<flows-flow-node-editor
                .nodeId=${nodeId} .flowId=${flowId} .branchId=${branchId}
                .nodeConfig=${node} .flowNodeType=${node.node_type}
                .flowVariables=${flowVariables} .graphNodes=${graphNodes}
                .previewExecutionState=${preview}
                .dataflowNode=${dataflowNode}
                ?embedded=${embedded}
                @change=${onChange}
                @delete-node=${onDelete} @duplicate-node=${onDuplicate}
            ></flows-flow-node-editor>`;
        case 'mcp':
            return html`<flows-mcp-node-editor
                .nodeId=${nodeId} .flowId=${flowId} .branchId=${branchId}
                .nodeConfig=${node} .flowNodeType=${node.node_type}
                .flowVariables=${flowVariables} .graphNodes=${graphNodes}
                .previewExecutionState=${preview}
                .dataflowNode=${dataflowNode}
                ?embedded=${embedded}
                @change=${onChange}
                @delete-node=${onDelete} @duplicate-node=${onDuplicate}
            ></flows-mcp-node-editor>`;
        case 'datasource':
            return html`<flows-datasource-node-editor
                .nodeId=${nodeId} .flowId=${flowId} .branchId=${branchId}
                .nodeConfig=${node} .flowNodeType=${node.node_type}
                .flowVariables=${flowVariables} .graphNodes=${graphNodes}
                .previewExecutionState=${preview}
                .dataflowNode=${dataflowNode}
                ?embedded=${embedded}
                @change=${onChange}
                @delete-node=${onDelete} @duplicate-node=${onDuplicate}
            ></flows-datasource-node-editor>`;
        case 'hitl_node':
            return html`<flows-hitl-node-editor
                .nodeId=${nodeId} .flowId=${flowId} .branchId=${branchId}
                .nodeConfig=${node} .flowNodeType=${node.node_type}
                .flowVariables=${flowVariables} .graphNodes=${graphNodes}
                .previewExecutionState=${preview}
                .dataflowNode=${dataflowNode}
                ?embedded=${embedded}
                @change=${onChange}
                @delete-node=${onDelete} @duplicate-node=${onDuplicate}
            ></flows-hitl-node-editor>`;
        case 'reflection':
            return html`<flows-reflection-node-editor
                .nodeId=${nodeId} .flowId=${flowId} .branchId=${branchId}
                .nodeConfig=${node} .flowNodeType=${node.node_type}
                .flowVariables=${flowVariables} .graphNodes=${graphNodes}
                .previewExecutionState=${preview}
                .dataflowNode=${dataflowNode}
                ?embedded=${embedded}
                @change=${onChange}
                @delete-node=${onDelete} @duplicate-node=${onDuplicate}
            ></flows-reflection-node-editor>`;
        case 'external_api':
            return html`<flows-external-api-editor
                .nodeId=${nodeId} .flowId=${flowId} .branchId=${branchId}
                .nodeConfig=${node} .flowNodeType=${node.node_type}
                .flowVariables=${flowVariables} .graphNodes=${graphNodes}
                .previewExecutionState=${preview}
                .dataflowNode=${dataflowNode}
                ?embedded=${embedded}
                @change=${onChange}
                @delete-node=${onDelete} @duplicate-node=${onDuplicate}
            ></flows-external-api-editor>`;
        case 'remote_flow':
            return html`<flows-remote-flow-editor
                .nodeId=${nodeId} .flowId=${flowId} .branchId=${branchId}
                .nodeConfig=${node} .flowNodeType=${node.node_type}
                .flowVariables=${flowVariables} .graphNodes=${graphNodes}
                .previewExecutionState=${preview}
                .dataflowNode=${dataflowNode}
                ?embedded=${embedded}
                @change=${onChange}
                @delete-node=${onDelete} @duplicate-node=${onDuplicate}
            ></flows-remote-flow-editor>`;
        case 'code_agent':
            return html`<flows-code-agent-editor
                .nodeId=${nodeId} .flowId=${flowId} .branchId=${branchId}
                .nodeConfig=${node} .flowNodeType=${node.node_type}
                .flowVariables=${flowVariables} .graphNodes=${graphNodes}
                .previewExecutionState=${preview}
                .dataflowNode=${dataflowNode}
                ?embedded=${embedded}
                @change=${onChange}
                @delete-node=${onDelete} @duplicate-node=${onDuplicate}
            ></flows-code-agent-editor>`;
        default:
            return html`<flows-base-node-editor
                .nodeId=${nodeId} .flowId=${flowId} .branchId=${branchId}
                .nodeConfig=${node} .flowNodeType=${asString(node.node_type)}
                .flowVariables=${flowVariables} .graphNodes=${graphNodes}
                .previewExecutionState=${preview}
                .dataflowNode=${dataflowNode}
                ?embedded=${embedded}
                @change=${onChange}
                @delete-node=${onDelete} @duplicate-node=${onDuplicate}
            ></flows-base-node-editor>`;
    }
}
