/**
 * Client tools браузерного редактора flow — исполнитель поверх канонического ClientToolsInterrupt.
 *
 * Вкладка читает текущую ветку через flows/editor, показывает подтверждение правки
 * и управляет выделением. При закрытии редактора его инструменты исчезают.
 * deviceName=null: волны редактора в desktop-индекс устройств не попадают, а local_* этого
 * хода остаются доступны настоящему устройству.
 */

import { browserEditorTools } from './browser-editor-tools.js';
import type { ClientToolsHandler } from '@platform/lib/a2a/client-tools.js';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import { nodeDraftTools, type GraphScope } from './flows-node-draft.js';
import type { ClientToolResultItem } from '@platform/lib/a2a/contract.gen.js';
import { computeFitViewBox, FLOW_NODE_W, FLOW_NODE_H } from '../../_helpers/flows-viewbox.js';
import { asObject, asString, isPlainObject } from '../../_helpers/flows-resolvers.js';

export const FLOWS_EDITOR_CLIENT_TOOL_NAMES: readonly string[] = [
    'flows_editor_get_selection',
    'flows_editor_focus_node',
    'flows_editor_highlight_dataflow',
    'flows_get_node',
    'flows_list_nodes',
    'flows_read_context',
    'flows_patch_node',
    'flows_patch_flow',
];
const nodeTools = FLOWS_EDITOR_CLIENT_TOOL_NAMES.filter(name => name !== 'flows_patch_flow');

function asStringList(value: unknown): string[] {
    if (!Array.isArray(value)) return [];
    return value.filter((item): item is string => typeof item === 'string' && item.length > 0);
}

function asFiniteNumber(value: unknown): number | null {
    return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function editorNodes(state: unknown): Record<string, Record<string, unknown>> {
    const branchData = asObject(asObject(state).branchData);
    const nodes = branchData.nodes;
    if (!isPlainObject(nodes)) return {};
    const entries = Object.entries(nodes);
    return Object.fromEntries(entries.map(([key, node]) => {
        if (!isPlainObject(node)) throw new Error(`Invalid editor node ${key}`);
        return [key, node];
    }));
}

function editorEdges(state: unknown): Array<{ from_node: string; to_node: string }> {
    const branchData = asObject(asObject(state).branchData);
    if (!Array.isArray(branchData.edges)) return [];
    const edges: Array<{ from_node: string; to_node: string }> = [];
    for (const edge of branchData.edges) {
        if (!isPlainObject(edge)) continue;
        const fromNode = asString(edge.from_node);
        const toNode = asString(edge.to_node);
        if (fromNode !== '' && toNode !== '') edges.push({ from_node: fromNode, to_node: toNode });
    }
    return edges;
}

function okResult(toolCallId: string, output: string): ClientToolResultItem {
    return { tool_call_id: toolCallId, outcome: 'ok', output };
}

/**
 * Фабрика исполнителя editor client tools для конкретного открытого редактора.
 * ``editor`` — op-контроллер flows/editor; контекст — открытые flow/branch.
 */
export function createFlowsEditorClientTools(
    editor: ControllerFor<'flows/editor'>,
    current: () => GraphScope | null,
    t: (key: string) => string,
    selectionFrame?: () => Parameters<typeof computeFitViewBox>[1],
): ClientToolsHandler {
    const draft = nodeDraftTools(editor, current, t);
    const requireNode = (nodeId: string): Record<string, unknown> => {
        const nodes = editorNodes(editor.state);
        const node = nodes[nodeId];
        if (!isPlainObject(node)) {
            throw new Error(`node '${nodeId}' not found in the open editor branch`);
        }
        return node;
    };

    const getSelection = (toolCallId: string, context: GraphScope): ClientToolResultItem => {
        const state = asObject(editor.state);
        const multiSelection = asStringList(state.multiSelection);
        const selectedNodeId = asString(state.selectedNodeId);
        return okResult(toolCallId, JSON.stringify({
            flow_id: context.flowId,
            branch_id: context.branchId,
            selected_node_id: selectedNodeId === '' ? null : selectedNodeId,
            multi_selection: multiSelection,
            dirty: state.isDirty === true,
        }));
    };

    const focusNode = (toolCallId: string, nodeId: string): ClientToolResultItem => {
        const node = requireNode(nodeId);
        editor.selectNode({ nodeId });
        const state = asObject(editor.state);
        const viewBox = asObject(state.viewBox);
        const posX = asFiniteNumber(node.pos_x);
        const posY = asFiniteNumber(node.pos_y);
        const w = asFiniteNumber(viewBox.w);
        const h = asFiniteNumber(viewBox.h);
        if (posX !== null && posY !== null && w !== null && h !== null && w > 0 && h > 0) {
            editor.setViewBox({
                viewBox: {
                    x: posX + FLOW_NODE_W / 2 - w / 2,
                    y: posY + FLOW_NODE_H / 2 - h / 2,
                    w,
                    h,
                },
            });
        }
        return okResult(toolCallId, `focused node '${nodeId}'`);
    };

    const highlightDataflow = (toolCallId: string, nodeId: string): ClientToolResultItem => {
        requireNode(nodeId);
        const upstream: string[] = [];
        const downstream: string[] = [];
        for (const edge of editorEdges(editor.state)) {
            if (edge.to_node === nodeId && !upstream.includes(edge.from_node)) upstream.push(edge.from_node);
            if (edge.from_node === nodeId && !downstream.includes(edge.to_node)) downstream.push(edge.to_node);
        }
        const nodeIds = [...new Set([nodeId, ...upstream, ...downstream])];
        const viewBox = computeFitViewBox(nodeIds.map(requireNode), selectionFrame?.());
        // Release the inspector before multi-selection clears its owner, or it obscures the graph.
        if (editor.state.selectedNodeId) editor.selectNode({ nodeId: null });
        editor.setMultiSelection({ nodeIds });
        if (viewBox) editor.setViewBox({ viewBox });
        return okResult(toolCallId, JSON.stringify({ node_id: nodeId, upstream, downstream }));
    };

    const available = () => {
        const scope = current();
        if (!scope) return [];
        return scope.nodeId || !editor.state.flowConfig ? nodeTools : FLOWS_EDITOR_CLIENT_TOOL_NAMES;
    };
    return browserEditorTools(available, (call, taskId, signal) => {
        const context = current();
        if (!context) throw new Error('The graph editor is no longer open.');
        if (!call.name.startsWith('flows_editor_')) return draft(call, taskId, signal);
        if (call.name === 'flows_editor_get_selection') return getSelection(call.tool_call_id, context);
        const nodeId = asString(call.arguments?.node_id);
        if (!nodeId) throw new Error(`${call.name}: node_id argument is required`);
        return call.name === 'flows_editor_focus_node'
            ? focusNode(call.tool_call_id, nodeId)
            : highlightDataflow(call.tool_call_id, nodeId);
    });
}
