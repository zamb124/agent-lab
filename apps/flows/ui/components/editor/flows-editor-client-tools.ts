/**
 * Client tools браузерного редактора flow — исполнитель поверх канонического ClientToolsInterrupt.
 *
 * Серверные tools flows_editor_* никогда не исполняются на сервере: волна паркуется,
 * эта вкладка (у неё открыт редактор) выполняет чтение выделения, фокус ноды и подсветку
 * dataflow против живого состояния op-контроллера flows/editor и возвращает батч результатов.
 * deviceName=null: волны редактора в desktop-индекс устройств не попадают, а local_* этого
 * хода остаются доступны настоящему устройству.
 */

import { instantMilliseconds } from '@platform/lib/utils/instant.js';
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

    return browserEditorTools(() => FLOWS_EDITOR_CLIENT_TOOL_NAMES, call => {
        if (call.name === 'flows_editor_get_selection') return getSelection(call.tool_call_id);
        const nodeId = asString(call.arguments?.node_id);
        if (!nodeId) throw new Error(`${call.name}: node_id argument is required`);
        return call.name === 'flows_editor_focus_node'
            ? focusNode(call.tool_call_id, nodeId)
            : highlightDataflow(call.tool_call_id, nodeId);
    });
}

type EditorCall = ClientToolsInterruptWire['calls'][number];

export function browserEditorTools(
    names: () => readonly string[],
    run: (call: EditorCall, taskId: string | null, signal: AbortSignal) => ClientToolResultItem | Promise<ClientToolResultItem>,
): ClientToolsHandler {
    return {
        deviceName: null,
        get clientToolNames() { return names(); },
        async execute(interrupt, _projectId, taskId, _leaseId, signal) {
            const results: ClientToolResultItem[] = [];
            const deadline = interrupt.deadlineAt ? instantMilliseconds(interrupt.deadlineAt) : Infinity;
            const controller = new AbortController();
            const stop = () => controller.abort();
            if (signal?.aborted || deadline <= Date.now() || interrupt.phase === 'closing') stop();
            signal?.addEventListener('abort', stop, { once: true });
            const timer = Number.isFinite(deadline) ? setTimeout(stop, deadline - Date.now()) : undefined;
            try {
                for (const call of interrupt.calls) {
                    try {
                        if (controller.signal.aborted) {
                            results.push({ tool_call_id: call.tool_call_id, outcome: 'cancelled', output: '' });
                        } else if (!names().includes(call.name)) {
                            results.push(errorResult(call.tool_call_id, `${call.name}: not an editor tool — this browser tab cannot execute it`));
                        } else {
                            results.push(await run(call, taskId ?? null, controller.signal));
                        }
                    } catch (error) {
                        results.push(errorResult(call.tool_call_id, error instanceof Error ? error.message : String(error)));
                    }
                }
                return results;
            } finally {
                clearTimeout(timer);
                signal?.removeEventListener('abort', stop);
            }
        },
    };
}
