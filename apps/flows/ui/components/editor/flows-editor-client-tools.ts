/**
 * Client tools браузерного редактора flow — исполнитель поверх канонического ClientToolsInterrupt.
 *
 * Серверные tools flows_editor_* никогда не исполняются на сервере: волна паркуется,
 * эта вкладка (у неё открыт редактор) выполняет чтение выделения, фокус ноды и подсветку
 * dataflow против живого состояния op-контроллера flows/editor и возвращает батч результатов.
 * deviceName=null: волны редактора в desktop-индекс устройств не попадают, а local_* этого
 * хода остаются доступны настоящему устройству.
 */

import type { ClientToolsHandler } from '@platform/lib/flow-ui/runtime/flow-ui-client.js';
import type { ClientToolsInterruptWire } from '@platform/lib/flow-ui/runtime/client-tools-interrupt.js';
import type { ClientToolResultItem } from '@platform/lib/a2a/contract.gen.js';
import { FLOW_NODE_W, FLOW_NODE_H } from '../../_helpers/flows-viewbox.js';
import { asObject, isPlainObject } from '../../_helpers/flows-resolvers.js';

export const FLOWS_EDITOR_CLIENT_TOOL_NAMES: readonly string[] = [
    'flows_editor_get_selection',
    'flows_editor_focus_node',
    'flows_editor_highlight_dataflow',
];

interface EditorControllerLike {
    state: unknown;
    selectNode(args: { nodeId: string }): unknown;
    setMultiSelection(args: { nodeIds: string[] }): unknown;
    setViewBox(args: { viewBox: { x: number; y: number; w: number; h: number } }): unknown;
}

function asString(value: unknown): string {
    return typeof value === 'string' ? value : '';
}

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

function errorResult(toolCallId: string, message: string): ClientToolResultItem {
    return { tool_call_id: toolCallId, outcome: 'error', output: message };
}

function okResult(toolCallId: string, output: string): ClientToolResultItem {
    return { tool_call_id: toolCallId, outcome: 'ok', output };
}

/**
 * Фабрика исполнителя editor client tools для конкретного открытого редактора.
 * ``editor`` — op-контроллер flows/editor; контекст — открытые flow/branch.
 */
export function createFlowsEditorClientTools(
    editor: EditorControllerLike,
    context: { flowId: string; branchId: string },
): ClientToolsHandler {
    const requireNode = (nodeId: string): Record<string, unknown> => {
        const nodes = editorNodes(editor.state);
        const node = nodes[nodeId];
        if (!isPlainObject(node)) {
            throw new Error(`node '${nodeId}' not found in the open editor branch`);
        }
        return node;
    };

    const getSelection = (toolCallId: string): ClientToolResultItem => {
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
        editor.setMultiSelection({ nodeIds: [nodeId, ...upstream, ...downstream] });
        return okResult(toolCallId, JSON.stringify({ node_id: nodeId, upstream, downstream }));
    };

    return {
        deviceName: null,
        clientToolNames: FLOWS_EDITOR_CLIENT_TOOL_NAMES,
        async execute(interrupt: ClientToolsInterruptWire): Promise<ClientToolResultItem[]> {
            const results: ClientToolResultItem[] = [];
            for (const call of interrupt.calls) {
                try {
                    if (call.name === 'flows_editor_get_selection') {
                        results.push(getSelection(call.tool_call_id));
                    } else if (call.name === 'flows_editor_focus_node' || call.name === 'flows_editor_highlight_dataflow') {
                        const args = isPlainObject(call.arguments) ? call.arguments : {};
                        const nodeId = asString(args.node_id);
                        if (nodeId === '') {
                            results.push(errorResult(call.tool_call_id, `${call.name}: node_id argument is required`));
                        } else if (call.name === 'flows_editor_focus_node') {
                            results.push(focusNode(call.tool_call_id, nodeId));
                        } else {
                            results.push(highlightDataflow(call.tool_call_id, nodeId));
                        }
                    } else {
                        results.push(errorResult(
                            call.tool_call_id,
                            `${call.name}: not an editor tool — this browser tab cannot execute it`,
                        ));
                    }
                } catch (error) {
                    results.push(errorResult(
                        call.tool_call_id,
                        error instanceof Error ? error.message : String(error),
                    ));
                }
            }
            return results;
        },
    };
}
